"""Session settings and persistence shared across Streamlit views.

Modules are cached across browser sessions, so resolve account, language and
provider settings from the current session each time they are needed.
"""
from __future__ import annotations

import os
from pathlib import Path

import streamlit as native_st
from dotenv import load_dotenv

import research_store
from chat_state import close_chat
from engine import DEFAULT_BASE_URL, DEFAULT_MODEL
from hkex import is_hk_stock_code
from i18n import EnglishTranslator, configure
from ui_i18n import st

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
A_SHARE = "A股"
HK_SHARE = "港股"
A_AUTO_SOURCE = "巨潮资讯自动下载"
HK_AUTO_SOURCE = "港交所披露易自动下载"
AUTO_SOURCES = {A_AUTO_SOURCE, HK_AUTO_SOURCE}
STRETCH = {"width": "stretch"}


def server_endpoint() -> str:
    return os.getenv("DEEPSEEK_BASE_URL", "").strip() or DEFAULT_BASE_URL


def model_settings() -> tuple[str, str, str]:
    """Use a custom endpoint only with credentials supplied for this session."""
    model = st.session_state.get("ds_model") or DEFAULT_MODEL
    key = (st.session_state.get("api_key_override_input") or "").strip()
    if key:
        endpoint = (st.session_state.get("ds_base_url") or "").strip() or server_endpoint()
        return key, model, endpoint
    key = os.getenv("DEEPSEEK_API_KEY", "").strip() or os.getenv("OPENAI_API_KEY", "").strip()
    return key, model, server_endpoint()


def configure_translation() -> None:
    key, model, endpoint = model_settings()
    identity = ("" if st.session_state.get("ds_test_mode") else key, model, endpoint)
    if st.session_state.get("_translation_identity") != identity or not isinstance(st.session_state.get("_translator"), EnglishTranslator):
        st.session_state._translator = EnglishTranslator(*identity)
        st.session_state._translation_identity = identity
    configure(st.session_state.ui_language, st.session_state.get("_translator"))


def initialize_session() -> None:
    language = st.session_state.get("ui_language") or ("en" if native_st.query_params.get("lang") == "en" else "zh")
    if st.session_state.get("pending_logout"):
        st.session_state.clear()
    defaults = {
        "user_name": None,
        "user_account": None,
        "view": "history",
        "research_id": None,
        "worklist": [],
        "worklist_announcements": {},
        "summaries": [],
        "comments": [],
        "screenings": [],
        "market_mode": A_SHARE,
        "source_mode": A_AUTO_SOURCE,
        "market_messages": [],
        "api_key_override_input": "",
        "ds_model": "deepseek-v4-flash",
        "ds_base_url": server_endpoint(),
        "ds_max_pages": 28,
        "ds_max_chars": 70000,
        "ds_test_mode": False,
        "ds_test_limit": 0,
        "pending_quick": False,
        "pending_deep": False,
        "llm_drawer_open": False,
        "llm_chat_messages": [],
        "llm_active_company_key": "",
        "llm_chat_prefill": "",
        "llm_pending_prompt": "",
        "llm_ignore_prompt_once": "",
        "llm_clear_input": False,
        "ui_theme": "Dark",
        "ui_language": language,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)
    configure_translation()


def current_account() -> str:
    return str(st.session_state.user_account or "")


def reset_selection() -> None:
    for key in list(st.session_state):
        if key in {"worklist_editor", "summary_editor", "company_selection_v81"} or str(key).startswith("pick_"):
            st.session_state.pop(key, None)
    st.session_state.pending_quick = False
    st.session_state.pending_deep = False


def _visible_results(items: list[dict]) -> list[dict]:
    # The two languages keep separate results but share one market selector.
    # Older imports without a saved selection may carry the default A-share flag.
    if not st.session_state.get("_market_confirmed"):
        return items
    hk = st.session_state.market_mode == HK_SHARE
    return [item for item in items if is_hk_stock_code(item.get("stock_code")) == hk]


def reload_reports() -> None:
    args = ROOT, current_account(), st.session_state.research_id
    st.session_state.comments = _visible_results(research_store.load_comments(*args))
    st.session_state.screenings = _visible_results(research_store.load_screenings(*args))


def reload_results() -> None:
    account, research_id = current_account(), st.session_state.get("research_id")
    if account and research_id:
        meta = research_store.load_meta(ROOT, account, research_id)
        st.session_state._market_confirmed = bool(st.session_state.worklist or meta.get("source"))
        st.session_state.summaries = _visible_results(research_store.load_summaries(ROOT, account, research_id))
        reload_reports()
    reset_selection()


def persist_screen(source: str = "", title: str | None = None) -> None:
    research_id = st.session_state.research_id
    if not research_id:
        return
    if source or st.session_state.worklist:
        st.session_state._market_confirmed = True
    research_store.save_screen(
        ROOT,
        current_account(),
        research_id,
        st.session_state.worklist or [],
        st.session_state.worklist_announcements or {},
        st.session_state.get("source_mode") or A_AUTO_SOURCE,
        market_mode=st.session_state.get("market_mode") or A_SHARE,
        source=source,
        title=title,
    )


def persist_summaries() -> None:
    research_id = st.session_state.research_id
    if not research_id:
        return
    research_store.save_summaries(ROOT, current_account(), research_id, st.session_state.summaries or [])


def persist_screenings() -> None:
    research_id = st.session_state.research_id
    if not research_id:
        return
    research_store.save_screenings(ROOT, current_account(), research_id, st.session_state.screenings or [])


def open_research(research_id: str) -> None:
    close_chat(st.session_state)
    screen = research_store.load_screen(ROOT, current_account(), research_id)
    st.session_state.view = "research"
    st.session_state.research_id = research_id
    st.session_state.worklist = screen.get("worklist") or []
    st.session_state.worklist_announcements = screen.get("announcements") or {}
    st.session_state.market_mode = screen.get("market_mode") or A_SHARE
    st.session_state.source_mode = screen.get("source_mode") or (
        A_AUTO_SOURCE if st.session_state.market_mode == A_SHARE else HK_AUTO_SOURCE
    )
    st.session_state.market_messages = []
    st.session_state.pop("disclosure_search_count", None)
    reload_results()
    st.rerun()
