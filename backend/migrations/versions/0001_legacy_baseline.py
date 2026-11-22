"""Adopt the deployed sixteen-table schema after validating its shape."""
from alembic import op
import sqlalchemy as sa

revision = '0001_legacy'
down_revision = None
branch_labels = None
depends_on = None

# Frozen baseline. New application fields belong in subsequent revisions.
TABLES = {
 'users': 'id:64 openid:128 nickname:128 avatar_url:512 created_at:datetime updated_at:datetime',
 'health_profiles': 'id:64 owner_id:64 name:64 sex:16 age:int height:int weight:int allergy:255 disease:255 family_history:255',
 'medicines': 'id:64 owner_id:64 group_id:80 batch_number:128 low_stock_threshold:int expiry_days:int version:int deleted:bool name:128 dose:255 specification:128 manufacturer:255 approval_number:128 stock:int stock_unit:64 stock_verified:bool expire:32 risk:255 image_path:1024 ocr_output_dir:1024',
 'medical_records': 'id:64 owner_id:64 title:128 date:32 status:32 content:text',
 'medical_record_items': 'id:64 record_id:64 position:int label:128 value:255 unit:64 reference:128 status:32',
 'upload_assets': 'id:64 owner_id:64 filename:255 url:512 size:int content_type:128 created_at:datetime',
 'reports': 'id:64 owner_id:64 name:128 category:32 entry_time:32 report_time:32 remark:text images:text files:text stored_file:1024 output_dir:1024 record_id:64 created_at:datetime',
 'visit_records': 'id:64 owner_id:64 visit_date:10 hospital:255 department:128 diagnosis:512 symptoms:text advice:text medications:text notes:text created_at:datetime updated_at:datetime',
 'drug_leaflets': 'id:64 generic_name:128 brand_name:128 dosage_form:64 specification:128 manufacturer:255 approval_number:128 source_url:2048 source_type:32 raw_file_path:1024 content_type:128 content_hash:64 published_at:32 fetched_at:datetime status:32 reviewed_by:64 reviewed_at:datetime? review_note:1024 confirmed_by:64 confirmed_at:datetime? index_status:32 parser_version:32',
 'drug_leaflet_sections': 'id:64 leaflet_id:64 section_name:128 section_order:int content:text content_hash:64',
 'medicine_movements': 'id:64 owner_id:64 request_id:128 fingerprint:text medicine_id:64 kind:32 quantity:int changes:text undo_of:64 undone_by:64 created_at:datetime',
 'medicine_plans': 'id:64 owner_id:64 medicine_id:64 times:text quantity:int start_date:10 end_date:10 active:bool created_at:datetime',
 'medicine_checkins': 'id:64 owner_id:64 plan_id:64 day:10 time:5 ledger_id:64 name:128 quantity:int unit:64',
 'notification_budgets': 'id:64 owner_id:64 template_id:128 remaining:int',
 'notification_consents': 'id:64 owner_id:64 request_id:128 template_id:128 accepted:bool created_at:datetime',
 'notification_outbox': 'id:64 owner_id:64 template_id:128 kind:32 entity_id:128 due_at:datetime status:32 attempts:int budget_reserved:bool next_attempt_at:datetime updated_at:datetime error_code:64',
}
UNIQUE = {'users': [('openid',)], 'upload_assets': [('filename',)],
          'drug_leaflets': [('content_hash',)], 'medicine_movements': [('owner_id', 'request_id')],
          'medicine_checkins': [('plan_id', 'day', 'time')],
          'notification_budgets': [('owner_id', 'template_id')],
          'notification_consents': [('owner_id', 'request_id')]}


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names()) - {'alembic_version'}
    if existing:
        if not set(TABLES).issubset(existing):
            raise RuntimeError('Unrecognized legacy schema: missing required tables; restore or migrate explicitly')
        for table, definition in TABLES.items():
            expected = {item.split(':')[0] for item in definition.split()}
            actual = {col['name'] for col in inspector.get_columns(table)}
            if not expected.issubset(actual):
                raise RuntimeError('Legacy schema missing required columns in ' + table)
        return
    for table, definition in TABLES.items():
        columns = []
        for item in definition.split():
            name, kind = item.split(':')
            nullable = kind.endswith('?')
            kind = kind.rstrip('?')
            types = {'int': sa.Integer, 'bool': sa.Boolean, 'text': sa.Text, 'datetime': sa.DateTime}
            datatype = sa.String(int(kind)) if kind.isdigit() else types[kind]()
            default = sa.func.now() if kind == 'datetime' and not nullable else None
            columns.append(sa.Column(name, datatype, nullable=nullable, primary_key=name == 'id', server_default=default))
        constraints = [sa.UniqueConstraint(*names, name='uq_legacy_' + table + '_' + str(index))
                       for index, names in enumerate(UNIQUE.get(table, []))]
        if table == 'medical_record_items':
            constraints.append(sa.ForeignKeyConstraint(['record_id'], ['medical_records.id'], ondelete='CASCADE'))
        if table == 'drug_leaflet_sections':
            constraints.append(sa.ForeignKeyConstraint(['leaflet_id'], ['drug_leaflets.id'], ondelete='CASCADE'))
        options = {'mysql_charset': 'utf8mb4', 'mysql_collate': 'utf8mb4_0900_ai_ci'} if bind.dialect.name == 'mysql' else {}
        op.create_table(table, *columns, *constraints, **options)


def downgrade():
    raise RuntimeError('Baseline adoption cannot erase business tables; use a verified backup for disaster recovery')
