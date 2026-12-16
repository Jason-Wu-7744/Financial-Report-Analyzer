"""Launch, monitor and resume report jobs, then preview the selected filing."""
from __future__ import annotations

import time
from pathlib import Path

import pandas as pd
import streamlit as native_st

import background_jobs
import job_worker
import research_store
from background_jobs import active_job, job_path, read_job
from chat_context import report_chat_key
from i18n import TranslationError, english, localize_artifact, static_text, translate
from simplified_chinese import simplify_text
from source_status import summary_eligible
from ui_i18n import company_display_label, st
from ui_session import ROOT, STRETCH, configure_translation, current_account, model_settings, reload_reports


def _selected_summaries() -> list[dict]:
    return [item for item in st.session_state.summaries if item.get("selected") and summary_eligible(item)]


def _deep_pending_items(comments, screenings) -> list[dict]:
    complete = {report_chat_key(item) for item in comments if job_worker.report_valid(item, "deep")}
    checked = {report_chat_key(item) for item in screenings if job_worker.report_valid(item, "risk")}
    ready = complete & checked
    return [item for item in _selected_summaries() if report_chat_key(item) not in ready]


def current_job() -> dict:
    if not st.session_state.get("research_id"):
        return {}
    folder = research_store.research_dir(ROOT, current_account(), st.session_state.research_id)
    return read_job(job_path(folder, "en" if english() else "zh"))


def start_deep_background() -> None:
    chosen = _selected_summaries()
    api_key, model, base_url = model_settings()
    test_mode = bool(st.session_state.ds_test_mode)
    if not chosen:
        st.error("请先勾选至少一家有意思的公司。")
        return
    if not test_mode and not api_key.strip():
        st.error("请填写 DeepSeek API Key，或先启用测试模式。")
        return
    account, research_id = current_account(), st.session_state.research_id
    folder = research_store.research_dir(ROOT, account, research_id)
    background_jobs.launch_job(ROOT, folder, "en" if english() else "zh", {
        "account": account, "research_id": research_id, "chosen": chosen,
        "announcements": st.session_state.worklist_announcements,
        "model": model, "base_url": base_url, "test_mode": test_mode,
        "max_pages": st.session_state.ds_max_pages, "max_chars": st.session_state.ds_max_chars,
    }, api_key)


def preview_markdown(path: Path, label: str, key: str) -> None:
    if not path.is_file():
        return
    with st.expander(label, expanded=True, key=key):
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as error:
            st.error(f"无法读取预览：{error}")
            return
        if not text.strip():
            st.caption("文件为空。")
            return
        st.markdown(text)


def _period_label(year, kind) -> str:
    if english():
        return f"{year} {static_text(kind)}".strip()
    return f"{year}年{kind}" if year else kind


def render_completed_outputs(comments: list[dict], screenings: list[dict]) -> None:
    bundles = {}
    for kind, items in (("comment", comments), ("screening", screenings)):
        for item in items:
            bundles.setdefault(report_chat_key(item), {})[kind] = item
    if not bundles:
        return

    def company_label(key):
        entry = bundles[key].get("comment") or bundles[key]["screening"]
        company = company_display_label(entry.get("company_name"), entry.get("stock_code"))
        period = _period_label(entry.get("report_year") or "", entry.get("report_type") or "")
        return f"{company} · {period}" if period else company

    # A language change can rerun the selector's formatter on a new thread.
    # Resolve labels once using the language of the visible options.
    labels = {key: company_label(key) for key in bundles}
    key = native_st.selectbox("Company" if english() else "公司", list(bundles),
                              format_func=labels.__getitem__, key="final_report_company")
    bundle = bundles[key]
    comment = bundle.get("comment") or {}
    screening = bundle.get("screening") or {}
    name = comment.get("company_name") or screening.get("company_name") or "未命名公司"
    code = comment.get("stock_code") or screening.get("stock_code") or ""
    year = comment.get("report_year") or screening.get("report_year") or ""
    rtype = comment.get("report_type") or screening.get("report_type") or ""
    conclusion = screening.get("conclusion") or ""
    hits = screening.get("hits") or []
    hit_text = f"　命中 {'、'.join(hits)}" if hits else ""
    title_bits = [f"**{company_display_label(str(name), str(code))}**"]
    if year or rtype:
        title_bits.append(_period_label(year, rtype))
    if conclusion:
        title_bits.append(f"**{translate(str(conclusion), strict=False)}**{translate(hit_text, strict=False)}")
    native_st.markdown("　".join(title_bits))
    note = str(screening.get("note") or comment.get("message") or "")
    if note:
        st.caption(note if english() else simplify_text(note))

    try:
        comment_path = localize_artifact(Path(comment.get("path") or ""))
        md_path = localize_artifact(Path(screening.get("path") or ""))
        docx_path = localize_artifact(Path(screening.get("docx_path") or ""))
    except TranslationError as error:
        st.error(str(error))
        return
    downloads = (
        ("下载点评 MD", comment_path, "text/markdown", "final_c_0"),
        ("下载排雷 MD", md_path, "text/markdown", "final_smd_0"),
        ("下载排雷 Word", docx_path, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "final_sdocx_0"),
    )
    columns = st.columns([1.1, 1.1, 1.1, 1.7])
    for column, (label, path, mime, button_key) in zip(columns, downloads):
        if path.is_file():
            with column:
                st.download_button(label, data=path.read_bytes(), file_name=path.name, mime=mime,
                                   key=button_key, **STRETCH)
    brief_tab, risk_tab = st.tabs(["深度研究", "风险核验"])
    with brief_tab:
        preview_markdown(comment_path, "研究简报", "final_cprev_0")
    with risk_tab:
        preview_markdown(md_path, "风险核验报告", "final_sprev_0")
    if screening.get("docx_error") and not docx_path.is_file():
        st.caption(f"排雷 Word 未生成：{screening.get('docx_error')}")


def render_comments_panel(job: dict) -> None:
    comments = st.session_state.get("comments") or []
    screenings = st.session_state.get("screenings") or []
    pending = _deep_pending_items(comments, screenings)
    if not comments and not screenings and not pending:
        return
    st.subheader("深度点评与排雷报告")
    st.caption("每家公司一份七章研究简报与风险核验报告。证据不足会单独列出，结论可回到原始财报核查。")
    if pending:
        attempted = bool(comments or screenings or job)
        if not active_job(job):
            if attempted:
                st.warning(f"还有 {len(pending)} 家未完成或上次失败，已完成结果不会被覆盖。")
            else:
                st.info((f"{len(pending)} selected company is ready for report generation." if len(pending) == 1
                         else f"{len(pending)} selected companies are ready for report generation.") if english()
                        else f"已选择 {len(pending)} 家公司，可以开始生成报告。")
        action_label = ("继续未完成/失败公司" if attempted else
                        ("Generate selected reports" if english() else "生成所选公司报告"))
        if st.button(action_label, key="resume_deep_pass", disabled=active_job(job), **STRETCH):
            st.session_state.pending_deep = True
            st.rerun()
    render_completed_outputs(comments, screenings)


@native_st.fragment(run_every="3s")
def render_report_workspace() -> None:
    # Only the report pane refreshes; card selection and scroll position persist.
    configure_translation()
    job = current_job()
    if job:
        reload_reports()
    phase_labels = {
        "queued": ("等待开始", "Queued"), "source": ("核验与下载财报", "Verifying and downloading the filing"),
        "evidence": ("准备风险核验证据", "Preparing risk evidence"),
        "deep": ("生成深度研究与语言核验", "Writing and validating the research brief"),
        "risk": ("生成风险核验与语言校验", "Writing and validating the risk review"),
        "done": ("本轮已保存", "Results saved"),
    }
    if job:
        elapsed = max(0, int(float(job.get("finished_at") or time.time()) - float(job.get("started_at") or time.time())))
        label = phase_labels.get(job.get("phase"), ("任务已中断，可继续", "Job interrupted; resume available"))[int(english())]
        suffix = f" · {job.get('ticker', '')} · {elapsed // 60}:{elapsed % 60:02d}"
        if active_job(job):
            st.progress(min(.95, int(job.get("completed") or 0) / max(1, int(job.get("total") or 1))), text=label + suffix)
            st.caption("任务在后台运行，离开后可从研究历史继续查看。")
        elif job.get("status") == "completed":
            st.success(label + suffix)
        else:
            st.warning("本轮进度已保存，可继续未完成的报告。")
        events = job.get("events") or []
        if events:
            rows = [{("Ticker" if english() else "证券代码"): event["ticker"],
                     ("Stage" if english() else "阶段"): phase_labels.get(event["phase"], (event["phase"], event["phase"]))[int(english())],
                     ("Seconds" if english() else "用时（秒）"): event["seconds"]} for event in events]
            with st.expander("生成用时", expanded=False):
                native_st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    if not st.session_state.comments and not st.session_state.screenings:
        st.subheader("研究报告工作区")
        st.info("从左侧勾选公司并生成报告；已完成的点评和排雷报告会显示在这里。")
    render_comments_panel(job)
