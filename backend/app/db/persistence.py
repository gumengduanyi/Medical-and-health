"""Central member enforcement for scoped ORM statements and typed projections."""
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session, with_loader_criteria

from app.db.member_scope import CURRENT_MEMBER, self_member_id
from app.db.value_types import date_projection, history_status, metric_projection


def install():
    if not event.contains(Session, 'do_orm_execute', _scope_statement):
        event.listen(Session, 'do_orm_execute', _scope_statement)
        event.listen(Session, 'before_flush', _project_writes)


def _scope_statement(execute_state):
    from app.db.models import MEMBER_MODELS, MedicalRecordItemORM, MedicalRecordORM
    scope = CURRENT_MEMBER.get()
    if scope is None or not execute_state.is_orm_statement:
        return
    owner, member = scope.owner_id, scope.member_id
    if execute_state.is_select:
        for model in MEMBER_MODELS:
            execute_state.statement = execute_state.statement.options(with_loader_criteria(
                model, lambda cls: (cls.owner_id == owner) & (cls.member_id == member),
                include_aliases=True))
        execute_state.statement = execute_state.statement.options(with_loader_criteria(
            MedicalRecordItemORM, lambda cls: cls.record_id.in_(select(MedicalRecordORM.id).where(
                MedicalRecordORM.owner_id == owner, MedicalRecordORM.member_id == member)),
            include_aliases=True))
    elif execute_state.is_update or execute_state.is_delete:
        model = execute_state.bind_arguments.get('mapper')
        if model is not None and model.class_ in MEMBER_MODELS:
            cls = model.class_
            execute_state.statement = execute_state.statement.where(cls.owner_id == owner, cls.member_id == member)
            if execute_state.is_update:
                raise ValueError('Scoped bulk updates must use checked ORM rows to preserve projections')
        elif model is not None and model.class_ is MedicalRecordItemORM:
            execute_state.statement = execute_state.statement.where(MedicalRecordItemORM.record_id.in_(
                select(MedicalRecordORM.id).where(MedicalRecordORM.owner_id == owner, MedicalRecordORM.member_id == member)))
            if execute_state.is_update:
                raise ValueError('Metric updates must use checked ORM rows to preserve projections')


def _project_writes(session, flush_context, instances):
    from app.db.models import (FamilyMemberORM, HealthProfileORM, MedicalRecordItemORM,
                               MedicalRecordORM, MedicineCheckinORM, MedicineORM, MedicinePlanORM,
                               ReportORM, VisitRecordORM, MEMBER_MODELS)
    scope = CURRENT_MEMBER.get()
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if scope is not None and isinstance(obj, MedicalRecordItemORM):
            parent = next((row for row in session.new if isinstance(row, MedicalRecordORM)
                           and row.id == obj.record_id and row.owner_id == scope.owner_id
                           and row.member_id == scope.member_id), None)
            if parent is None:
                parent = session.scalar(select(MedicalRecordORM).where(
                    MedicalRecordORM.id == obj.record_id, MedicalRecordORM.owner_id == scope.owner_id,
                    MedicalRecordORM.member_id == scope.member_id))
            if parent is None:
                raise PermissionError('Metric record is not in the selected member')
        if isinstance(obj, MEMBER_MODELS):
            state = inspect(obj)
            if scope is not None:
                if obj.owner_id != scope.owner_id:
                    raise PermissionError('Cannot write another account data')
                if state.pending:
                    if obj.member_id not in (None, scope.member_id):
                        raise PermissionError('Cannot write another member data')
                    obj.member_id = scope.member_id
                elif obj.member_id != scope.member_id:
                    raise PermissionError('Cannot modify another member data')
                if state.persistent and state.attrs.member_id.history.has_changes():
                    raise PermissionError('Member ownership cannot be reassigned')
                if state.persistent and state.attrs.owner_id.history.has_changes():
                    raise PermissionError('Account ownership cannot be reassigned')
            elif state.pending and obj.owner_id and obj.member_id is None:
                member_id = self_member_id(obj.owner_id)
                member = next((row for row in session.new if isinstance(row, FamilyMemberORM)
                               and row.id == member_id), None) or session.get(FamilyMemberORM, member_id)
                if member is None:
                    session.add(FamilyMemberORM(id=member_id, owner_id=obj.owner_id, display_name='本人',
                                                relationship='self', self_key=obj.owner_id))
                obj.member_id = member_id
        if obj in session.deleted:
            continue
        if isinstance(obj, HealthProfileORM):
            state = inspect(obj)
            for raw, typed in (('age', 'age_years'), ('height', 'height_cm'), ('weight', 'weight_kg')):
                if (typed not in getattr(obj, '_explicit_measurements', set())
                        and (state.pending or state.attrs[raw].history.has_changes())):
                    value = getattr(obj, raw)
                    setattr(obj, typed, value if value is not None and value > 0 else None)
            for field in ('allergy', 'disease', 'family_history'):
                if not getattr(obj, '_explicit_history_states', False) and (state.pending or state.attrs[field].history.has_changes()):
                    setattr(obj, field + '_status', history_status(getattr(obj, field)))
            obj._explicit_measurements = set()
            obj._explicit_history_states = False
        dates = []
        if isinstance(obj, MedicineORM): dates = [('expire', 'expiry_date')]
        elif isinstance(obj, MedicalRecordORM): dates = [('date', 'record_date')]
        elif isinstance(obj, ReportORM): dates = [('report_time', 'report_date')]
        elif isinstance(obj, VisitRecordORM): dates = [('visit_date', 'occurred_on')]
        elif isinstance(obj, MedicinePlanORM): dates = [('start_date', 'starts_on'), ('end_date', 'ends_on')]
        elif isinstance(obj, MedicineCheckinORM): dates = [('day', 'checked_on')]
        for source, dest in dates:
            value, status = date_projection(getattr(obj, source))
            setattr(obj, dest, value)
            setattr(obj, dest + '_status', status)
        if isinstance(obj, MedicalRecordItemORM):
            obj.numeric_value, obj.value_comparator, obj.value_kind = metric_projection(obj.value)
