"""Limited respiratory intake, source-traceable care and conservative safety routing."""
import re
from app.schemas.ai import AnswerCard, FollowUpQuestion
from app.schemas.models import ChatResponse, RagSource

RULE_VERSION = 'respiratory-intake-2026-11-13-v1'
RESPIRATORY = ('感冒', '鼻塞', '流鼻涕', '咳嗽', '嗓子', '喉咙', '发烧', '发热', '流感', '新冠', '咽痛')
OTHER_SYMPTOMS = ('肚子痛', '腹痛', '头晕', '皮疹', '腹泻', '呕吐', '头痛', '不舒服', '难受')
RED_FLAGS = ('胸痛', '呼吸困难', '喘不过气', '喘不上气', '意识不清', '意识模糊', '晕厥', '大出血', '呕血', '黑便', '嘴唇发紫')


def safety_states(message: str) -> dict[str, str]:
    states = {}
    for clause in re.split(r'[，。！？；,;!！?？\n]|但是|不过|但', message):
        for term in RED_FLAGS:
            for match in re.finditer(re.escape(term), clause):
                before, after = clause[max(0, match.start() - 16):match.start()], clause[match.end():]
                negation_prefix = before
                for flag in RED_FLAGS:
                    negation_prefix = negation_prefix.replace(flag, '')
                if re.search(r'不是没有|不能排除|不确定|不知道|好像|可能|不清楚', before):
                    state = 'uncertain'
                elif re.search(r'(?:没有|并无|未出现|否认|无)(?:明显|出现|持续)?的?[、和或及\s]*$', negation_prefix) or re.match(r'(?:也)?(?:没有|并无|未出现|不存在)', after):
                    state = 'denied'
                elif re.search(r'消失|已缓解|已经好了|现在好了|不再', after):
                    state = 'resolved'
                elif re.search(r'以前|曾经|既往|去年|上次|昨天', before) and not re.search(r'现在|今天|仍然|又', before):
                    state = 'historical'
                elif re.search(r'什么是|科普|解释|如果|假如', before) or re.search(r'是什么|什么意思|有哪些原因', after) and not re.search(r'我|现在|正在|孩子', before):
                    state = 'hypothetical'
                else:
                    state = 'present'
                previous = states.get(term)
                if previous != 'present' or state == 'present':
                    states[term] = state
    return states


def is_consult(message: str) -> bool:
    if any(word in message for word in ('知识', '科普', '作用', '原理', '禁忌', '副作用')) and not any(
        word in message for word in ('我现在', '我有', '我感冒', '孩子现在', '现在不舒服')):
        return False
    if any(word in message for word in ('报告', '参考范围', '说明书', '病史记录')) and not any(
        word in message for word in ('现在不舒服', '现在感冒', '现在咳嗽', '现在发热')):
        return False
    return any(word in message for word in (*RESPIRATORY, *OTHER_SYMPTOMS)) and (
        any(word in message for word in ('我', '现在', '孩子', '宝宝', '怎么办', '不舒服', '难受'))
        or not any(word in message for word in ('是什么', '知识', '科普', '原理')))


def _sources():
    return [RagSource(id='care-respiratory', title='CDC · Manage Common Cold', source_type='care_guidance',
                     excerpt='休息、适当补水和生理盐水鼻喷等基础照护；持续、加重或高风险情况需联系医务人员。',
                     metadata={'citation_id': 'E1', 'url': 'https://www.cdc.gov/common-cold/treatment/',
                               'source_date': '2026-03-11', 'verified_at': '2026-11-13',
                               'rule_version': RULE_VERSION, 'clinical_review': 'not_independently_reviewed'}),
            RagSource(id='care-safety', title='CDC · About Respiratory Illnesses', source_type='care_guidance',
                     excerpt='呼吸困难、胸痛和意识改变等需及时医疗评估；年龄、孕期和基础疾病会影响风险。',
                     metadata={'citation_id': 'E2', 'url': 'https://www.cdc.gov/respiratory-viruses/about/',
                               'source_date': '2026-09-10', 'verified_at': '2026-11-13',
                               'rule_version': RULE_VERSION, 'clinical_review': 'not_independently_reviewed'})]


def _infant_source():
    return RagSource(id='care-infant-fever', title='NHS · High temperature in children', source_type='care_guidance',
                     excerpt='不足三个月体温达到 38°C，或三至六个月达到 39°C，以及疑似发热，应及时联系医疗服务评估。',
                     metadata={'citation_id': 'E3', 'url': 'https://www.nhs.uk/symptoms/fever-in-children/',
                               'verified_at': '2026-11-13', 'rule_version': RULE_VERSION,
                               'clinical_review': 'not_independently_reviewed'})


def respond(message: str, previous: dict | None = None, *, active: bool = False) -> tuple[ChatResponse | None, dict]:
    facts = dict(previous or {})
    flags = safety_states(message)
    if any(word in message for word in ('换个人', '不是我', '新的症状', '另一个人')):
        facts = {}
        active = False
    if active and facts.get('subject') == 'self' and any(word in message for word in ('孩子', '宝宝', '儿童')):
        facts = {}
        active = False
    elif active and facts.get('subject') == 'child' and any(word in message for word in ('换成我', '我本人', '说我自己')):
        facts = {}
        active = False
    old_flags = dict(facts.get('flags', {}))
    if active and any(term in message for term in ('目前没有这些症状', '现在没有这些症状', '这些症状都没有')):
        old_flags.update({term: 'denied' for term in RED_FLAGS})
    old_flags.update({key: value for key, value in flags.items() if value != 'hypothetical'})
    if active and '有或不确定，请优先联系医务人员' in message:
        old_flags['呼吸困难'] = 'uncertain'
    if any(value == 'present' for value in flags.values()) or active and any(value == 'present' for value in old_flags.values()):
        text = '你提到当前可能存在需要立即处理的危险信号，请立即联系当地急救或前往急诊；在中国可拨打 120。不要等待在线问答，也不要独自驾车。 [E2]'
        return ChatResponse(content=text, intent='symptom_consult', status='limited', requires_clinician=True,
                            cards=[AnswerCard(kind='warning', title='优先寻求紧急帮助', text=text, source_ids=['E2'])],
                            sources=[_sources()[1]]), {'flags': old_flags}
    uncertain = any(value in ('uncertain', 'historical', 'resolved') for value in old_flags.values())
    triggered = is_consult(message)
    if not (triggered or active or uncertain):
        return None, facts
    facts['flags'] = old_flags
    symptoms = set(facts.get('symptoms', []))
    for clause in re.split(r'[，。！？；,;!！?？\n]|但是|不过|但', message):
        for word in RESPIRATORY:
            if word not in clause:
                continue
            before, after = clause.split(word, 1)
            if re.search(r'(?:没有|无|不再|已经不|没)(?:明显)?$', before) or re.match(r'也?没有|已经好了|已消失', after):
                symptoms.discard(word)
            else:
                symptoms.add(word)
    facts['symptoms'] = sorted(symptoms)[:12]
    age = re.search(r'(\d{1,3})岁', message)
    if age and 0 <= int(age.group(1)) <= 130:
        facts['age'] = int(age.group(1))
        facts.pop('age_months', None)
    months = re.search(r'(?<!\d)(\d{1,2})个月(?:大)?', message)
    month_age = bool(months and (months.group(0).endswith('大')
        or re.search(r'(?:年龄|月龄|刚满|满|才|宝宝|孩子|婴儿|儿童)[：:\s]*$', message[:months.start()])
        or active and 'age' not in facts and 'age_months' not in facts
        and re.fullmatch(r'\s*\d{1,2}个月(?:大|了)?[，。]?\s*', message)))
    if month_age:
        facts['age_months'] = int(months.group(1))
        facts.pop('age', None)
    if any(word in message for word in ('孩子', '宝宝', '儿童')) or facts.get('age', 30) < 18 or 'age_months' in facts:
        facts['subject'] = 'child'
    elif facts.get('age', 30) >= 18 and any(word in message for word in ('本人', '我', '成人')):
        facts['subject'] = 'self'
    duration = next((match for match in re.finditer(r'(?<!\d)(\d{1,3})(天|小时|个月)', message)
                     if not (month_age and match.start() == months.start())), None)
    if duration:
        facts['duration'] = duration.group(1) + duration.group(2)
    temperature = re.search(r'(?<!\d)(3[5-9](?:\.\d)?|4[0-2](?:\.\d)?)(?:℃|度|摄氏)', message)
    if temperature:
        facts['temperature'] = temperature.group(1)
    if any(word in message for word in ('未测量', '没测', '尚未测量')):
        facts['temperature'] = '尚未测量'
    if re.search(r'(?:没有|无)(?:发烧|发热)', message):
        facts['temperature'] = '否认发热，未提供测量值'
    measured = str(facts.get('temperature', ''))
    measured = float(measured) if re.fullmatch(r'\d+(?:\.\d+)?', measured) else None
    infant_fever = measured is not None and (facts.get('age_months', 99) < 3 and measured >= 38
        or 3 <= facts.get('age_months', 99) <= 6 and measured >= 39)
    infant_fever = infant_fever or (facts.get('age_months', 99) <= 6 and measured is None
        and any(word in facts.get('symptoms', []) for word in ('发热', '发烧')))
    if infant_fever:
        text = '小月龄婴儿出现发热需要立即医疗评估，请立即联系当地医疗服务或儿科；如伴呼吸困难、意识异常等危险信号请联系急救。不要等待在线问答或自行配药。 [E3]'
        return ChatResponse(content=text, intent='symptom_consult', requires_clinician=True, status='limited',
                            cards=[AnswerCard(kind='warning', title='立即寻求医疗评估', text=text, source_ids=['E3'])],
                            sources=[_infant_source()]), facts
    risk_terms = ('怀孕', '孕期', '哺乳期', '免疫抑制', '肾病', '心脏病', '肺病', '糖尿病')
    risk = any(word in message and not re.search(rf'(?:没有|无|未){re.escape(word)}', message) for word in risk_terms)
    if any(word in message for word in ('刚才说错', '更正', '纠正')) and any(word in message for word in ('没有这些基础病', '没有基础病', '不在孕哺期')):
        facts['special_risk'] = False
    facts['special_risk'] = bool(facts.get('special_risk') or risk)
    risk = facts['special_risk'] or facts.get('age', 30) >= 65 or facts.get('subject') == 'child'
    if not facts.get('symptoms'):
        content = '目前资料不足以判断原因。首版只覆盖常见呼吸道不适，其他不适请说明主要症状、持续时间及严重程度；加重或担心时应寻求专业医疗评估。'
        if uncertain:
            content = '无法确认你提到的危险信号是否仍然存在，请尽快联系医务人员核实；若现在有胸痛、呼吸困难或意识变化，请立即联系急救，不要等待线上答复。 [E2]'
        return ChatResponse(content=content, intent='symptom_consult', status='needs_clarification',
                            requires_clinician=uncertain, sources=[_sources()[1]] if uncertain else [],
                            questions=[FollowUpQuestion(id='main_symptoms', text='主要哪里不舒服，持续多久？')]), facts
    text = '仅凭这些描述不能确定是普通感冒、流感或其他原因。可以先休息、适当补充水分；鼻塞可考虑生理盐水鼻喷。 [E1]'
    if uncertain:
        text += '\n你提到的危险信号时间或当前状态需要再确认；若现在仍有胸痛、呼吸困难或意识变化，请立即就医。 [E2]'
    text += '\n如发热持续超过 4 天、症状超过 10 天仍无改善，或好转后再次加重，应就医；严重或令人担心时不必等到这些天数。 [E1]'
    days = re.fullmatch(r'(\d+)天', facts.get('duration', ''))
    month_duration = re.fullmatch(r'(\d+)个月', facts.get('duration', ''))
    prolonged = bool(days and int(days.group(1)) > 10 or month_duration and int(month_duration.group(1)) > 0)
    prolonged = prolonged or bool(days and int(days.group(1)) > 4 and any(word in facts.get('symptoms', []) for word in ('发热', '发烧')))
    if prolonged:
        text += '\n你提供的持续时间已经达到需要医疗评估的范围，请联系医务人员，不要继续仅靠线上观察。 [E1]'
    if risk:
        text += '\n儿童、孕期、老年或有重要基础疾病时，请尽早联系医务人员评估，不因症状轻就一直观察。 [E1]'
    if any(word in message for word in ('吃什么药', '推荐药', '剂量', '用药', '怎么吃药')):
        text += '\n当前只提供药品知识和具体说明书核对，不自动配药或计算个人剂量。请提供明确产品与已用药信息后咨询医生或药师。'
    questions = []
    if 'age' not in facts and 'age_months' not in facts:
        questions.append(FollowUpQuestion(id='subject_age', text='是本人还是孩子？年龄大约多少？'))
    if 'duration' not in facts or 'temperature' not in facts:
        questions.append(FollowUpQuestion(id='duration_temperature', text='不适持续多久？测量的最高体温多少，还是尚未测量？'))
    if not all(term in old_flags for term in ('胸痛', '呼吸困难')) or uncertain:
        questions.append(FollowUpQuestion(id='red_flags', text='现在是否有胸痛、呼吸困难或意识异常？', choices=['目前没有这些症状', '有或不确定，请优先联系医务人员']))
    elif 'special_risk_confirmed' not in facts:
        questions.append(FollowUpQuestion(id='risk_context', text='是否处于孕哺期，或有心肺肾疾病、糖尿病、免疫功能低下等情况？未填写档案不代表没有。'))
    if any(word in message for word in ('没有这些基础病', '以上基础病均无')) or risk:
        facts['special_risk_confirmed'] = True
    text += '\n资料来自公开来源的有限规则整理，尚未经过独立临床审核，不构成诊断。'
    return ChatResponse(content=text, intent='symptom_consult', status='needs_clarification' if questions else 'limited',
                        requires_clinician=risk or uncertain or prolonged, sources=_sources(),
                        cards=[AnswerCard(kind='care', title='基础照护与复评条件', text=text, source_ids=['E1', 'E2'])],
                        questions=questions[:3]), facts
