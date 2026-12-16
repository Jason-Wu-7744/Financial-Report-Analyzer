"""Company cards, filing-specific chat links, and deep-analysis selection."""
from __future__ import annotations

import re
from html import escape

import streamlit as native_st

from background_jobs import active_job
from card_presentation import preliminary_risk_html, summary_status_badge_html
from chat_context import report_chat_key
from chat_state import select_chat_company
from i18n import english
from simplified_chinese import simplify_summary, simplify_text
from source_status import source_failure_message, source_unavailable, summary_eligible
from ui_i18n import company_display_label, st
from ui_reports import current_job
from ui_session import STRETCH, persist_summaries


def pick_checkbox_key(item: dict, index: int) -> str:
    return f"pick_{item.get('stock_code')}_{item.get('report_type')}_{item.get('report_year')}_{index}"


def apply_pick_selection(selected: bool) -> None:
    for index, item in enumerate(st.session_state.summaries or []):
        item["selected"] = selected and summary_eligible(item)
        st.session_state[pick_checkbox_key(item, index)] = item["selected"]
    persist_summaries()


def render_pick_card(index: int, item: dict) -> bool:
    code = str(item.get("stock_code") or "")
    name = str(item.get("company_name") or "")
    rtype = str(item.get("report_type") or "")
    year = item.get("report_year") or ""
    status = str(item.get("status") or "")
    selected = bool(item.get("selected"))
    metrics = []
    if item.get("revenue_yoy_pct") is not None:
        metrics.append(f"营收同比 {item['revenue_yoy_pct']:+.1f}%")
    if item.get("parent_profit_yoy_pct") is not None:
        label = '普通股股东利润同比' if item.get('parent_profit_basis') == 'ordinary_shareholders' else '归母同比'
        metrics.append(f"{label} {item['parent_profit_yoy_pct']:+.1f}%")
    display = item if english() else simplify_summary(item)
    driver = str(display.get("driver") or display.get("headline") or "—")
    if metrics:
        driver = f"{driver}　{' · '.join(metrics)}"
    business = str(display.get("business") or "").strip() or "候选页未写明主营业务"
    substance = str(display.get("substance") or display.get("summary") or "业绩实质无法判断").strip()
    substance = re.sub(r"\s*\n+\s*", "", substance)
    eligible = summary_eligible(item)
    changed = selected and not eligible
    widget_key = pick_checkbox_key(item, index)
    if not eligible:
        item["selected"] = selected = False
        st.session_state[widget_key] = False
    if widget_key not in st.session_state:
        st.session_state[widget_key] = selected
    with st.container(border=True):
        check_col, title_col, ask_col = st.columns([0.14, 0.68, 0.18], gap="small")
        with check_col:
            checked = st.checkbox(
                "选择",
                key=widget_key,
                disabled=not eligible,
                label_visibility="collapsed",
            )
        with title_col:
            native_st.markdown(
                f"<div class='pick-title'>{escape(company_display_label(name, code))}</div>",
                unsafe_allow_html=True,
            )
        with ask_col:
            help_text = f"Ask the research assistant about {company_display_label(name, code)}" if english() else f"让右侧助手分析 {simplify_text(name)}"
            with native_st.container(key=f"company_chat_entry_{index}"):
                if native_st.button("", icon=":material/arrow_forward:", key=f"llm_pick_{index}_{code}_{name}", help=help_text, disabled=not eligible, **STRETCH):
                    select_chat_company(st.session_state, report_chat_key(item))
                    st.session_state.pop("llm_chat_input", None)
                    st.session_state.llm_chat_prefill = f"@{code or name} "
                    st.rerun()
        if bool(checked) != selected:
            item["selected"] = bool(checked)
            selected = bool(checked)
            changed = True
        if source_unavailable(item):
            native_st.error(source_failure_message(display, is_english=english()))
            native_st.caption('Return to Edit Company List to choose a disclosed period or upload the original filing.' if english()
                              else '返回“编辑公司名单”，选择已披露的报告期，或上传原版财报后重新提炼。')
            return changed
        if not eligible:
            if item.get("test_mode"):
                native_st.info("Demo only. Run quick analysis with demo mode off to generate a report." if english()
                               else "测试结果仅供预览。请关闭测试模式并重新快速提炼后再生成报告。")
            elif item.get("translation_failed"):
                native_st.error("Summary translation failed. Retry quick analysis." if english()
                                else "摘要翻译失败，请重新快速提炼。")
                return changed
            else:
                native_st.error("Summary generation failed. Retry quick analysis." if english()
                                else "摘要生成失败，请重新快速提炼。")
                return changed
        anchor = "pick-card-anchor selected" if selected else "pick-card-anchor"
        st.markdown(f'<div class="{anchor}"></div>', unsafe_allow_html=True)
        st.markdown(
            f"<div class='pick-card{' selected' if selected else ''}'>"
            f"<div class='pick-tags'>"
            f"<span class='pick-tag'>{escape(str(year))}年{escape(rtype)}</span>"
            f"{summary_status_badge_html(status, is_english=english())}"
            f"</div>"
            f"<div class='pick-row'><div class='pick-label'>主要业务</div>"
            f"<div class='pick-body'>{escape(business)}</div></div>"
            f"{preliminary_risk_html(str(item.get('screening_conclusion') or '未完成'), item.get('screening_hits') or [], str(display.get('screening_note') or ''), is_english=english())}"
            f"<div class='pick-row'><div class='pick-label'>业绩要点</div>"
            f"<div class='pick-body'>{escape(driver)}</div></div>"
            f"<div class='pick-row'><div class='pick-label'>业绩实质</div>"
            f"<div class='pick-body substance'>{escape(substance)}</div></div>"
            f"</div>",
            unsafe_allow_html=True,
        )
    return changed


def render_quick_panel() -> None:
    summaries = st.session_state.get("summaries") or []
    if not summaries:
        return
    st.subheader("快速提炼结果")
    ready = sum(summary_eligible(item) for item in summaries)
    if ready < len(summaries):
        native_st.caption(f"Eligible for deep research: {ready}/{len(summaries)}" if english()
                          else f"可生成深度报告的摘要共 {ready}/{len(summaries)} 份。")
    st.caption("勾选值得继续研究的公司，业务实质卡片保留在左侧，右侧查看深度研究与风险核验。")
    action_left, action_right = st.columns(2)
    if action_left.button("全选有意思的", key="sum_all", **STRETCH):
        apply_pick_selection(True)
        st.rerun()
    if action_right.button("清空勾选", key="sum_none", **STRETCH):
        apply_pick_selection(False)
        st.rerun()

    changed = False
    for index, item in enumerate(summaries):
        with st.container():
            if render_pick_card(index, item):
                changed = True
    if changed:
        persist_summaries()
    selected_n = sum(1 for item in summaries if item.get("selected"))
    st.caption(f"已勾选 {selected_n} / {len(summaries)} 家。")
    running = current_job()
    if st.button("生成深度点评", type="primary", disabled=not ready or active_job(running), **STRETCH):
        if selected_n <= 0:
            st.error("请先勾选至少一家有意思的公司。")
        else:
            st.session_state.pending_deep = True
            st.rerun()
