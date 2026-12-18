"""Owner-scoped cabinet transactions and manually configured daily dose plans."""
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
import hashlib
import json
from uuid import uuid4
from zoneinfo import ZoneInfo

CABINET_TIMEZONE = ZoneInfo("Asia/Shanghai")


def cabinet_today():
    return datetime.now(CABINET_TIMEZONE).date()

from fastapi import HTTPException
from sqlalchemy import select, update

from app.db.models import MedicineORM, MedicineMovementORM, MedicinePlanORM, MedicineCheckinORM
from app.db.session import SessionLocal
from app.repositories.medicine_repository import MedicineRepository
from app.schemas.models import Medicine
from app.services.platform.medicine_images import persist_medicine_image


def fail(message, status=409):
    raise HTTPException(status_code=status, detail=message)


@contextmanager
def transaction():
    with SessionLocal() as session:
        # Serialize SQLite writers before reading balances; other engines lock rows below.
        if session.bind.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def owned(session, owner, mid):
    row = MedicineRepository(session).get_owned(owner, mid)
    if row is None:
        fail("药品不存在", 404)
    return row


def serialize(row):
    return Medicine.model_validate({key: getattr(row, key) for key in Medicine.model_fields})


def identity(values, mid):
    fields = [str(getattr(values, key)).strip() for key in ("name", "manufacturer", "specification", "approval_number", "stock_unit")]
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False).encode()).hexdigest() if all(fields) else "batch_" + mid


def rows_for(session, owner):
    return MedicineRepository(session).list_owned(owner)


def list_medicines(owner):
    with SessionLocal() as session:
        return [serialize(row) for row in rows_for(session, owner)]


def create_medicine(owner, payload, group_medicine_id=None):
    if not owner:
        fail("药品必须属于已登录用户", 401)
    with transaction() as session:
        mid = "med_" + uuid4().hex
        group = identity(payload, mid)
        if group_medicine_id:
            source = owned(session, owner, group_medicine_id)
            if identity(source, source.id) != group:
                fail("新批次必须具有完整且相同的药品身份")
        values = payload.model_dump(exclude={"id", "owner_id", "group_id", "version"})
        values["image_path"] = persist_medicine_image(session, owner, payload.image_path)
        row = MedicineORM(id=mid, owner_id=owner, group_id=group, version=0, **values)
        session.add(row)
        session.flush()
        if row.stock:
            row.version = 1
            session.add(MedicineMovementORM(id="mov_" + uuid4().hex, owner_id=owner, request_id="create:" + mid, fingerprint="create", medicine_id=mid, kind="restock", quantity=row.stock, changes=json.dumps([{"batch_id":mid,"before":0,"after":row.stock,"version":1}])))
        return serialize(row)


def get_medicine(owner, mid):
    with SessionLocal() as session:
        return serialize(owned(session, owner, mid))


def update_medicine(owner, mid, payload):
    with transaction() as session:
        row = owned(session, owner, mid)
        image_path = persist_medicine_image(session, owner, payload.image_path)
        if row.stock != payload.stock:
            perform_movement(session, owner, mid, "stocktake", payload.stock, "edit:" + uuid4().hex)
        new_group = identity(payload, mid)
        if new_group != row.group_id and session.scalar(select(MedicinePlanORM.id).where(MedicinePlanORM.medicine_id == mid).limit(1)):
            fail("已有计划的药品不可变更身份，请新建药品")
        for key, value in payload.model_dump(exclude={"id", "owner_id", "group_id", "version"}).items():
            setattr(row, key, value)
        row.image_path = image_path
        row.group_id = new_group
        row.version += 1
        return serialize(row)


def remove_medicine(owner, mid):
    with transaction() as session:
        row = owned(session, owner, mid)
        row.deleted = True
        row.version += 1
        plans = session.scalars(select(MedicinePlanORM).where(
            MedicinePlanORM.owner_id == owner, MedicinePlanORM.medicine_id == mid))
        for plan in plans:
            plan.active = False


def batches(owner, mid):
    with SessionLocal() as session:
        row = owned(session, owner, mid)
        return [serialize(item) for item in rows_for(session, owner) if item.group_id == row.group_id]


def usable(row, day):
    try:
        return row.stock_verified and bool(row.stock_unit.strip()) and date.fromisoformat(row.expire) >= day
    except ValueError:
        return False


def movement_dict(row):
    return {key: getattr(row, key) for key in ("id", "medicine_id", "kind", "quantity", "request_id", "undo_of", "undone_by", "created_at")} | {"changes": json.loads(row.changes)}


def perform_movement(session, owner, mid, kind, quantity, request_id, batch_id=None, fingerprint_extra=""):
    fingerprint = json.dumps([mid, kind, quantity, batch_id, fingerprint_extra])
    previous = session.scalar(select(MedicineMovementORM).where(MedicineMovementORM.owner_id == owner, MedicineMovementORM.request_id == request_id))
    if previous:
        if previous.fingerprint != fingerprint:
            fail("幂等键已用于其他请求")
        return previous
    target = owned(session, owner, mid)
    if kind != "stocktake" and quantity <= 0:
        fail("数量必须大于零", 422)
    candidates = MedicineRepository(session).lock_batches(owner, target.group_id)
    if batch_id:
        candidates = [row for row in candidates if row.id == batch_id]
        if not candidates:
            fail("批次不存在或不属于该药品", 404)
    elif kind != "consume":
        candidates = [target]
    if kind == "consume":
        candidates = [row for row in candidates if usable(row, cabinet_today())]
        if sum(row.stock for row in candidates) < quantity:
            fail("未过期且已核实的库存不足")
    changes = []
    remaining = quantity
    for row in candidates:
        before = row.stock
        before_verified = row.stock_verified
        if kind == "restock":
            if not row.stock_verified or not row.stock_unit:
                fail("请先核实库存数量和单位")
            after = before + quantity
        elif kind == "stocktake":
            after = quantity
            row.stock_verified = bool(row.stock_unit)
        else:
            amount = min(before, remaining)
            after = before - amount
            remaining -= amount
        if before != after or kind == "stocktake":
            row.stock = after
            row.version += 1
            changes.append({"batch_id": row.id, "before": before, "after": after, "version": row.version, "before_verified":before_verified})
        if kind != "consume" or remaining == 0:
            break
    if kind == "discard" and remaining:
        fail("库存不足")
    record = MedicineMovementORM(id="mov_" + uuid4().hex, owner_id=owner, request_id=request_id, fingerprint=fingerprint, medicine_id=mid, kind=kind, quantity=quantity, changes=json.dumps(changes))
    session.add(record)
    session.flush()
    return record


def move(owner, mid, payload):
    with transaction() as session:
        return movement_dict(perform_movement(session, owner, mid, **payload.model_dump()))


def ledger(owner, mid=None):
    with SessionLocal() as session:
        query = select(MedicineMovementORM).where(MedicineMovementORM.owner_id == owner)
        if mid:
            owned(session, owner, mid)
            query = query.where(MedicineMovementORM.medicine_id == mid)
        return [movement_dict(row) for row in session.scalars(query.order_by(MedicineMovementORM.created_at.desc(), MedicineMovementORM.id))]


def undo(owner, movement_id, request_id):
    with transaction() as session:
        row = session.scalar(select(MedicineMovementORM).where(MedicineMovementORM.owner_id == owner, MedicineMovementORM.id == movement_id).with_for_update())
        if row is None:
            fail("流水不存在", 404)
        previous = session.scalar(select(MedicineMovementORM).where(MedicineMovementORM.owner_id == owner, MedicineMovementORM.request_id == request_id))
        if previous:
            if previous.undo_of != movement_id:
                fail("幂等键已用于其他请求")
            return movement_dict(previous)
        if row.undone_by or row.undo_of:
            fail("流水已撤销或不可再次撤销")
        reverse = []
        for change in json.loads(row.changes):
            batch = owned(session, owner, change["batch_id"])
            if batch.version != change["version"] or batch.stock != change["after"]:
                fail("库存发生后续变更，不可撤销旧流水")
            batch.stock = change["before"]
            batch.stock_verified = change.get("before_verified", batch.stock_verified)
            batch.version += 1
            reverse.append({"batch_id":batch.id,"before":change["after"],"after":batch.stock,"version":batch.version})
        result = MedicineMovementORM(id="mov_" + uuid4().hex, owner_id=owner, request_id=request_id, fingerprint="undo:"+movement_id, medicine_id=row.medicine_id, kind="undo", quantity=row.quantity, changes=json.dumps(reverse), undo_of=movement_id)
        row.undone_by = result.id
        session.add(result)
        session.flush()
        return movement_dict(result)


def plan_dict(row):
    return {key: getattr(row, key) for key in ("id", "medicine_id", "quantity", "start_date", "end_date", "active")} | {"times": json.loads(row.times)}


def owned_plan(session, owner, pid):
    row = session.scalar(select(MedicinePlanORM).where(MedicinePlanORM.id == pid, MedicinePlanORM.owner_id == owner).with_for_update())
    if row is None:
        fail("计划不存在", 404)
    return row


def save_plan(owner, payload, mid=None, pid=None):
    if payload.end_date and payload.end_date < payload.start_date:
        fail("结束日期不能早于开始日期", 422)
    with transaction() as session:
        row = owned_plan(session, owner, pid) if pid else None
        medicine = owned(session, owner, row.medicine_id if row else mid)
        if not medicine.stock_unit:
            fail("请先设置库存单位")
        if row is None:
            row = MedicinePlanORM(id="plan_"+uuid4().hex, owner_id=owner, medicine_id=mid)
            session.add(row)
        row.times = json.dumps(payload.times)
        row.quantity = payload.quantity
        row.start_date = payload.start_date.isoformat()
        row.end_date = payload.end_date.isoformat() if payload.end_date else ""
        row.active = payload.active
        session.flush()
        return plan_dict(row)


def delete_plan(owner, pid):
    with transaction() as session:
        owned_plan(session, owner, pid).active = False


def list_plans(owner):
    with SessionLocal() as session:
        return [plan_dict(row) | {"name": med.name, "unit": med.stock_unit}
                for row, med in MedicineRepository(session).plans_with_medicines(owner)]


def task_items(session, owner, day):
    tasks = {}
    for plan, med in MedicineRepository(session).plans_with_medicines(owner):
        if not plan.active or not med or med.deleted or plan.start_date > day or (plan.end_date and day > plan.end_date):
            continue
        for slot in json.loads(plan.times):
            tid = f"{plan.id}:{day}:{slot}"
            tasks[tid] = {"id":tid,"plan_id":plan.id,"date":day,"time":slot,"name":med.name,"quantity":plan.quantity,"unit":med.stock_unit,"status":"missed" if day < cabinet_today().isoformat() else "pending"}
    checkins = session.scalars(select(MedicineCheckinORM).where(MedicineCheckinORM.owner_id == owner, MedicineCheckinORM.day == day))
    for checkin in checkins:
        movement = session.get(MedicineMovementORM, checkin.ledger_id)
        if movement and not movement.undone_by:
            tid = f"{checkin.plan_id}:{day}:{checkin.time}"
            tasks[tid] = {"id":tid,"plan_id":checkin.plan_id,"date":day,"time":checkin.time,"name":checkin.name,"quantity":checkin.quantity,"unit":checkin.unit,"status":"taken","movement_id":movement.id}
    return sorted(tasks.values(), key=lambda item: (item["time"], item["id"]))


def daily(owner, day=None):
    day = (day or cabinet_today()).isoformat()
    with SessionLocal() as session:
        tasks = task_items(session, owner, day)
    taken = sum(task["status"] == "taken" for task in tasks)
    missed = sum(task["status"] == "missed" for task in tasks)
    return {"date":day,"tasks":tasks,"adherence":{"taken":taken,"total":len(tasks),"missed":missed,"rate":taken / len(tasks) if tasks else 0}}


def check_in(owner, pid, payload):
    day = payload.date.isoformat()
    with transaction() as session:
        plan = owned_plan(session, owner, pid)
        existing = session.scalar(select(MedicineCheckinORM).where(MedicineCheckinORM.plan_id == pid, MedicineCheckinORM.day == day, MedicineCheckinORM.time == payload.time))
        if existing:
            movement = session.get(MedicineMovementORM, existing.ledger_id)
            if movement.undone_by:
                fail("该次打卡已撤销，不可重复扣减")
            previous = session.scalar(select(MedicineMovementORM).where(MedicineMovementORM.owner_id == owner, MedicineMovementORM.request_id == payload.request_id))
            if previous and previous.id != movement.id:
                fail("幂等键已用于其他请求")
            return {"status":"taken","movement":movement_dict(movement)}
        if payload.date != cabinet_today():
            fail("仅可打卡今日计划")
        if not plan.active or plan.start_date > day or (plan.end_date and plan.end_date < day) or payload.time not in json.loads(plan.times):
            fail("该时段没有有效计划")
        med = owned(session, owner, plan.medicine_id)
        movement = perform_movement(session, owner, med.id, "consume", plan.quantity, payload.request_id, payload.batch_id, f"checkin:{pid}:{day}:{payload.time}")
        session.add(MedicineCheckinORM(id="check_"+uuid4().hex, owner_id=owner, plan_id=pid, day=day, time=payload.time, ledger_id=movement.id, name=med.name, quantity=plan.quantity, unit=med.stock_unit))
        return {"status":"taken","movement":movement_dict(movement)}


def overview(owner, day=None):
    medicines = list_medicines(owner)
    groups = {}
    reminders = []
    for med in medicines:
        group = groups.setdefault(med.group_id, {"id":med.group_id,"name":med.name,"stock":0,"stock_unit":med.stock_unit,"batches":[]})
        group["batches"].append(med.model_dump(by_alias=True))
        if usable(med, cabinet_today()):
            group["stock"] += med.stock
        if not med.stock_verified:
            reminders.append({"medicine_id":med.id,"kind":"unverified","name":med.name})
        try:
            remaining = (date.fromisoformat(med.expire)-cabinet_today()).days
            if remaining <= med.expiry_days and med.stock > 0:
                reminders.append({"medicine_id":med.id,"kind":"expired" if remaining < 0 else "expiry","name":med.name,"days":remaining})
        except ValueError:
            reminders.append({"medicine_id":med.id,"kind":"unknown_expiry","name":med.name})
    for group in groups.values():
        threshold = max(m.low_stock_threshold for m in medicines if m.group_id == group["id"])
        if group["stock"] <= threshold:
            reminders.append({"medicine_id":group["batches"][0]["id"],"group_id":group["id"],"kind":"low_stock","name":group["name"]})
    return {"groups":list(groups.values()),"reminders":reminders,"plans":list_plans(owner),**daily(owner, day),"stats":{"groups":len(groups),"batches":len(medicines)}}


def notification_due_items(now):
    # Manual schedules use Beijing time, independently of the Docker host timezone.
    local = (now if now.tzinfo else now.replace(tzinfo=timezone.utc)).astimezone(CABINET_TIMEZONE)
    day = local.date().isoformat()
    result = []
    with SessionLocal() as session:
        from app.db.member_scope import CURRENT_MEMBER, MemberScope
        from app.db.models import FamilyMemberORM
        members = list(session.scalars(select(FamilyMemberORM).where(FamilyMemberORM.archived.is_(False))))
        for member in members:
            token = CURRENT_MEMBER.set(MemberScope(member.owner_id, member.id))
            try:
                result.extend(_member_due_items(member.owner_id, member.id, local, day))
            finally:
                CURRENT_MEMBER.reset(token)
    return result


def _member_due_items(owner, member_id, local, day):
    result = []
    with SessionLocal() as session:
        for task in task_items(session, owner, day):
            due = datetime.combine(local.date(), time.fromisoformat(task["time"]), local.tzinfo)
            if task["status"] == "pending" and due <= local:
                result.append({"owner_id":owner,"kind":"dose","entity_id":task["id"],"due_at":due.astimezone(timezone.utc).replace(tzinfo=None),"title":"用药计划提醒","name":task["name"],"quantity":task["quantity"],"unit":task["unit"]})
        for reminder in overview(owner)["reminders"]:
            if reminder["kind"] not in {"low_stock", "expiry"}:
                continue
            med = session.get(MedicineORM, reminder["medicine_id"])
            if not med.stock_verified:
                continue
            due = datetime.combine(local.date(), time.min, local.tzinfo)
            result.append({"owner_id":owner,"kind":reminder["kind"],"entity_id":member_id + ':' + reminder.get("group_id", med.id),"due_at":due.astimezone(timezone.utc).replace(tzinfo=None),"title":"库存提醒","name":med.name,"quantity":med.stock,"unit":med.stock_unit})
    return result
