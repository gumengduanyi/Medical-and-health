"""Add account-managed members, safe typed projections and integrity constraints."""
from hashlib import sha256

from alembic import op
import sqlalchemy as sa

from app.db.value_types import date_projection, metric_projection

revision = '0002_family_types'
down_revision = '0001_legacy'
branch_labels = None
depends_on = None

SCOPED = ('health_profiles', 'medicines', 'medical_records', 'upload_assets', 'reports',
          'visit_records', 'medicine_movements', 'medicine_plans', 'medicine_checkins')
DATES = {'medicines': [('expire', 'expiry_date')], 'medical_records': [('date', 'record_date')],
         'reports': [('report_time', 'report_date')], 'visit_records': [('visit_date', 'occurred_on')],
         'medicine_plans': [('start_date', 'starts_on'), ('end_date', 'ends_on')],
         'medicine_checkins': [('day', 'checked_on')]}
RELATIONS = [('reports', 'record_id', 'medical_records'), ('medicine_plans', 'medicine_id', 'medicines'),
             ('medicine_movements', 'medicine_id', 'medicines'), ('medicine_checkins', 'plan_id', 'medicine_plans'),
             ('medicine_checkins', 'ledger_id', 'medicine_movements')]
INDEXES = [
 ('medicines', 'ix_medicines_owner_id', ['owner_id'], False),
 ('medicines', 'ix_medicines_group_id', ['group_id'], False),
 ('health_profiles', 'uq_health_profiles_member', ['owner_id', 'member_id'], True),
 ('medicines', 'ix_medicines_scope_group', ['owner_id', 'member_id', 'deleted', 'group_id'], False),
 ('medical_records', 'ix_records_scope_date', ['owner_id', 'member_id', 'record_date'], False),
 ('reports', 'ix_reports_scope_date', ['owner_id', 'member_id', 'report_date'], False),
 ('reports', 'ix_reports_record', ['record_id'], False),
 ('visit_records', 'ix_visits_scope_date', ['owner_id', 'member_id', 'occurred_on'], False),
 ('medicine_checkins', 'ix_checkins_scope_day', ['owner_id', 'member_id', 'checked_on'], False),
 ('medicine_movements', 'ix_movements_scope_time', ['owner_id', 'member_id', 'created_at'], False),
 ('medical_record_items', 'ix_metric_record_position', ['record_id', 'position'], False),
 ('notification_outbox', 'ix_outbox_ready', ['status', 'next_attempt_at', 'due_at'], False),
]
INDEXES += [(table, 'ix_' + table + '_owner_id', ['owner_id'], False) for table in (
    'health_profiles', 'medical_records', 'upload_assets', 'reports', 'visit_records',
    'medicine_movements', 'medicine_plans', 'notification_budgets', 'notification_outbox')]
INDEXES += [('visit_records', 'ix_visit_records_visit_date', ['visit_date'], False),
            ('drug_leaflets', 'ix_drug_leaflets_generic_name', ['generic_name'], False),
            ('drug_leaflets', 'ix_drug_leaflets_approval_number', ['approval_number'], False),
            ('drug_leaflets', 'ix_drug_leaflets_status', ['status'], False),
            ('drug_leaflet_sections', 'ix_drug_leaflet_sections_leaflet_id', ['leaflet_id'], False),
            ('drug_leaflet_sections', 'ix_drug_leaflet_sections_content_hash', ['content_hash'], False),
            ('notification_outbox', 'ix_notification_outbox_status', ['status'], False)]


def _table(bind, name):
    return sa.Table(name, sa.MetaData(), autoload_with=bind)


def _preflight(bind):
    for table in SCOPED:
        unknown = bind.execute(sa.text('SELECT COUNT(*) FROM ' + table +
            " t LEFT JOIN users u ON t.owner_id=u.id WHERE t.owner_id<>'' AND u.id IS NULL")).scalar_one()
        if unknown:
            raise RuntimeError('Unknown account references in ' + table + '; resolve explicitly before migration')
    duplicates = bind.execute(sa.text(
        "SELECT COUNT(*) FROM (SELECT owner_id FROM health_profiles WHERE owner_id<>'' GROUP BY owner_id HAVING COUNT(*)>1) p")).scalar_one()
    if duplicates:
        raise RuntimeError('Duplicate owned profiles require explicit review')
    for child, field, parent in RELATIONS:
        count = bind.execute(sa.text('SELECT COUNT(*) FROM ' + child + ' c LEFT JOIN ' + parent +
            ' p ON c.' + field + "=p.id WHERE c.owner_id<>'' AND (p.id IS NULL OR c.owner_id<>p.owner_id)")).scalar_one()
        if count:
            raise RuntimeError('Orphan or cross-account relationship in ' + child + '.' + field)
    for table, field in [('medicines', 'stock'), ('medicine_movements', 'quantity'),
                         ('medicine_plans', 'quantity'), ('medicine_checkins', 'quantity')]:
        if bind.execute(sa.text('SELECT COUNT(*) FROM ' + table + ' WHERE ' + field + '<0')).scalar_one():
            raise RuntimeError('Negative quantity in ' + table)


def upgrade():
    bind = op.get_bind()
    _preflight(bind)
    mysql = bind.dialect.name == 'mysql'
    options = {}
    if mysql:
        # FK string columns must use the deployed users.id collation.
        info = bind.execute(sa.text("SELECT CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='users' AND COLUMN_NAME='id'")).one()
        options = {'mysql_charset': info[0], 'mysql_collate': info[1]}
    if 'family_members' not in sa.inspect(bind).get_table_names():
        op.create_table('family_members', sa.Column('id', sa.String(64), primary_key=True),
            sa.Column('owner_id', sa.String(64), nullable=False),
            sa.Column('display_name', sa.String(64), nullable=False),
            sa.Column('relationship', sa.String(32), nullable=False),
            sa.Column('self_key', sa.String(64), nullable=True), sa.Column('birth_date', sa.Date(), nullable=True),
            sa.Column('archived', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('created_at', sa.DateTime(), server_default=sa.func.now()),
            sa.ForeignKeyConstraint(['owner_id'], ['users.id'], name='fk_member_account', ondelete='RESTRICT'),
            sa.UniqueConstraint('owner_id', 'id', name='uq_member_owner_id'),
            sa.UniqueConstraint('self_key', name='uq_member_self_key'), **options)
        op.create_index('ix_members_owner_archived', 'family_members', ['owner_id', 'archived'])
    for table in SCOPED:
        existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
        if 'member_id' not in existing:
            datatype = sa.String(64, collation=options.get('mysql_collate')) if mysql else sa.String(64)
            op.add_column(table, sa.Column('member_id', datatype, nullable=True))
    for table, pairs in DATES.items():
        existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
        for _, typed in pairs:
            if typed not in existing:
                op.add_column(table, sa.Column(typed, sa.Date(), nullable=True))
            if typed + '_status' not in existing:
                op.add_column(table, sa.Column(typed + '_status', sa.String(16), nullable=False, server_default='unknown'))
    additions = [sa.Column(field + '_status', sa.String(16), nullable=False, server_default='unknown')
                 for field in ('allergy', 'disease', 'family_history')]
    additions += [sa.Column('age_years', sa.Integer(), nullable=True),
                  sa.Column('height_cm', sa.Numeric(6, 2), nullable=True), sa.Column('weight_kg', sa.Numeric(6, 2), nullable=True)]
    metric_columns = [sa.Column('numeric_value', sa.Numeric(30, 10), nullable=True),
                      sa.Column('value_comparator', sa.String(2), nullable=False, server_default=''),
                      sa.Column('value_kind', sa.String(32), nullable=False, server_default='unknown')]
    for table, columns in [('health_profiles', additions), ('medical_record_items', metric_columns)]:
        existing = {c['name'] for c in sa.inspect(bind).get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)
    members = _table(bind, 'family_members')
    owners = bind.execute(sa.text('SELECT id FROM users')).scalars().all()
    for owner in owners:
        mid = 'member_' + sha256(owner.encode()).hexdigest()[:24]
        if bind.execute(sa.select(members.c.id).where(members.c.id == mid)).first() is None:
            bind.execute(members.insert().values(id=mid, owner_id=owner, display_name='本人', relationship='self', self_key=owner))
        for name in SCOPED:
            table = _table(bind, name)
            bind.execute(table.update().where(table.c.owner_id == owner, table.c.member_id.is_(None)).values(member_id=mid))
    for name, pairs in DATES.items():
        table = _table(bind, name)
        for row in bind.execute(sa.select(table.c.id, *(table.c[raw] for raw, _ in pairs))).mappings():
            values = {}
            for raw, typed in pairs:
                values[typed], values[typed + '_status'] = date_projection(row[raw])
            bind.execute(table.update().where(table.c.id == row['id']).values(**values))
    table = _table(bind, 'medical_record_items')
    for row in bind.execute(sa.select(table.c.id, table.c.value)).mappings():
        value, comparator, kind = metric_projection(row['value'])
        bind.execute(table.update().where(table.c.id == row['id']).values(
            numeric_value=value, value_comparator=comparator, value_kind=kind))
    table = _table(bind, 'health_profiles')
    for row in bind.execute(sa.select(table)).mappings():
        values = {}
        for field in ('allergy', 'disease', 'family_history'):
            # Legacy defaults such as 无 are not evidence of an explicit denial.
            values[field + '_status'] = 'unknown' if row[field] in ('', '无', '没有', '否认', '未知', '不详', '未填写', '未确认') else 'known'
        for raw, typed in [('age', 'age_years'), ('height', 'height_cm'), ('weight', 'weight_kg')]:
            values[typed] = row[raw] if row[raw] and row[raw] > 0 else None
        bind.execute(table.update().where(table.c.id == row['id']).values(**values))
    indices = list(INDEXES)
    for name in SCOPED:
        indices += [(name, 'ix_' + name + '_member_id', ['member_id'], False),
                    (name, 'uq_' + name + '_scope_id', ['owner_id', 'member_id', 'id'], True)]
    for table, name, columns, unique in indices:
        present = sa.inspect(bind).get_indexes(table)
        if not any(x['column_names'] == columns and bool(x['unique']) == unique for x in present):
            op.create_index(name, table, columns, unique=unique)
    # An idempotency key is local to a member, not shared by the whole account.
    existing = sa.inspect(bind).get_unique_constraints('medicine_movements')
    scoped_key = ['owner_id', 'member_id', 'request_id']
    if not any(key['column_names'] == scoped_key for key in existing):
        with op.batch_alter_table('medicine_movements', naming_convention={
                'uq': 'uq_%(table_name)s_%(column_0_name)s_%(column_1_name)s'}) as batch:
            for key in existing:
                if key['column_names'] == ['owner_id', 'request_id']:
                    batch.drop_constraint(key['name'] or 'uq_medicine_movements_owner_id_request_id', type_='unique')
            batch.create_unique_constraint('uq_movement_member_request', scoped_key)
    constraints = {table: [] for table in SCOPED}
    for table in SCOPED:
        constraints[table].append(('fk_' + table + '_member', ['owner_id', 'member_id'], 'family_members', ['owner_id', 'id']))
    for child, field, parent in RELATIONS:
        constraints[child].append(('fk_' + child + '_' + field, ['owner_id', 'member_id', field], parent, ['owner_id', 'member_id', 'id']))
    for table, keys in constraints.items():
        existing = {x['name'] for x in sa.inspect(bind).get_foreign_keys(table)}
        with op.batch_alter_table(table) as batch:
            for name, columns, parent, referred in keys:
                if name not in existing:
                    batch.create_foreign_key(name, parent, columns, referred, ondelete='RESTRICT')
            check_name = 'ck_' + table + '_member_required'
            if check_name not in {x['name'] for x in sa.inspect(bind).get_check_constraints(table)}:
                batch.create_check_constraint(check_name, "owner_id = '' OR member_id IS NOT NULL")
    for table, column in [('medicines', 'stock'), ('medicine_movements', 'quantity'),
                           ('medicine_plans', 'quantity'), ('medicine_checkins', 'quantity')]:
        name = 'ck_' + table + '_' + column
        if name not in {x['name'] for x in sa.inspect(bind).get_check_constraints(table)}:
            with op.batch_alter_table(table) as batch:
                batch.create_check_constraint(name, column + ' >= 0')


def downgrade():
    raise RuntimeError('Family data must not be collapsed or dropped automatically; use forward-compatible recovery after backup')
