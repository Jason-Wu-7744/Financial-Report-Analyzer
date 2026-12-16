"""DeepSeek's in-chat search. No standalone search requests or client-side fetches."""
from __future__ import annotations

from urllib.parse import urlsplit

SEARCH_MODEL = "deepseek-flash"


def available(base_url: str) -> bool:
    return base_url.rstrip("/") in {"https://api.deepseek.com", "https://api.deepseek.com/v1"}


def search_options(base_url: str) -> dict:
    if not available(base_url):
        raise ValueError("Web search requires the official DeepSeek endpoint")
    return {"model": SEARCH_MODEL, "tools": [{"type": "deepseek_web_search"}]}


def search_result(delta) -> dict:
    """Keep signed tool history in the session. Display only confirmed URL citations."""
    steps = getattr(delta, "server_tool_calls", None) or []
    calls = [call for step in steps for call in step.get("calls", [])
             if call.get("type") == "deepseek_web_search"]
    searched = any(call.get("status") == "completed" for call in calls)
    links = {}
    for annotation in getattr(delta, "annotations", None) or []:
        raw = annotation if isinstance(annotation, dict) else annotation.model_dump()
        citation = raw.get("url_citation") or {}
        url = str(citation.get("url") or "").strip()
        try:
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
                continue
        except ValueError:
            continue
        if any(char.isspace() or char in '<>\\' for char in url):
            continue
        links[url] = parsed.hostname
    return {"searched": searched, "failed": bool(calls and not searched),
            "citations": list(links.items()), "server_tool_calls": steps}


def search_caption(result: dict, is_english: bool) -> str:
    if result.get("failed"):
        return "Search failed. No web evidence." if is_english else "搜索失败，本轮没有联网证据。"
    if not result.get("searched"):
        return "No search used this turn" if is_english else "本轮未使用联网搜索"
    if not result.get("citations"):
        return "Searched the web. No citations returned." if is_english else "本轮已联网，未返回引用链接。"
    label = "Web sources" if is_english else "联网来源"
    return label + " · " + " · ".join(
        f"[{i}. {host}](<{url}>)" for i, (url, host) in enumerate(result["citations"], 1))
