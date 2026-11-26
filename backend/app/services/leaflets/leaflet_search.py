"""Find candidate encyclopedia entries without treating search snippets as medical evidence."""

import json
import re
from urllib import parse, request

from app.core.config import settings

_LOCAL_OPENER = request.build_opener(request.ProxyHandler({}))


def baike_item_url(value: str) -> bool:
    try:
        parsed = parse.urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    return (parsed.scheme == "https" and parsed.hostname == "baike.baidu.com"
            and port is None and parsed.username is None and parsed.password is None
            and parsed.path.startswith("/item/") and bool(parsed.path[6:])
            and not parsed.path.startswith("/item//") and not parsed.query and not parsed.fragment)


def search_baike_items(name: str) -> list[tuple[str, str]]:
    if not settings.web_search_enabled or not name.strip():
        return []
    query = f"site:baike.baidu.com/item {name.strip()[:80]} 药品"
    params = parse.urlencode({"q": query, "format": "json", "language": "zh-CN"})
    base = settings.web_search_url
    url = f"{base}{'&' if '?' in base else '?'}{params}"
    try:
        with _LOCAL_OPENER.open(
            request.Request(url, headers={"Accept": "application/json"}),
            timeout=settings.web_search_timeout_seconds,
        ) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return []
    candidates = []
    seen = set()
    for result in data["results"][:20]:
        if not isinstance(result, dict):
            continue
        link = str(result.get("url", ""))
        title = str(result.get("title", "")).removesuffix("_百度百科").removesuffix(" - 百度百科").strip()
        if baike_item_url(link) and link not in seen and name.casefold() in title.casefold():
            candidates.append((link, title))
            seen.add(link)
    return sorted(candidates, key=lambda item: (item[1].casefold() != name.casefold(), len(item[1])))[:3]

_SOURCE_DOMAINS = ('nmpa.gov.cn', 'medicines.org.uk', 'panadol.com', 'hpra.ie', 'titck.gov.tr')


def is_allowlisted_source_url(url: str) -> bool:
    try:
        parsed = parse.urlsplit(url)
        host = (parsed.hostname or '').lower().rstrip('.')
        return (
            parsed.scheme == 'https'
            and parsed.username is None
            and parsed.password is None
            and parsed.port is None
            and not parsed.fragment
            and any(host == domain or host.endswith('.' + domain) for domain in _SOURCE_DOMAINS)
        )
    except ValueError:
        return False


def search_source_links(name: str, specification: str = '', manufacturer: str = '') -> list[tuple[str, str]]:
    """Return verifiable source links only; never treat snippets as instructions."""
    if not settings.web_search_enabled or not name.strip():
        return []
    query = ' '.join(part for part in (name.strip()[:80], specification.strip()[:40],
                                      manufacturer.strip()[:100], 'patient information leaflet') if part)
    links = []
    seen = set()
    official_site = 'nmpa.gov.cn' if re.search(r'[\u3400-\u9fff]', name) else 'medicines.org.uk'
    targeted = ' '.join(part for part in (name.strip()[:80], specification.strip()[:40],
                                         'patient information leaflet', f'site:{official_site}') if part)
    for search_query in (query, targeted):
        from app.services.ai.ai_planner import check_budget
        timeout = check_budget(timeout=settings.web_search_timeout_seconds)
        params = parse.urlencode({'q': search_query, 'format': 'json', 'language': 'all', 'engines': 'yandex'})
        url = f"{settings.web_search_url}{'&' if '?' in settings.web_search_url else '?'}{params}"
        try:
            with _LOCAL_OPENER.open(request.Request(url, headers={'Accept': 'application/json'}),
                                    timeout=timeout) as response:
                data = json.load(response)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get('results'), list):
            continue
        for item in data['results'][:20]:
            if not isinstance(item, dict):
                continue
            title = str(item.get('title', ''))[:200]
            link = str(item.get('url', ''))
            try:
                parsed = parse.urlsplit(link)
            except ValueError:
                continue
            searchable = f'{title} {parse.unquote(parsed.path)}'.casefold()
            strength = re.sub(r'\s+', '', specification.casefold())
            normalized = re.sub(r'\s+', '', searchable)
            leaflet = bool(re.search(r'patient information|leaflet|\bpil\b|说明书|說明書', searchable))
            relevant = not strength or strength in normalized or leaflet
            if (is_allowlisted_source_url(link) and name.strip().casefold() in searchable
                    and relevant and link not in seen and not re.search(r'/search(?:/|$)', parsed.path, re.I)):
                links.append((link, title))
                seen.add(link)
            if len(links) >= 3:
                return links
        if links:
            break
    return links
