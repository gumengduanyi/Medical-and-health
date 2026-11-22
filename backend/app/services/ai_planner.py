"""Bounded semantic parameter parsing. No SQL, ownership, or arbitrary URL fields."""
import json
import re
import time
from contextvars import ContextVar
from urllib import request

from app.core.config import settings
from app.schemas.ai import QueryPlan, QueryArguments, ToolCall
from app.services import ai_data_tools, medicine_management

OPENER = request.build_opener(request.ProxyHandler({}))
TOTAL_SECONDS = 90
MAX_CALLS = 6
CURRENT_BUDGET = ContextVar('ai_budget', default=None)


def check_budget(*, consume=False, timeout=None):
    budget = CURRENT_BUDGET.get()
    if budget is None:
        return timeout
    if consume:
        budget.consume()
    remaining = budget.remaining()
    return min(timeout, remaining) if timeout is not None else remaining


class Budget:
    def __init__(self):
        self.deadline = time.monotonic() + TOTAL_SECONDS
        self.calls = 0
        self.rounds = 0

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('AI request budget exhausted')
        return remaining

    def consume(self):
        self.remaining()
        if self.calls >= MAX_CALLS:
            raise ValueError('AI tool budget exhausted')
        self.calls += 1


def parse_plan(message: str, budget: Budget) -> QueryPlan:
    if budget.rounds >= 2:
        raise ValueError('AI planning budget exhausted')
    budget.rounds += 1
    schema = QueryPlan.model_json_schema()
    payload = {
        'model': settings.fast_llm_model, 'stream': False, 'format': schema,
        'options': {'temperature': 0, 'num_predict': 700},
        'messages': [
            {'role': 'system', 'content': (
                '你只解析查询意图与明确参数，不回答医学问题。只能从当前问题提取参数，不补造药名、指标或日期。'
                '个人查询只允许数据库工具；不得生成owner_id、profile_id、SQL、网址。'
                '不明确则intent=clarify并提出一个简短问题。只输出符合schema的JSON。'
                f'当前日期是{medicine_management.cabinet_today().isoformat()}。Schema: {json.dumps(schema, ensure_ascii=False)}')},
            {'role': 'user', 'content': message},
        ],
    }
    req = request.Request(settings.local_llm_base_url.rstrip('/') + '/api/chat',
                          data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    with OPENER.open(req, timeout=min(20, budget.remaining())) as response:
        result = json.load(response)
    return QueryPlan.model_validate_json(result.get('message', {}).get('content', ''))


def validate_personal_plan(plan: QueryPlan, message: str) -> None:
    if plan.intent not in ('personal_query', 'clarify'):
        raise ValueError('Personal question cannot be routed to web search')
    if plan.intent == 'clarify' and plan.calls:
        raise ValueError('Clarification cannot execute a tool')
    if plan.intent == 'personal_query' and not plan.calls:
        raise ValueError('Personal plan must specify a supported query')
    for call in plan.calls:
        if call.name not in ai_data_tools.TOOL_NAMES:
            raise ValueError('Only database tools may handle this personal plan')
        args = call.arguments
        requested_metrics = [alias for aliases in ai_data_tools.METRIC_NAMES.values() for alias in aliases
                             if ai_data_tools._mentions_metric(message, alias)]
        if call.name in ('query_my_reports', 'analyze_my_metric_trend') and requested_metrics:
            if not args.metric or not any(args.metric.casefold() == metric.casefold() for metric in requested_metrics):
                raise ValueError('Planner omitted or changed the explicitly requested metric')
        allowed = {
            'get_my_profile': {'fields'},
            'query_my_reports': {'metric', 'date_from', 'date_to', 'selection', 'report_id'},
            'analyze_my_metric_trend': {'metric', 'date_from', 'date_to', 'selection', 'report_id', 'last_n'},
            'query_my_medicines': {'medicine_id', 'medicine_name', 'specification', 'manufacturer', 'approval_number', 'cabinet_filter', 'include_personal_dose'},
            'query_my_visits': {'date_from', 'date_to', 'selection'},
        }[call.name]
        defaults = QueryArguments().model_dump()
        if any(value != defaults[key] for key, value in args.model_dump().items() if key not in allowed):
            raise ValueError('Tool has incompatible arguments')
        if args.topic:
            raise ValueError('Public topic is not an allowed personal query parameter')
        if args.include_personal_dose and not any(word in message for word in ('个人用法', '个人用药', '医嘱', '我怎么吃', '我的用法')):
            raise ValueError('Personal medication directions were not requested')
        if call.name in ('query_my_reports', 'analyze_my_metric_trend'):
            reference = re.search(r'报告ID[：:]\s*([A-Za-z0-9_-]+)', message, re.I)
            if reference and args.report_id != reference.group(1):
                raise ValueError('Planner dropped the selected report identifier')
        if call.name == 'query_my_medicines':
            reference = re.search(r'(?:批次\s*ID|medicine_id)[：:]\s*([A-Za-z0-9_-]+)', message, re.I)
            if reference and args.medicine_id != reference.group(1):
                raise ValueError('Planner dropped the selected medicine identifier')
            for field, label in (('medicine_name', '药名|藥名|药品名称|藥品名稱'),
                                 ('specification', '规格|規格'),
                                 ('manufacturer', '厂家|廠家|生产厂家|制造商|manufacturer'),
                                 ('approval_number', '批准文号|批准文號')):
                requested = re.search(rf'(?:{label})[：:]\s*([^；;，,。？?\n]+)', message, re.I)
                if field == 'specification' and requested is None:
                    requested = ai_data_tools.STRENGTH_PATTERN.search(message)
                if requested and ai_data_tools._normalise(getattr(args, field)) != ai_data_tools._normalise(requested.group(1)):
                    raise ValueError('Planner dropped an explicit medicine filter')
            if any(word in message for word in ('个人用法', '个人用药', '医嘱', '我怎么吃', '我的用法')) and not args.include_personal_dose:
                raise ValueError('Planner dropped requested personal medication directions')
            filters = [name for name, words in (('expired', ('过期', '過期')),
                       ('expiring', ('临期', '快到期')), ('low_stock', ('低库存', '补货', '不足')))
                       if any(word in message for word in words)]
            if len(filters) > 1 or filters and args.cabinet_filter != filters[0]:
                raise ValueError('Planner dropped or combined unsupported cabinet filters')
        if call.name in ('query_my_reports', 'analyze_my_metric_trend') and not args.metric and not args.report_id:
            if not any(term in message for term in ('报告', '体检', '指标', '记录')):
                raise ValueError('No report or metric was requested')
        if call.name == 'query_my_medicines' and not any(term in message for term in ('药', '藥', '库存', '批次', '过期')):
            raise ValueError('Cabinet was not requested')
        if call.name == 'query_my_visits' and not any(term in message for term in ('诊', '就医', '看病', '门诊', '医院')):
            raise ValueError('Visits were not requested')
        for value in (args.report_id, args.medicine_id, args.metric, args.medicine_name,
                      args.specification, args.manufacturer, args.approval_number):
            if value and ai_data_tools._normalise(value) not in ai_data_tools._normalise(message):
                raise ValueError('Planner invented an identifier or query value')
        if call.name == 'get_my_profile' and not args.fields:
            if not any(word in message for word in ('档案', '资料', '个人信息')):
                raise ValueError('Unscoped profile read is not allowed')
        if args.fields and not any(word in message for word in ('档案', '资料', '个人信息')):
            for field in args.fields:
                if not any(word in message for word in ai_data_tools.PROFILE_FIELDS[field]):
                    raise ValueError('Unrequested profile field')
        if args.date_from and args.date_to and (args.date_to - args.date_from).days > 3660:
            raise ValueError('Date window exceeds tool limit')
        if args.date_from:
            start, end = ai_data_tools._date_window(message, medicine_management.cabinet_today())
            if args.date_from != start or (args.date_to or args.date_from) != (end or start):
                raise ValueError('Planner invented or changed a date window')
        else:
            requested_start, _ = ai_data_tools._date_window(message, medicine_management.cabinet_today())
            if requested_start and call.name in ('query_my_reports', 'analyze_my_metric_trend', 'query_my_visits'):
                raise ValueError('Planner dropped the requested date window')
        if args.selection == 'history' and not args.date_from and not any(
            word in message for word in ('历史', '全部', '所有', '每次', '趋势', '变化', '对比', '比较', '两次', '2次')):
            raise ValueError('Historical records were not requested')
        requested_n = re.search(r'(?:最近|近)([2-9]|1[0-9]|20|两|二)次', message)
        expected_n = 2 if requested_n and requested_n.group(1) in ('两', '二') else int(requested_n.group(1)) if requested_n else 0
        if call.name == 'analyze_my_metric_trend' and args.last_n != expected_n:
            raise ValueError('Planner changed the requested number of measurements')
        if args.cabinet_filter != 'all':
            words = {'expired': ('过期', '過期'), 'expiring': ('临期', '快到期'), 'low_stock': ('低库存', '补货', '不足')}
            if not any(word in message for word in words[args.cabinet_filter]):
                raise ValueError('Unrequested cabinet filter')


def deterministic_plan(message: str, tools: list[str]) -> QueryPlan | None:
    """Typed path for unambiguous fields; richer database-language adapters remain available."""
    calls = []
    for tool in tools:
        if tool == 'get_my_profile':
            fields = [key for key, words in ai_data_tools.PROFILE_FIELDS.items() if any(word in message for word in words)]
            calls.append(ToolCall(name=tool, arguments=QueryArguments(fields=fields)))
        elif tool in ('query_my_reports', 'analyze_my_metric_trend'):
            report_reference = re.search(r'报告ID[：:]\s*([A-Za-z0-9_-]+)', message, re.I)
            metrics = [alias for aliases in ai_data_tools.METRIC_NAMES.values() for alias in aliases
                       if ai_data_tools._mentions_metric(message, alias)]
            if not metrics:
                remainder = message
                for word in ('我的', '最近一次', '最新', '报告', '体检', '全部指标', '所有指标', '是多少', '多少', '查看', '查询', '的', '历史', '全部', '所有', '每次', '今天', '昨天', '本月', '今年', '上个月'):
                    remainder = remainder.replace(word, '')
                remainder = re.sub(r'\d{4}-\d{2}-\d{2}|(?:最近|近|过去)\d+天|[\s，。？！?；;至到]', '', remainder)
                if remainder and not report_reference:
                    return None
            if any(word in message for word in ('同时', '而且', '筛选')):
                return None
            if not metrics and not any(word in message for word in ('报告', '体检', '全部指标', '所有指标')):
                return None
            metric = max(metrics, key=len) if metrics else ''
            # Multiple independently requested metrics stay with the exact existing adapter.
            if any(alias not in metric and metric not in alias for alias in metrics):
                return None
            start, end = ai_data_tools._date_window(message, medicine_management.cabinet_today())
            historical = any(word in message for word in ('历史', '全部', '所有', '每次'))
            count = re.search(r'(?:最近|近)([2-9]|1[0-9]|20|两|二)次', message)
            last_n = (2 if count.group(1) in ('两', '二') else int(count.group(1))) if count and tool == 'analyze_my_metric_trend' else 0
            calls.append(ToolCall(name=tool, arguments=QueryArguments(
                metric=metric, report_id=report_reference.group(1) if report_reference else '',
                date_from=start, date_to=end, last_n=last_n, selection='history' if historical or start else 'latest')))
        elif tool == 'query_my_visits':
            start, end = ai_data_tools._date_window(message, medicine_management.cabinet_today())
            historical = bool(start) or any(word in message for word in ('历史', '全部', '所有', '最近'))
            calls.append(ToolCall(name=tool, arguments=QueryArguments(
                date_from=start, date_to=end, selection='history' if historical and '最近一次' not in message else 'latest')))
        elif tool == 'query_my_medicines':
            reference = re.search(r'(?:批次ID|medicine_id)[：:]\s*([A-Za-z0-9_-]+)', message, re.I)
            if reference:
                if any(word in message for word in ('规格', '厂家', '制造商', '批准文号', '药名')):
                    return None
                calls.append(ToolCall(name=tool, arguments=QueryArguments(
                    medicine_id=reference.group(1), include_personal_dose=any(
                        word in message for word in ('个人用法', '个人用药', '医嘱', '我怎么吃', '我的用法')))))
            elif any(word in message for word in ('药箱', '哪些药', '所有药', '全部药')):
                filters = sum(bool(any(word in message for word in words)) for words in (('过期',), ('临期', '快到期'), ('低库存', '补货')))
                if filters > 1:
                    return None
                if any(word in message for word in ('规格', '厂家', '制造商', '批准文号', '药名', '说明书', '个人用法', '医嘱')) or ai_data_tools.STRENGTH_PATTERN.search(message):
                    return None
                remaining = message
                for word in ('我的', '我现在的', '当前', '现在', '药箱', '哪些药', '所有药', '全部药',
                             '库存', '清单', '列表', '过期', '临期', '快到期', '低库存', '补货',
                             '需要', '有哪些', '有什么', '多少', '查询', '查看', '里面', '里', '的', '了', '有', '药'):
                    remaining = remaining.replace(word, '')
                if re.sub(r'[\s，。！？?；;]+', '', remaining):
                    return None
                cabinet_filter = 'expired' if '过期' in message else 'expiring' if any(word in message for word in ('临期', '快到期')) else 'low_stock' if any(word in message for word in ('补货', '低库存')) else 'all'
                calls.append(ToolCall(name=tool, arguments=QueryArguments(cabinet_filter=cabinet_filter)))
            else:
                return None
        else:
            return None
    return QueryPlan(intent='personal_query', calls=calls) if calls else None
