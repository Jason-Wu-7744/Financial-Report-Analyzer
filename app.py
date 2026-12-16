"""Streamlit entry point for the bilingual research workbench."""
from __future__ import annotations

from contextlib import nullcontext
from html import escape

import research_store
from ui_session import ROOT, STRETCH, current_account, initialize_session, persist_screen
from ui_cards import render_quick_panel
from ui_chat import render_llm_panel, render_llm_toggle
from ui_i18n import st
from ui_market import render_screen_panel
from ui_navigation import render_history, render_login, render_topbar
from ui_quick import run_quick_pass
from ui_reports import render_report_workspace, start_deep_background


def render_stage_header(current: str) -> None:
    states = {
        "screen": ("current", "future", "future"),
        "quick": ("done", "current", "future"),
        "deep": ("done", "done", "current"),
    }
    a, b, c = states.get(current, ("current", "future", "future"))
    st.markdown(
        f"""
        <div class="top-stagebar" aria-label="研究进度">
          <div class="top-stage {a}"><span class="top-stage-num">1</span><span class="top-stage-label">全市场筛选</span></div>
          <span class="top-stage-connector {a}"></span>
          <div class="top-stage {b}"><span class="top-stage-num">2</span><span class="top-stage-label">快速提炼</span></div>
          <span class="top-stage-connector {b}"></span>
          <div class="top-stage {c}"><span class="top-stage-num">3</span><span class="top-stage-label">深度点评</span></div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_research_body(meta: dict, stage: str) -> None:
    st.markdown(
        f"<div class='page-kicker'>ACTIVE RESEARCH</div><div class='page-title' style='font-size:24px;margin-top:4px;'>"
        f"{escape(str(meta.get('title') or '未命名研究'))}</div>"
        f"<div class='page-subtitle'>{escape(str(meta.get('updated_at') or ''))}</div>",
        unsafe_allow_html=True,
    )
    with nullcontext() if stage == "screen" else st.expander("调整筛选名单", expanded=False):
        render_screen_panel()
        if st.button("开始快速提炼", type="primary", **STRETCH):
            persist_screen()
            st.session_state.pending_quick = True
            st.rerun()
    if st.session_state.pending_quick:
        st.session_state.pending_quick = False
        if run_quick_pass():
            st.rerun()
    if stage in {"quick", "deep"} and st.session_state.get("summaries"):
        if st.session_state.get("pending_deep"):
            st.session_state.pending_deep = False
            start_deep_background()
        left, right = st.columns([1, 1.45], gap="large")
        with left:
            st.markdown('<div class="research-cards-anchor"></div>', unsafe_allow_html=True)
            with st.container(height=760, border=False, key="research_cards_scroll"):
                render_quick_panel()
        with right:
            st.markdown('<div class="research-reports-anchor"></div>', unsafe_allow_html=True)
            render_report_workspace()
    st.caption("研究结论附证据与研究边界；缺失材料会明确标注。输出仅供研究辅助。")


def render_research() -> None:
    research_id = st.session_state.research_id
    meta = research_store.load_meta(ROOT, current_account(), research_id) if research_id else {}
    st.markdown('<div class="page-mode-research"></div>', unsafe_allow_html=True)
    stage = "screen"
    if st.session_state.get("pending_quick"):
        stage = "quick"
    elif st.session_state.get("pending_deep") or st.session_state.get("comments") or st.session_state.get("screenings"):
        stage = "deep"
    elif st.session_state.get("summaries"):
        stage = "quick"
    render_stage_header(stage)
    render_research_body(meta, stage)
    render_llm_toggle()
    if st.session_state.get("llm_drawer_open"):
        render_llm_panel()


def main() -> None:
    initialize_session()
    st.set_page_config(
        page_title="财报经营分析助手 · V8.1",
        page_icon="研",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    if not st.session_state.user_name:
        render_login()
        return
    in_research = st.session_state.view == "research" and bool(st.session_state.research_id)
    render_topbar(in_research)
    if in_research:
        render_research()
    else:
        render_history()


if __name__ == "__main__":
    main()
