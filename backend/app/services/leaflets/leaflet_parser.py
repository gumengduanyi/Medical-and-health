import html
import re

TARGET_LEAFLET_SECTIONS = ("作用功效", "用法用量", "禁忌")
LEAFLET_SECTION_BOUNDARIES = (
    "possible side effects",
    "side effects",
    "how to store",
    "contents of the pack and other information",
    "manufacturer",
    "marketing authorisation holder",
    "药品名称",
    "indications",
    "therapeutic indications",
    "what this medicine is used for",
    "what it is used for",
    "uses",
    "dosage",
    "dosage and administration",
    "how to take",
    "how to use",
    "directions",
    "contraindications",
    "do not take",
    "do not use",
    "who should not take",
    "when not to use",
    "成份",
    "成分",
    "性状",
    "适应症",
    "功能主治",
    "主要功效",
    "适用病症",
    "规格",
    "用法用量",
    "不良反应",
    "禁忌",
    "药品禁忌",
    "注意事项",
    "孕妇及哺乳期妇女用药",
    "儿童用药",
    "老年用药",
    "药物相互作用",
    "药物过量",
    "药理毒理",
    "药代动力学",
    "贮藏",
    "贮藏方法",
    "包装",
    "有效期",
    "执行标准",
    "批准文号",
    "生产企业",
    "药性分析",
)
HEADING_START = "[[LEAFLET_HEADING]]"
HEADING_END = "[[/LEAFLET_HEADING]]"

SECTION_ALIASES = {
    "indications": "作用功效",
    "therapeutic indications": "作用功效",
    "what this medicine is used for": "作用功效",
    "what it is used for": "作用功效",
    "uses": "作用功效",
    "dosage": "用法用量",
    "dosage and administration": "用法用量",
    "how to take": "用法用量",
    "how to use": "用法用量",
    "directions": "用法用量",
    "contraindications": "禁忌",
    "do not take": "禁忌",
    "do not use": "禁忌",
    "who should not take": "禁忌",
    "when not to use": "禁忌",
    "作用功效": "作用功效",
    "作用与功效": "作用功效",
    "功效": "作用功效",
    "功能主治": "作用功效",
    "主要功效": "作用功效",
    "适用病症": "作用功效",
    "适应症": "作用功效",
    "用法用量": "用法用量",
    "禁忌": "禁忌",
    "药品禁忌": "禁忌",
    "禁忌症": "禁忌",
}

def _normalise_text(text: str) -> str:
    text = html.unescape(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    noise_lines = {"播报", "编辑", "讨论", "收藏", "赞", "上传视频"}
    return re.sub(
        r"\n{3,}",
        "\n\n",
        "\n".join(line for line in lines if line and line not in noise_lines),
    ).strip()


def _split_sections(text: str) -> list[tuple[str, str]]:
    section_names = (*LEAFLET_SECTION_BOUNDARIES, *SECTION_ALIASES.keys())
    pattern = re.compile(
        rf"^\s*(?:[一二三四五六七八九十]+[、.．]\s*)?(?P<section>{'|'.join(map(re.escape, sorted(section_names, key=len, reverse=True)))})\s*(?:[:：]\s*(?P<inline>.*))?$",
        flags=re.IGNORECASE,
    )
    sections: list[tuple[str, str]] = []
    current_name: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        if current_name is None:
            return
        content = _normalise_text("\n".join(current_lines))
        if content:
            sections.append((current_name, content))

    for line in text.splitlines():
        explicit_heading = line.startswith(HEADING_START) and line.endswith(HEADING_END)
        heading_text = line[len(HEADING_START):-len(HEADING_END)].strip() if explicit_heading else line
        numbered_heading = bool(re.match(r"^\s*\d{1,2}[.)]\s+", heading_text))
        match = pattern.match(heading_text)
        section_name = match.group("section") if match else ""
        inline = match.group("inline") if match else None

        if match is None and (explicit_heading or numbered_heading):
            stripped = re.sub(r"^\s*\d{1,2}[.)]\s+", "", heading_text).strip()
            for alias in sorted(section_names, key=len, reverse=True):
                if not re.match(rf"^{re.escape(alias)}(?:\s|[:：]|$)", stripped, flags=re.IGNORECASE):
                    continue
                section_name = alias
                inline = None
                break

        if section_name:
            flush()
            current_name = SECTION_ALIASES.get(section_name.casefold(), SECTION_ALIASES.get(section_name, section_name))
            current_lines = [inline] if inline else []
        elif numbered_heading:
            flush()
            current_name = None
            current_lines = []
        elif current_name is not None:
            current_lines.append(heading_text)

    flush()
    if not sections:
        return [("全文", text)]
    return sections


def _filter_target_sections(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    selected: list[tuple[str, str]] = []
    for section_name, content in sections:
        canonical_name = SECTION_ALIASES.get(section_name.casefold(), SECTION_ALIASES.get(section_name, section_name))
        if canonical_name in TARGET_LEAFLET_SECTIONS:
            selected.append((canonical_name, content))
    return selected
