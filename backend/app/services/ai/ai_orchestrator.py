"""Rule-first routing with small validated semantic plans and source-backed answers."""
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.error import URLError
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.ai import AnswerCard, FollowUpQuestion, QueryPlan, ToolCall
from app.schemas.models import ChatResponse
from app.services.ai import ai_data_tools, ai_facts, ai_planner, ai_sessions
from app.services.health import symptom_service
from app.db.member_scope import session_scope_key
from app.core.sanitizer import sanitize_message

logger = logging.getLogger(__name__)


def _execute_calls(calls, owner_id):
    def execute(call):
        started = time.monotonic()
        try:
            return ai_data_tools.execute_call(call, owner_id)
        finally:
            # 记录工具调用但不记录参数敏感内容
            logger.info('AI read tool=%s elapsed_ms=%.1f', call.name, (time.monotonic() - started) * 1000)

    if len(calls) < 2:
        return [execute(call) for call in calls]

    with ThreadPoolExecutor(max_workers=min(len(calls), 4), thread_name_prefix='ai-read') as executor:
        futures = [executor.submit(copy_context().run, execute, call)
                   for call in calls]
        return [future.result() for future in futures]


def reply(message, *, context=None, owner_id=None, history=None, document_reply=None):
    # 日志中脱敏用户消息
    logger.info('AI chat request owner=%s message_len=%d', owner_id or 'anonymous', len(message))
    logger.debug('AI chat message_preview=%s', sanitize_message(message, max_length=50))
    
    budget = ai_planner.Budget()
    token = ai_planner.CURRENT_BUDGET.set(budget)
    try:
        return _reply(message, context=context, owner_id=owner_id, history=history,
                      document_reply=document_reply, budget=budget)
    except TimeoutError:
        return ChatResponse(content='本轮处理达到时间上限，请缩小查询范围后重试。', status='unavailable')
    finally:
        ai_planner.CURRENT_BUDGET.reset(token)


def _reply(message, *, context=None, owner_id=None, history=None, document_reply=None, budget):
    from app.services.ai import rag_service
    context = {key: value for key, value in (context or {}).items()
               if key in ('session_id', 'reset_session', 'fast_mode')} if isinstance(context, dict) else {}
    if not owner_id:
        return ChatResponse(content='请先登录后使用健康助手。', status='unavailable')
    try:
        session_id, state = ai_sessions.load(session_scope_key(owner_id), str(context.get('session_id', ''))[:64], bool(context.get('reset_session')))
    except PermissionError:
        return ChatResponse(content='会话不属于当前账号，请清空对话后重试。', status='unavailable')

    def finish(answer, next_state=None):
        if next_state is not None:
            try:
                ai_sessions.save(session_scope_key(owner_id), session_id, next_state)
            except PermissionError:
                return answer.model_copy(update={'session_id': '', 'status': 'limited'})
        return answer.model_copy(update={'session_id': session_id})

    active = state.get('intent') == 'symptom_consult'
    if active and rag_service._is_social_message(message):
        active = False
    topic_change = any(word in message for word in ('换个话题', '查询报告', '我的报告', '我的药箱', '说明书', '库存', '档案', '指标', '趋势', '什么是', '知识', '原理', '作用', '报告ID', '批次ID', '查询我的', '查看我的'))
    if topic_change and not symptom_service.is_consult(message):
        active = False
    symptom, facts = symptom_service.respond(message, state.get('symptom', {}) if active else {}, active=active)
    if symptom is not None:
        return finish(symptom, {'intent': 'symptom_consult', 'symptom': facts})
    if any(word in message for word in ('推荐药', '吃什么药', '开药', '配药', '推荐一种药')):
        return finish(ChatResponse(
            content='首版只提供药品知识与说明书核对，不自动推荐适合个人的药物或计算剂量。请说明主要症状和持续时间；如要核对已有药品，请选择药名、规格、厂家或药箱批次。',
            intent='medicine_knowledge', status='needs_clarification',
            questions=[FollowUpQuestion(id='medicine_goal', text='是了解一种成分，还是核对手头某个具体产品？')]), {'intent': 'medicine_knowledge'})
    personal = rag_service._is_personal_context_query(message, []) or bool(re.search(r'(?:报告ID|批次ID|medicine_id|姓名|身份证|检查结果|既往病史)[：:]|\d{1,3}岁', message, re.I))
    compare_followup = bool(re.search(r'(?:这|最近)(?:两|二|2)次.*(?:指标|变化|比较|对比)', message))
    follow_up = message.strip() in ('继续', '它呢', '这个呢', '那这个呢', '最近一次呢', '历史呢') or compare_followup
    query = message
    selected_plan = None
    if follow_up and state.get('calls'):
        selected_plan = QueryPlan(intent='personal_query', calls=[ToolCall.model_validate(item) for item in state['calls']])
        for call in selected_plan.calls:
            if call.name in ('query_my_reports', 'analyze_my_metric_trend'):
                call.arguments.selection = 'history' if '历史' in message else 'latest'
                if compare_followup:
                    if not call.arguments.metric:
                        return finish(ChatResponse(content='请先选择要比较的具体指标；不同指标或单位不能合并计算。',
                                                   intent='clarify', status='needs_clarification'), {})
                    call.name = 'analyze_my_metric_trend'
                    call.arguments.last_n = 2
                    call.arguments.selection = 'history'
        personal = True
    if personal:
        tools = ai_data_tools.plan_tools(query, personal=True, owner_id=owner_id)
        try:
            if re.search(r'(?:大于|小于|高于|低于|超过|不少于|不多于)\s*\d', message):
                return finish(ChatResponse(content='当前不支持这类数值筛选条件。请先指定指标、日期或药品批次查询原始资料；不会忽略筛选条件扩大查询。', status='needs_clarification', intent='clarify'), {})
            if any(word in message for word in ('换算', '不包括', '排除其中')):
                return finish(ChatResponse(content='当前不支持未经核验的单位换算或排除条件。请明确指标、日期或药品批次；不会忽略这些条件执行扩大查询。', status='needs_clarification', intent='clarify'), {})
            if selected_plan:
                plan = selected_plan
            elif tools:
                plan = ai_planner.deterministic_plan(query, tools)
                if plan is None and any(word in message for word in ('换算', '筛选', '同时', '而且', '不包括')):
                    plan = ai_planner.parse_plan(query, budget)
                    if '换算' in message:
                        return finish(ChatResponse(content='当前不支持未经核验的单位换算。请查询原始指标与单位，或指定可比较的同单位记录。', status='needs_clarification', intent='clarify'), {})
            else:
                plan = ai_planner.parse_plan(query, budget)
            if plan is not None and selected_plan is None:
                ai_planner.validate_personal_plan(plan, query)
            if plan is not None and plan.intent == 'clarify':
                return finish(ChatResponse(content=plan.clarification or '请明确要查询的指标、药品或资料。',
                                           intent='clarify', status='needs_clarification'), {})
            sources = []
            calls = plan.calls if plan is not None else []
            for _ in calls:
                budget.consume()
            sources.extend(_execute_calls(calls, owner_id))
            if plan is None:
                for tool in tools:
                    budget.consume()
                    sources.append(ai_data_tools.execute(tool, owner_id, query))
            if not sources:
                return finish(ChatResponse(content='请明确要查询档案、报告指标、趋势、药箱还是诊疗记录。',
                                           status='needs_clarification', intent='clarify'), {})
        except PermissionError:
            return finish(ChatResponse(content='所选资料不存在或不属于当前账号，请重新选择。', status='unavailable', intent='personal_query'), {})
        except ValueError as exc:
            logger.info('AI plan or query rejected (%s)', type(exc).__name__)
            return finish(ChatResponse(content=f'请补充查询条件：{exc}', status='needs_clarification', intent='clarify'), {})
        except (SQLAlchemyError, OSError, URLError, TimeoutError) as exc:
            logger.warning('AI personal tool unavailable (%s)', type(exc).__name__)
            return finish(ChatResponse(content='查询或解析服务暂不可用，未使用旧向量或猜测替代个人资料。请稍后重试。',
                                       status='unavailable', intent='personal_query'), {})
        exact = ai_facts.render(sources)
        if budget.deadline <= ai_planner.time.monotonic():
            exact.status = 'limited'
            exact.cards.append(AnswerCard(kind='status', title='查询预算已用尽', text='原始数据库结果已保留，本轮未继续生成解释。'))
            return finish(exact, {})
        if any(word in query for word in ('解释', '为什么', '什么意思')):
            evidence = rag_service._prepare_evidence([], {}, sources)
            profile = rag_service.RagChunk('query-context', '本轮数据库事实', 'context', '只解释证据，不补充个人事实或自行计算。', {})
            try:
                budget.remaining()
                explanation = rag_service._call_local_chat(message, profile, evidence, [], context={})
                if rag_service._bind_cited_sources(explanation, evidence) is None:
                    raise rag_service.CitationValidationError('Generated explanation contains invalid citations')
                if not ai_facts.numeric_claims_supported(explanation, evidence):
                    raise rag_service.CitationValidationError('Generated numeric facts do not match evidence')
                exact.cards.append(AnswerCard(kind='fact', title='解释（以原始数据为准）', text=explanation))
                exact.content += '\n\n' + explanation
            except (OSError, ValueError, RuntimeError, TimeoutError, rag_service.CitationValidationError) as exc:
                logger.warning('AI explanation rejected or unavailable (%s)', type(exc).__name__)
                exact.status = 'limited'
                exact.cards.append(AnswerCard(kind='status', title='仅展示已核对数据', text='解释服务不可用或未通过数值校验，未替换原始结果。'))
        if any(word in query for word in ('说明书', '禁忌', '副作用', '用法用量')):
            calls = ['search_medicine_leaflet_sources']
            try:
                corpus = rag_service.build_corpus()
                chunks, extra = rag_service._run_read_only_tools(calls, query, corpus, [], sources)
                for chunk in chunks:
                    extra.append(rag_service._format_sources([chunk], {chunk.id: 1})[0])
                for source in extra:
                    if source.id not in {item.id for item in sources}:
                        citation = f'E{len(exact.sources) + 1}'
                        exact.sources.append(source.model_copy(update={'metadata': {**source.metadata, 'citation_id': citation}}))
                        exact.cards.append(AnswerCard(kind='status', title=source.title, text=source.excerpt, source_ids=[citation]))
                        exact.content += '\n\n' + source.excerpt + f' [{citation}]'
            except (SQLAlchemyError, OSError, ValueError, TimeoutError) as exc:
                logger.warning('AI leaflet lookup unavailable (%s)', type(exc).__name__)
                exact.cards.append(AnswerCard(kind='status', title='说明书查询暂不可用', text='个人数据库结果已显示；未取得可核对的说明书内容。'))
                exact.status = 'limited'
            if any(source.id in ('leaflet_identity_ambiguous', 'leaflet_cabinet_selection', 'leaflet_identity_missing') for source in exact.sources):
                choices = []
                for source in sources:
                    if source.source_type == 'medicine':
                        for row in json.loads(source.excerpt).get('results', [])[:5]:
                            if row.get('medicine_id'):
                                choices.append(f"我的药品说明书；批次ID：{row['medicine_id']}")
                exact.questions = [FollowUpQuestion(id='medicine_selection', text='请选择一个药品批次，或补充药名、规格和厂家。', choices=choices)]
                exact.status = 'needs_clarification'
        # Exact answers remain useful even if the language model is unavailable.
        return finish(exact, {'intent': 'personal_query', 'calls': [call.model_dump(mode='json') for call in plan.calls] if plan else []})
    medicine_topic = any(word in message.casefold() for word in ('药', '藥', '片', '胶囊', '阿司匹林', '布洛芬', '对乙酰氨基酚', 'panadol', 'jardiance'))
    if medicine_topic and any(word in message for word in ('作用', '原理', '用途', '是什么', '禁忌')) and not any(
        word in message for word in ('规格', '厂家', '怎么吃', '用法用量')
    ):
        context = {**context, '_general_medicine_knowledge': True}
    callback = document_reply or rag_service.generate_health_reply
    answer = callback(message, context=context, owner_id=owner_id, history=history)
    product = any(word in message for word in ('说明书', '怎么吃', '用法用量', '规格', '厂家'))
    return finish(answer.model_copy(update={'intent': 'conversation' if rag_service._is_social_message(message) else 'medicine_knowledge' if context.get('_general_medicine_knowledge') else 'product_leaflet' if product else 'public_knowledge'}), {})
