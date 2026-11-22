"""Conservative typed projections; source strings remain authoritative."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re
import unicodedata


def date_projection(raw):
    value = str(raw or '').strip()
    if not value:
        return None, 'unknown'
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:[ T].+)?', value):
        return None, 'invalid'
    try:
        parsed = datetime.fromisoformat(value).date() if len(value) > 10 else date.fromisoformat(value)
    except ValueError:
        return None, 'invalid'
    return parsed, 'valid'


def metric_projection(raw):
    value = unicodedata.normalize('NFKC', str(raw or '')).strip()
    if not value:
        return None, '', 'unknown'
    match = re.fullmatch(r'(<=|>=|<|>|=|≤|≥)?\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?)', value)
    if not match:
        return None, '', 'text'
    try:
        number = Decimal(match.group(2))
    except InvalidOperation:
        return None, '', 'invalid'
    if not number.is_finite() or number.adjusted() >= 20 or number.as_tuple().exponent < -10:
        return None, '', 'precision_exceeded'
    comparator = {'≤': '<=', '≥': '>='}.get(match.group(1), match.group(1)) or '='
    return number, comparator, 'exact' if comparator == '=' else 'qualified'


def history_status(text):
    value = str(text or '').strip()
    if value in ('', '未知', '不详', '未填写', '未确认'):
        return 'unknown'
    return 'none' if value in ('无', '没有', '否认') else 'known'
