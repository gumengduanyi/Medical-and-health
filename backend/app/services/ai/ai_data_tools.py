"""Deterministic, owner-scoped database tools for AI evidence, never vector documents."""
from __future__ import annotations

from datetime import date, timedelta
import json
import re
import unicodedata

from sqlalchemy import case, select

from app.db.models import MedicalRecordORM, MedicalRecordItemORM, ReportORM, VisitRecordORM
from app.db.session import SessionLocal
from app.schemas.models import MedicalRecord, MedicalRecordItem, RagSource
from app.schemas.ai import QueryArguments, ToolCall
from app.services.platform import data_store
from app.services.health import health_workflows
from app.services.medicines import medicine_management

MAX_ROWS = 20
MAX_QUERY_ROWS = 2000
MAX_EVIDENCE_CHARS = 18000
STRENGTH_PATTERN = re.compile(
    r'(?<![A-Za-z0-9.])(\d+(?:[.,]\d+)?\s*(?:mg|mcg|μg|µg|g|ml)(?:\s*/\s*(?:\d+(?:[.,]\d+)?\s*)?(?:ml|g))?)(?![A-Za-z0-9]|\s*/)', re.I)
TOOL_NAMES = frozenset({
    "get_my_profile", "query_my_reports", "analyze_my_metric_trend",
    "query_my_medicines", "query_my_visits",
})
REPORT_TERMS = ("报告", "報告", "体检", "化验", "檢驗", "指标", "血糖", "血压", "血脂", "胆固醇", "肌酐", "糖化", "glucose", "hba1c")
METRIC_NAMES = {
    "空腹血糖": ("空腹血糖", "空腹葡萄糖", "fasting glucose", "fbg"),
    "血糖": ("血糖", "葡萄糖", "glucose"),
    "糖化血红蛋白": ("糖化血红蛋白", "糖化血紅蛋白", "hba1c", "hemoglobin a1c"),
    "肌酐": ("肌酐", "creatinine"),
    "总胆固醇": ("总胆固醇", "總膽固醇", "total cholesterol"),
    "收缩压": ("收缩压", "收縮壓", "systolic"),
    "舒张压": ("舒张压", "舒張壓", "diastolic"),
}
TREND_TERMS = ("趋势", "趨勢", "变化", "變化", "对比", "比较", "升高", "降低", "trend")
MEDICINE_TERMS = ("药", "藥", "库存", "庫存", "过期", "過期", "有效期", "用药", "服用", "剩余", "补货", "剩多少", "还有多少", "多少片")
VISIT_TERMS = ("就诊", "就診", "看病", "诊疗", "診療", "门诊", "医生说", "医嘱记录", "诊断记录")
PROFILE_FIELDS = {
    "name": ("姓名", "名字"), "sex": ("性别",), "age": ("年龄", "几岁"),
    "height": ("身高",), "weight": ("体重",),
    "allergy": ("过敏", "過敏"), "disease": ("既往", "病史", "疾病"),
    "family_history": ("家族",),
}


def _normalise(value: str) -> str:
    return re.sub(r"[\s_（）()：:]+", "", unicodedata.normalize("NFKC", value).casefold())


def _evidence(tool: str, content: dict, source_type: str, title: str) -> RagSource:
    encoded = json.dumps(content, ensure_ascii=False, default=str)
    if len(encoded) > MAX_EVIDENCE_CHARS:
        raise ValueError("查询结果过长，请指定指标、药品或缩小时间范围，不会静默丢弃结果")
    metadata = {"tool_name": tool, "retrieval": "database", "owner_scoped": True,
                "as_of": medicine_management.cabinet_today().isoformat()}
    rows = content.get("results", [])
    for key in ("report_id", "record_id", "medicine_id", "visit_id"):
        ids = {row.get(key) for row in rows if row.get(key)}
        if rows and len(ids) == 1 and all(row.get(key) for row in rows):
            metadata[key] = next(iter(ids))
    return RagSource(
        id="database:" + tool, title=title, source_type=source_type,
        excerpt=encoded, score=1.0, metadata=metadata,
    )


def plan_tools(query: str, *, personal: bool, owner_id: str | None) -> list[str]:
    if not personal or not owner_id:
        return []
    folded = query.casefold()
    tools = []
    report_question = any(word in folded for word in REPORT_TERMS) or any(
        alias in folded for aliases in METRIC_NAMES.values() for alias in aliases
    )
    generic_trend = any(word in folded for word in TREND_TERMS) and not any(
        word in folded for word in (*MEDICINE_TERMS, *VISIT_TERMS, *PROFILE_FIELDS['weight'], *PROFILE_FIELDS['age'])
    )
    if report_question or generic_trend:
        tools.append("analyze_my_metric_trend" if any(word in folded for word in TREND_TERMS) else "query_my_reports")
    if any(word in folded for word in MEDICINE_TERMS):
        tools.append("query_my_medicines")
    if any(word in folded for word in VISIT_TERMS):
        tools.append("query_my_visits")
    if any(term in folded for terms in PROFILE_FIELDS.values() for term in terms) or any(
        term in folded for term in ("健康档案", "我的资料", "我的档案", "个人信息", "健康情况")
    ):
        tools.append("get_my_profile")
    return tools


def _date_window(query: str, today: date) -> tuple[date | None, date | None]:
    explicit = re.findall(r"(?<!\d)(\d{4}-\d{2}-\d{2})(?!\d)", query)
    if explicit:
        dates = [date.fromisoformat(value) for value in explicit]
        if len(dates) > 2 or dates != sorted(dates):
            raise ValueError("请提供按先后顺序排列的一个日期或两个起止日期")
        return dates[0], dates[-1]
    days = re.search(r"(?:最近|近|过去)(\d{1,4})天", query)
    if days:
        count = int(days.group(1))
        if not 1 <= count <= 3660:
            raise ValueError("查询天数须在 1–3660 天之间")
        return today - timedelta(days=count - 1), today
    if re.search(r'\d{4}年|\d{1,2}月|上周|本周|去年|上月', query) and '上个月' not in query:
        raise ValueError('请用 YYYY-MM-DD 起止日期明确时间范围，未忽略不支持的日期表述')
    if re.search(r"(?:最近|近|过去).{0,6}(?:周|月|年|天)", query) and not any(
        word in query for word in ("上个月", "最近一次", "最近的", "今年", "本月")
    ):
        raise ValueError("请用 YYYY-MM-DD 起止日期或最近 N 天明确时间范围")
    if "今年" in query:
        return date(today.year, 1, 1), today
    if "本月" in query:
        return today.replace(day=1), today
    if "上个月" in query:
        end = today.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    if "今天" in query:
        return today, today
    if "昨天" in query:
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    return None, None


def _profile(owner: str, query: str) -> dict:
    profile = data_store.get_profile(owner)
    fields = [field for field, terms in PROFILE_FIELDS.items() if any(word in query for word in terms)]
    if not fields:
        fields = list(PROFILE_FIELDS)
    values = {field: getattr(profile, field) for field in fields}
    for field, typed in (('age', 'age_years'), ('height', 'height_cm'), ('weight', 'weight_kg')):
        if field in values:
            values[field] = getattr(profile, typed)
    states = {field: getattr(profile, field + '_status') for field in fields
              if field in ('allergy', 'disease', 'family_history')}
    for field, state in states.items():
        if state == 'unknown':
            values[field] = ''
        elif state == 'none':
            values[field] = '明确否认'
    return {"status": "ready", "fields": values, 'history_states': states, "missing": [k for k, v in values.items() if v in ("", None)],
            "notice": "只读取当前账号所选成员本轮所需字段；空值表示未知，明确否认与未知分开，不推测个人事实。"}


def _report_rows(owner: str, query: str, today: date, report_id: str = '') -> list[dict]:
    start, end = _date_window(query, today)
    linked = (select(ReportORM.record_id, ReportORM.owner_id,
                     ReportORM.report_time, ReportORM.report_date, ReportORM.name, ReportORM.id)
              .where(ReportORM.owner_id == owner).subquery())
    effective_date = case(
        (linked.c.report_time != "", linked.c.report_date), else_=MedicalRecordORM.record_date)
    statement = (select(MedicalRecordORM, MedicalRecordItemORM, linked.c.id.label("report_id"),
                        linked.c.name.label("report_name"), effective_date.label("report_date"))
                 .outerjoin(MedicalRecordItemORM, MedicalRecordItemORM.record_id == MedicalRecordORM.id)
                 .outerjoin(linked, linked.c.record_id == MedicalRecordORM.id)
                 .where(MedicalRecordORM.owner_id == owner,
                        MedicalRecordORM.status.in_(["已确认", "confirmed"]))
                 .order_by(effective_date.desc(), MedicalRecordORM.id, MedicalRecordItemORM.position))
    if report_id:
        statement = statement.where(linked.c.id == report_id)
    with SessionLocal() as session:
        if session.execute(statement.where(effective_date.is_(None)).limit(1)).first():
            raise ValueError('存在检查日期无效或缺失的已确认记录，请先核对日期，未将其静默排除')
        if start:
            statement = statement.where(effective_date >= start)
        if end:
            statement = statement.where(effective_date <= end)
        rows = session.execute(statement.limit(MAX_QUERY_ROWS + 1)).all()
        if len(rows) > MAX_QUERY_ROWS:
            raise ValueError("报告条目过多，请缩小时间范围后查询，未基于截断数据计算趋势")
        results = []
        for record, item, report_id, name, when in rows:
            try:
                parsed = date.fromisoformat(str(when)[:10])
            except ValueError as exc:
                raise ValueError("存在检查日期无效的已确认记录，请先核对日期，未将其静默排除") from exc
            if (start and parsed < start) or (end and parsed > end):
                continue
            results.append({"record_id": record.id, "report_id": report_id,
                            "report_name": name or record.title, "date": parsed.isoformat(),
                            "label": item.label if item else "", "value": item.value if item else "",
                            "unit": item.unit if item else "", "reference": item.reference if item else "",
                            "status": item.status if item else "",
                            "content": record.content[:2000] if item is None else ""})
    return results


def _mentions_metric(query: str, term: str) -> bool:
    q = unicodedata.normalize("NFKC", query).casefold()
    normalized = _normalise(term)
    if re.fullmatch(r"[a-z0-9]+", normalized):
        words = unicodedata.normalize('NFKC', term).casefold().split()
        phrase = r'\s+'.join(re.escape(word) for word in words)
        return bool(re.search(rf"(?<![a-z0-9]){phrase}(?![a-z0-9])", q))
    return normalized in _normalise(query)


def _select_metrics(rows: list[dict], query: str) -> list[dict]:
    labels = {row["label"] for row in rows if row["label"]}

    terms = {label for label in labels if _mentions_metric(query, label)}
    terms.update(alias for aliases in METRIC_NAMES.values() for alias in aliases if _mentions_metric(query, alias))
    # A specific metric such as fasting glucose must not also select generic glucose.
    terms = {term for term in terms if not any(
        _normalise(term) != _normalise(other) and _normalise(term) in _normalise(other)
        for other in terms
    )}
    if not terms:
        if any(word in query for word in ("报告", "報告", "体检", "化验", "全部指标", "所有指标")):
            remaining = re.sub(r'\d{4}-\d{2}-\d{2}|(?:最近|近|过去)\d+天', '', query)
            for word in ('最近一次', '最新', '最近的', '健康检查', '体检报告', '检查结果', '需要注意什么',
                         '怎么样', '如何', '是什么', '值是多少', '是多少', '多少', '我的', '本人', '帮我',
                         '报告', '報告', '体检', '化验', '全部', '所有', '指标', '历史', '每次',
                         '要注意什么', '这份', '这张', '这个', '分析', '解读', '看看', '查看', '查询', '结果', '今年', '本月', '上个月',
                         '今天', '昨天', '请', '的', '呢', '至', '到'):
                remaining = remaining.replace(word, '')
            return [] if re.sub(r'[\s，。？！?！、；;]+', '', remaining) else rows
        raise ValueError("请明确要查询的报告指标名称，不会用其他指标替代")
    accepted = {_normalise(term) for term in terms}
    for aliases in METRIC_NAMES.values():
        if accepted.intersection(_normalise(alias) for alias in aliases):
            accepted.update(_normalise(alias) for alias in aliases)
    selected = {label for label in labels if _normalise(label) in accepted}
    return [row for row in rows if row["label"] in selected]


def _reports(owner: str, query: str, today: date, *, trend: bool, report_id: str = '', last_n: int = 0) -> dict:
    rows = _select_metrics(_report_rows(owner, query, today, report_id), query)
    if not rows:
        return {"status": "empty", "results": [], "notice": "未找到当前账号在指定时间内的已确认报告，不使用未确认 OCR。"}
    start, end = _date_window(query, today)
    latest = not trend and not (start or end) and not any(word in query for word in ("历史", "全部", "所有", "每次"))
    if any(word in query for word in ("最近一次", "最新", "最近的")):
        latest = not trend
    if latest:
        named_metric = any(_normalise(row['label']) in _normalise(query) for row in rows if row['label'])
        named_metric = named_metric or any(_normalise(alias) in _normalise(query)
                                          for aliases in METRIC_NAMES.values() for alias in aliases)
        if not named_metric:
            latest_date = max(row['date'] for row in rows)
            rows = [row for row in rows if row['date'] == latest_date]
        else:
            latest_dates = {}
            for row in rows:
                key = (row['label'], row['unit'])
                latest_dates[key] = max(latest_dates.get(key, ''), row['date'])
            rows = [row for row in rows if row['date'] == latest_dates[(row['label'], row['unit'])]]
    if trend:
        if last_n:
            dates_by_metric = {}
            for row in rows:
                dates_by_metric.setdefault((row['label'], row['unit']), set()).add(row['date'])
            selected_dates = {key: set(sorted(dates, reverse=True)[:last_n]) for key, dates in dates_by_metric.items()}
            rows = [row for row in rows if row['date'] in selected_dates[(row['label'], row['unit'])]]
        source_rows = {str(i): row for i, row in enumerate(rows)}
        records = [MedicalRecord(id=str(i), title=row["report_name"], date=row["date"],
                                 status="已确认", items=[MedicalRecordItem(
                                     label=row["label"], value=row["value"], unit=row["unit"], reference=row["reference"])])
                   for i, row in enumerate(rows) if row["label"]]
        result = health_workflows.analyze_trends(records)
        for group in result["trends"]:
            for point in group["points"]:
                source = source_rows[point["record_id"]]
                point.update(record_id=source["record_id"], report_id=source["report_id"])
            group["point_count"] = len(group["points"])
            if len(group["points"]) > MAX_ROWS:
                raise ValueError("趋势点超过 20 个，请缩小时间范围，未把截断结果当作完整趋势")
        for item in result["excluded"]:
            source = source_rows[item["record_id"]]
            item["record_id"] = source["record_id"]
        result['excluded_count'] = len(result['excluded'])
        result['excluded_truncated'] = len(result['excluded']) > MAX_ROWS
        result["excluded"] = result["excluded"][:MAX_ROWS]
        result["total_groups"] = len(result["trends"])
        if len(result["trends"]) > MAX_ROWS:
            raise ValueError("指标种类过多，请指定指标后查询趋势")
        return {"status": "ready", **result}
    return {"status": "ready", "selection": "latest" if latest else "history",
            "results": rows[:MAX_ROWS], "total": len(rows), "truncated": len(rows) > MAX_ROWS,
            "notice": "日期按原报告日期；同日多条全部保留，不擅自挑选。数值与参考范围来自已确认记录，不构成诊断。"}


def _medicines(owner: str, query: str, today: date) -> dict:
    medicines = data_store.list_medicines(owner)
    named = [m for m in medicines if _normalise(m.name) in _normalise(query)]
    batch = re.search(r"(?:批次ID|批次 ID|medicine_id)[：:]\s*([a-zA-Z0-9_-]+)", query, re.I)
    explicit_name = re.search(r"(?:药名|藥名|药品名称|藥品名稱)[：:]\s*([^；;，,。？?\n]+)", query)
    if explicit_name:
        medicines = [m for m in medicines if _normalise(m.name) == _normalise(explicit_name.group(1))]
    elif named:
        medicines = [m for m in named if not any(
            _normalise(m.name) != _normalise(other.name)
            and _normalise(m.name) in _normalise(other.name) for other in named)]
    elif not batch and any(word in query for word in ("说明书", "用法", "怎么吃", "禁忌", "副作用")):
        return {"status": "needs_selection", "results": [],
                "notice": "请指定药箱中的药名或一个批次，不会用其他药品替代。"}
    elif not batch:
        remaining = query
        for word in ('我的', '本人', '当前', '现在', '查询', '查看', '请问', '请', '一下', '药箱', '药品',
                     '哪些药', '所有药', '全部药', '库存', '清单', '列表', '还剩', '剩多少', '还有多少',
                     '多少片', '有什么药', '有哪些药', '里面', '补货', '不足', '快没', '低库存', '过期', '临期', '快到期', '有效期',
                     '是否', '有没有', '需要', '的', '了', '有', '里', '我'):
            remaining = remaining.replace(word, '')
        if re.sub(r'[\s，。？！?！、；;]+', '', remaining):
            return {'status': 'needs_selection', 'results': [],
                    'notice': '没有确认要查询的药品名称，请指定药名或批次；未用其他药品库存替代。'}
    if batch:
        medicines = [m for m in medicines if m.id == batch.group(1)]
    strength = re.search(r"(?:规格|規格)[：:]\s*([^；;，,。？?\n]+)", query)
    if strength is None:
        strength = STRENGTH_PATTERN.search(query)
    maker = re.search(r"(?:厂家|廠家|生产厂家|制造商|manufacturer)[：:]\s*([^；;，,。？?\n]+)", query, re.I)
    approval = re.search(r'(?:批准文号|批准文號)[：:]\s*([^；;，,。？?\n]+)', query)
    if strength:
        medicines = [m for m in medicines if _normalise(m.specification) == _normalise(strength.group(1))]
    if maker:
        medicines = [m for m in medicines if _normalise(m.manufacturer) == _normalise(maker.group(1))]
    if approval:
        medicines = [m for m in medicines if _normalise(m.approval_number) == _normalise(approval.group(1))]
    inspection = health_workflows.inspect_cabinet(medicines, today, None, None)
    codes = set()
    if any(word in query for word in ("过期", "過期")):
        codes.add("expired")
    if any(word in query for word in ("临期", "快到期")):
        codes.add("expiring")
    if any(word in query for word in ("有效期", "到期")) and not codes:
        codes.update(["expired", "expiring", "unknown_expiry"])
    if any(word in query for word in ("补货", "不足", "快没", "低库存")):
        codes.update(["low_stock", "stock_unverified"])
    findings = [f for f in inspection["findings"] if not codes or f["code"] in codes]
    if codes:
        matching = {f["medicine_id"] for f in findings}
        medicines = [m for m in medicines if m.id in matching]
    results = [{"medicine_id": m.id, "name": m.name, "specification": m.specification,
                "manufacturer": m.manufacturer, "approval_number": m.approval_number,
                "stock": m.stock if m.stock_verified and m.stock_unit else None,
                "stock_unit": m.stock_unit, "stock_verified": m.stock_verified,
                "expire": m.expire, "batch_number": m.batch_number} for m in medicines[:MAX_ROWS]]
    if any(word in query for word in ("个人用法", "个人用药", "医嘱", "我怎么吃", "我的用法")):
        for result, medicine in zip(results, medicines):
            result["personal_dose"] = medicine.dose
    return {"status": "ready" if results else "empty", "as_of": today.isoformat(),
            "results": results, "total": len(medicines), "truncated": len(medicines) > MAX_ROWS,
            "findings": findings[:MAX_ROWS], "notice": inspection["notice"]}


def _visits(owner: str, query: str, today: date) -> dict:
    start, end = _date_window(query, today)
    statement = select(VisitRecordORM).where(VisitRecordORM.owner_id == owner)
    if start:
        statement = statement.where(VisitRecordORM.visit_date >= start.isoformat())
    if end:
        statement = statement.where(VisitRecordORM.visit_date <= end.isoformat())
    limit = MAX_ROWS if start or end or any(word in query for word in ("历史", "全部", "所有", "最近")) else 1
    if any(word in query for word in ("最近一次", "最新")):
        limit = 1
    with SessionLocal() as session:
        rows = session.scalars(statement.order_by(VisitRecordORM.visit_date.desc(), VisitRecordORM.id).limit(limit + 1)).all()
        results = [{"visit_id": row.id, "date": row.visit_date, "hospital": row.hospital,
                    "department": row.department, "diagnosis_recorded": row.diagnosis,
                    "symptoms": row.symptoms[:1000], "advice_recorded": row.advice[:1000],
                    "medications_recorded": row.medications[:1000]} for row in rows[:limit]]
    text_truncated = any(len(value) > 1000 for row in rows[:limit]
                         for value in (row.symptoms, row.advice, row.medications))
    return {"status": "ready" if results else "empty", "results": results,
            "truncated": len(rows) > limit, "text_truncated": text_truncated,
            "notice": "这是用户保存的诊疗记录，不是 AI 作出的诊断或处方；text_truncated 为真时内容仅为节选。"}


def execute(tool: str, owner_id: str | None, query: str) -> RagSource:
    if tool not in TOOL_NAMES:
        raise ValueError("Unknown database tool")
    if not owner_id:
        raise PermissionError("Database tools require an authenticated owner")
    today = medicine_management.cabinet_today()
    if tool == "get_my_profile":
        content, kind, title = _profile(owner_id, query), "profile", "当前账号健康档案"
    elif tool in {"query_my_reports", "analyze_my_metric_trend"}:
        content = _reports(owner_id, query, today, trend=tool == "analyze_my_metric_trend")
        kind, title = "report_metric", "已确认报告指标与趋势"
    elif tool == "query_my_medicines":
        content, kind, title = _medicines(owner_id, query, today), "medicine", "当前账号药箱"
    else:
        content, kind, title = _visits(owner_id, query, today), "visit", "当前账号诊疗记录"
    return _evidence(tool, content, kind, title)


def execute_call(call: ToolCall, owner_id: str) -> RagSource:
    """Only validated fields reach deterministic adapters; identities never come from a plan."""
    if not owner_id:
        raise PermissionError('Database tool requires authentication')
    if call.name not in TOOL_NAMES:
        raise ValueError('Not a database tool')
    args = call.arguments
    from app.services.ai.ai_planner import check_budget
    check_budget()
    if args.report_id:
        with SessionLocal() as session:
            row = session.scalar(select(ReportORM).where(ReportORM.id == args.report_id, ReportORM.owner_id == owner_id))
            if row is None:
                raise PermissionError('Selected report is unavailable for this account')
    if args.medicine_id and data_store.get_medicine(args.medicine_id, owner_id) is None:
        raise PermissionError('Selected medicine is unavailable for this account')
    query = ''
    if args.date_from:
        query += args.date_from.isoformat() + '至' + (args.date_to or args.date_from).isoformat() + '；'
    if call.name == 'get_my_profile':
        query += '、'.join(PROFILE_FIELDS[field][0] for field in args.fields) or '健康档案'
    elif call.name in {'query_my_reports', 'analyze_my_metric_trend'}:
        query += (args.metric or '全部指标') + ('历史报告' if args.selection == 'history' else '最新报告')
        data = _reports(owner_id, query, medicine_management.cabinet_today(),
                        trend=call.name == 'analyze_my_metric_trend', report_id=args.report_id, last_n=args.last_n)
        return _evidence(call.name, data, 'report_metric', '当前账号已确认报告')
    elif call.name == 'query_my_medicines':
        query += '药箱库存'
        if args.include_personal_dose:
            query += '；个人用法'
        if args.medicine_id:
            query += '；批次ID：' + args.medicine_id
        if args.medicine_name:
            query += '；药名：' + args.medicine_name
        if args.specification:
            query += '；规格：' + args.specification
        if args.manufacturer:
            query += '；厂家：' + args.manufacturer
        if args.approval_number:
            query += '；批准文号：' + args.approval_number
        query += {'expired': '；过期', 'expiring': '；临期', 'low_stock': '；低库存', 'all': ''}[args.cabinet_filter]
    elif call.name == 'query_my_visits':
        query += '全部就诊记录' if args.selection == 'history' else '最近一次就诊记录'
    return execute(call.name, owner_id, query)
