import re
import unicodedata

from app.services.leaflets.leaflet_parser import HEADING_END, HEADING_START


def _normalise(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _field_values(text: str, label: str) -> list[str]:
    labels = {
        "通用名": r"通用名称|通用名|药品名称|通用名稱|藥品名稱|generic name|product name|name of (?:the )?medicinal product",
        "厂家": r"生产企业|生产厂家|制造商|委托生产企业|生產企業|生產廠家|製造商|委託生產企業|(?:the )?manufacturers?|manufactured by|marketing authori[sz]ation holder and manufacturers?",
        "规格": r"规格|規格|strength",
        "批准文号": r"批准文号|批准文號",
    }
    pattern = re.compile(
        rf"^[ \t]*(?:【|\[)?(?:{labels[label]})(?:】|\])?[ \t]*"
        r"(?:[:：][ \t]*|[ \t]+is[ \t]*(?:[:：][ \t]*)?|(?<=】)|(?<=\])|(?=\n|$))([^\n]*)$",
        flags=re.IGNORECASE | re.MULTILINE,
    )
    values = []
    for match in pattern.finditer(text):
        value = match.group(1).strip()
        if not value:
            following = text[match.end():].lstrip("\n").splitlines()
            value = following[0].strip() if following else ""
        if value:
            values.append(value)
    return values


def _contains_value(value: str, line: str, strength: bool = False) -> bool:
    boundary = r"[a-z0-9./%μµ]" if strength else r"[a-z0-9]"
    if strength:
        value = re.sub(r"[ \t]+", "", value)
        line = re.sub(r"(?<=\d)[ \t]+(?=[a-zμµ])", "", line)
        line = re.sub(r"[ \t]*([/.%])[ \t]*", r"\1", line)
    else:
        value = re.sub(r"\s+", " ", value)
        line = re.sub(r"\s+", " ", line)
    return bool(re.search(rf"(?<!{boundary}){re.escape(value)}(?!{boundary})", line))


def compare_identity(expected: dict[str, str], text: str, source_title: str = "") -> dict[str, list[str]]:
    result = {"matched": [], "missing": [], "conflicting": []}
    text = _normalise(text.replace(HEADING_START, "").replace(HEADING_END, ""))
    normalize = lambda value: re.sub(r"\s+", "", value).casefold()
    for label, value in expected.items():
        if not value.strip():
            continue
        value = _normalise(value)
        observed = _field_values(text, label)
        if observed:
            state = "matched" if any(normalize(value) == normalize(item) for item in observed) else "conflicting"
        elif label == "厂家":
            state = "missing"
        else:
            state = "matched" if any(_contains_value(value, line, label == "规格") for line in text.splitlines()) else "missing"
            if label == "通用名" and state == "missing":
                title = _normalise(source_title)
                alias = re.search(r"^(.+?)\s*\(previously known as ([^)]+)\)", title)
                if alias and normalize(value) == normalize(alias.group(2)):
                    product_name = re.split(r"\s+\d", alias.group(1), maxsplit=1)[0].strip()
                    if any(_contains_value(product_name, line) for line in text.splitlines()[:12]):
                        state = "matched"
        result[state].append(label)
    return result
