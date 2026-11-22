from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from io import BytesIO
from urllib import error, parse, request

from app.core.config import settings
from app.services.leaflet_parser import HEADING_END, HEADING_START, _filter_target_sections, _normalise_text, _split_sections
from app.services.leaflet_search import is_allowlisted_source_url


MAX_SOURCE_BYTES = 15 * 1024 * 1024
MAX_SOURCE_TEXT_CHARS = 40_000
MAX_PDF_PAGES = 100
_LOCAL_OPENER = request.build_opener(request.ProxyHandler({}))


class _AllowlistedRedirectHandler(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_allowlisted_source_url(newurl):
            raise error.HTTPError(req.full_url, code, "Redirect target is not allowlisted", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_SAFE_OPENER = request.build_opener(request.ProxyHandler({}), _AllowlistedRedirectHandler())


class _VisibleTextParser(HTMLParser):
    _SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header"}
    _HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    _BLOCK_TAGS = {"br", "p", "div", "section", "article", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0
        self._skip_stack: list[str] = []
        self.title = ""
        self._in_title = False
        self.leaflet_pdfs: list[str] = []

    def handle_starttag(self, tag: str, _attrs) -> None:
        tag = tag.lower()
        attrs = dict(_attrs)
        if (tag == "a" and self._skip_depth == 0
                and attrs.get("data-evt") == "pilDownload"
                and re.fullmatch(r"/emc/files/pil\.\d+\.pdf", attrs.get("href") or "")):
            self.leaflet_pdfs.append(attrs["href"])
        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            self._skip_stack.append(tag)
        elif tag == "title":
            self._in_title = True
        elif self._skip_depth == 0 and tag in self._HEADING_TAGS:
            self.parts.append(f"\n{HEADING_START}")
        elif self._skip_depth == 0 and tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        if self._skip_stack and tag == self._skip_stack[-1]:
            self._skip_stack.pop()
            self._skip_depth = max(0, self._skip_depth - 1)
        elif self._skip_depth == 0 and tag in self._HEADING_TAGS:
            self.parts.append(f"{HEADING_END}\n")
        elif self._skip_depth == 0 and tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data
        if self._skip_depth == 0:
            self.parts.append(data)


def _extract_html(content: bytes, content_type: str) -> tuple[str, str]:
    charset_match = re.search(r"charset=([\w-]+)", content_type, flags=re.I)
    encoding = charset_match.group(1) if charset_match else "utf-8"
    try:
        source = content.decode(encoding, errors="replace")
    except LookupError:
        source = content.decode("utf-8", errors="replace")
    parser = _VisibleTextParser()
    parser.feed(source)
    return _normalise_text("".join(parser.parts)), _normalise_text(parser.title)


def _extract_pdf(content: bytes) -> tuple[str, str]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(content), strict=False)
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise ValueError("PDF 加密，无法安全读取")
        except Exception as exc:
            raise ValueError("PDF 加密，无法安全读取") from exc
    pages = reader.pages[:MAX_PDF_PAGES]
    extracted_pages = []
    for page in pages:
        try:
            extracted_pages.append(page.extract_text(extraction_mode="layout") or "")
        except Exception:
            extracted_pages.append("")
    text = "\n".join(extracted_pages)
    return _normalise_text(text[:MAX_SOURCE_TEXT_CHARS]), "PDF 说明书"


def read_allowlisted_source(url: str, *, _follow_pdf: bool = True) -> dict:
    from app.services.ai_planner import check_budget
    timeout = check_budget(timeout=settings.web_search_timeout_seconds + 8)
    if not is_allowlisted_source_url(url):
        raise ValueError("来源地址不在允许的企业/监管域名范围内")

    req = request.Request(url, headers={
        "Accept": "application/pdf,text/html,application/xhtml+xml",
        "User-Agent": "HealthAssistant/1.0",
    })
    try:
        with _SAFE_OPENER.open(req, timeout=timeout) as response:
            final_url = response.geturl()
            if not is_allowlisted_source_url(final_url):
                raise ValueError("来源重定向到未允许的域名，已停止读取")
            content_type = response.headers.get_content_type().lower()
            declared_size = response.headers.get("Content-Length")
            if declared_size and int(declared_size) > MAX_SOURCE_BYTES:
                raise ValueError("说明书文件超过安全读取大小限制")
            content = response.read(MAX_SOURCE_BYTES + 1)
    except (error.URLError, TimeoutError, OSError, ValueError) as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError("说明书来源暂时无法读取，请直接打开原始链接核对") from exc

    if len(content) > MAX_SOURCE_BYTES:
        raise ValueError("说明书文件超过安全读取大小限制")
    if content_type == "application/pdf" or content.startswith(b"%PDF-"):
        try:
            text, title = _extract_pdf(content)
        except Exception as exc:
            raise ValueError("PDF 说明书无法解析或内容受保护") from exc
        content_type = "application/pdf"
    elif content_type in {"text/html", "application/xhtml+xml"}:
        text, title = _extract_html(content, response.headers.get("Content-Type", "text/html"))
        if (_follow_pdf and not extract_target_sections(text)
                and parse.urlsplit(final_url).hostname == "www.medicines.org.uk"):
            parser = _VisibleTextParser()
            parser.feed(content.decode("utf-8", errors="replace"))
            targets = list(dict.fromkeys(parser.leaflet_pdfs))
            if len(targets) == 1:
                target = parse.urljoin(final_url, targets[0])
                if (is_allowlisted_source_url(target)
                        and parse.urlsplit(target).hostname == parse.urlsplit(final_url).hostname):
                    pdf = read_allowlisted_source(target, _follow_pdf=False)
                    if parse.urlsplit(pdf["url"]).hostname != parse.urlsplit(final_url).hostname:
                        raise ValueError("说明书 PDF 跳转到其他来源，无法关联原产品身份")
                    pdf["identity_title"] = title
                    pdf["title"] = title or pdf["title"]
                    return pdf
    else:
        raise ValueError("当前仅支持读取 HTML 页面或 PDF 说明书")
    if len(text.strip()) < 80:
        raise ValueError("来源页面未提取到足够的可读说明书内容")
    return {
        "url": final_url,
        "content_type": content_type,
        "title": title,
        "text": text[:MAX_SOURCE_TEXT_CHARS],
        "content_hash": __import__("hashlib").sha256(content).hexdigest(),
        "byte_count": len(content),
    }


def extract_target_sections(text: str) -> dict[str, str]:
    return dict(_filter_target_sections(_split_sections(_normalise_text(text))))


def summarize_target_sections(sections: dict[str, str]) -> dict[str, str]:
    if not sections:
        return {}
    section_names = [name for name in ("作用功效", "用法用量", "禁忌") if name in sections]
    source_text = "\n\n".join(f"{name}：{sections[name][:8000]}" for name in section_names)
    output_schema = {
        "type": "object",
        "properties": {
            "sections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "section_name": {"type": "string", "enum": section_names},
                        "summary": {"type": "string"},
                    },
                    "required": ["section_name", "summary"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["sections"],
        "additionalProperties": False,
    }
    payload = {
        "model": settings.local_llm_model,
        "stream": False,
        "format": output_schema,
        "options": {"temperature": 0.0, "top_p": 0.4},
        "messages": [
            {"role": "system", "content": (
                "你是药品资料摘要器。只根据输入的说明书章节，生成简短中文转述摘要，不得逐句复制原文，"
                "不得补充原文没有的医学事实或剂量。每个章节不超过 120 个汉字；不确定或未能解析的内容不输出。"
            )},
            {"role": "user", "content": f"只摘要以下明确章节，不要输出其他内容：\n{source_text}"},
        ],
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(
        f"{settings.local_llm_base_url.rstrip('/')}/api/chat",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    from app.services.ai_planner import check_budget
    timeout = check_budget(timeout=90)
    try:
        with _LOCAL_OPENER.open(req, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
        parsed = json.loads(result.get("message", {}).get("content", "{}"))
        summaries = {}
        for item in parsed.get("sections", []):
            name = item.get("section_name")
            summary = re.sub(r"\s+", " ", str(item.get("summary", ""))).strip()
            if name in sections and name in section_names and summary and len(summary) <= 360:
                summaries[name] = summary
        return summaries
    except (error.URLError, TimeoutError, OSError, ValueError, TypeError, KeyError):
        return {}
