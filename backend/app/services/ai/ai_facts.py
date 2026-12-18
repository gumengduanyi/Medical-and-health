"""Render exact database facts without asking a language model to reproduce numbers."""
import json
import re
from app.schemas.ai import AnswerCard
from app.schemas.models import ChatResponse
from app.services.ai.ai_citations import citation_statements


def render(sources, intent='personal_query'):
    cards = []
    citations = []
    statuses = []
    for index, source in enumerate(sources, 1):
        citation = f'E{index}'
        data = json.loads(source.excerpt)
        statuses.append(data.get('status', 'ready'))
        lines = []
        if 'fields' in data:
            names = {'name': '姓名', 'sex': '性别', 'age': '年龄', 'height': '身高', 'weight': '体重',
                     'allergy': '过敏史', 'disease': '既往病史', 'family_history': '家族史'}
            lines = [f"{names.get(key, key)}：{value if value not in ('', None) else '未填写'}" for key, value in data['fields'].items()]
        for row in data.get('results', []):
            if row.get('label'):
                lines.append(f"{row['date']} · {row['label']}：{row['value']} {row['unit']}；原报告参考范围：{row['reference'] or '未记录'}")
            elif row.get('medicine_id'):
                stock = '待核实' if row['stock'] is None else f"{row['stock']} {row['stock_unit']}"
                lines.append(f"{row['name']} · {row['specification']} · {row['manufacturer']}；库存：{stock}；有效期：{row['expire'] or '未记录'}")
                if 'personal_dose' in row:
                    lines.append('用户记录的个人用法（非 AI 新处方）：' + (row['personal_dose'] or '未填写'))
            elif row.get('visit_id'):
                lines.append(f"{row['date']} · {row['hospital']} · 记录的诊断：{row['diagnosis_recorded']}；记录的医嘱：{row['advice_recorded']}")
            else:
                lines.append(f"{row.get('date', '')} · {row.get('report_name', '')}：{row.get('content', '')}")
        for group in data.get('trends', []):
            points = '；'.join(f"{point['date']}：{point['value']}" for point in group['points'])
            delta = '未计算（样本不足或同日重复）' if group['delta'] is None else group['delta']
            lines.append(f"{group['label']}（{group['unit']}）：{points}；变化：{delta}")
        lines.extend(f"{finding['name']}：{finding['message']}" for finding in data.get('findings', []))
        if data.get('truncated') or data.get('text_truncated'):
            lines.append('以上仅为部分结果或正文节选，请缩小范围或打开原记录核对。')
        lines.append(data.get('notice', ''))
        text = '\n'.join(line for line in lines if line) or '没有匹配的已确认资料。'
        cards.append(AnswerCard(kind='trend' if 'trends' in data else 'fact', title=source.title, text=text, source_ids=[citation]))
        citations.append(source.model_copy(update={'metadata': {**source.metadata, 'citation_id': citation}}))
    status = 'needs_clarification' if 'needs_selection' in statuses else 'empty' if statuses and all(s == 'empty' for s in statuses) else 'ready'
    return ChatResponse(content='\n\n'.join(card.text + f" [{card.source_ids[0]}]" for card in cards),
                        status=status, intent=intent, cards=cards, sources=citations)


def numeric_claims_supported(answer: str, evidence: list[dict]) -> bool:
    by_id = {packet['citation_id']: packet['content'] for packet in evidence}
    def numeric_tokens(text):
        # Hyphens inside ISO dates and numeric intervals are separators, not minus signs.
        text = re.sub(r'(?<=\d)-(?=\d)', ' ', text)
        return re.findall(r'(?<![A-Za-z\d.])[-+]?\d+(?:\.\d+)?', text)
    for claim in citation_statements(answer):
        cited = re.findall(r'\[(E\d+)\]', claim)
        if any(key not in by_id for key in cited):
            return False
        numbers = numeric_tokens(re.sub(r'\[E\d+\]', '', claim))
        if not numbers:
            continue
        if not cited:
            return False
        text = ' '.join(by_id.get(key, '') for key in cited)
        for when in re.findall(r'\d{4}-\d{2}-\d{2}', claim):
            if when not in text:
                return False
        for number in numbers:
            if number not in numeric_tokens(text):
                return False
        for unit in re.findall(r'(?i)(?:mmol/L|mg/dL|μmol/L|umol/L|mg|ml|kg|cm|%)', claim):
            if unit.casefold() not in text.casefold():
                return False
        pairs = re.findall(r'([-+]?\d+(?:\.\d+)?)\s*(mmol/L|mg/dL|μmol/L|umol/L|mg|ml|kg|cm|%)', claim, re.I)
        allowed_pairs = []
        structured_rows = []
        for key in cited:
            packet = by_id.get(key, '')
            try:
                structured = json.loads(packet)
            except (ValueError, TypeError):
                structured = {}
            for row in structured.get('results', []) if isinstance(structured, dict) else []:
                if row.get('value') is not None and row.get('unit'):
                    allowed_pairs.append((str(row['value']), str(row['unit']).casefold()))
                    structured_rows.append(row)
            for group in structured.get('trends', []) if isinstance(structured, dict) else []:
                allowed_pairs.extend((str(point['value']), str(group['unit']).casefold()) for point in group.get('points', []))
                if group.get('delta') is not None:
                    allowed_pairs.append((str(group['delta']), str(group['unit']).casefold()))
        for value, unit in pairs:
            literal = re.search(rf'(?<![\d.]){re.escape(value)}\s*{re.escape(unit)}(?![A-Za-z])', text, re.I)
            if (value, unit.casefold()) not in allowed_pairs and not literal:
                return False
            named_rows = [row for row in structured_rows if row.get('label') and row['label'].casefold() in claim.casefold()]
            if named_rows and not any(str(row['value']) == value and str(row['unit']).casefold() == unit.casefold() for row in named_rows):
                return False
            claimed_dates = re.findall(r'\d{4}-\d{2}-\d{2}', claim)
            if named_rows and claimed_dates and not any(
                str(row['value']) == value and row.get('date') in claimed_dates for row in named_rows
            ):
                return False
    return True
