"""Collect filing PDFs and generate selected quick-analysis cards."""
from __future__ import annotations

import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

import pandas as pd

import cninfo
import engine
import research_store
from i18n import english, localized_generation
from source_status import download_failure_for, summary_eligible
from ui_i18n import company_display_label, company_display_name, st
from ui_market import CNINFO_CACHE, announcement_for_row, selected_worklist_rows
from ui_session import (
    A_AUTO_SOURCE, AUTO_SOURCES, HK_AUTO_SOURCE, ROOT, current_account, model_settings,
    persist_summaries, reset_selection,
)


def _collect_pdfs(rows, companies, year, rtype, job_dir, bar, box, label):
    source_mode = st.session_state.get("source_mode") or A_AUTO_SOURCE
    if source_mode == "ZIP 压缩包":
        upload = st.session_state.get("_zip_upload")
        if not upload:
            raise ValueError("请上传包含 PDF 的 ZIP。")
        return engine.safely_extract_zip(upload.getvalue(), job_dir / "pdfs"), []
    if source_mode not in AUTO_SOURCES:
        value = st.session_state.get("_folder_value")
        if not value or not Path(value).expanduser().is_dir():
            raise ValueError("PDF 文件夹不存在。")
        return engine.collect_pdfs(Path(value).expanduser()), []
    download_records = []

    def update_download(current, total, record):
        download_records.append(record)
        if english():
            bar.progress(current / max(total, 1), text=f"Downloading reports {current}/{total} · {company_display_label(record.company_name, record.stock_code)}")
            statuses = {"已缓存": "Cached", "已下载": "Downloaded", "未找到/下载失败": "Download failed"}
            box.dataframe(pd.DataFrame([
                {"Ticker": item.stock_code, "Company": company_display_name(item.company_name, item.stock_code),
                 "Status": statuses.get(item.status, "Download failed"),
                 "Disclosure date": item.announcement_date, "Source": item.source_url}
                for item in download_records[-12:]
            ]), hide_index=True)
        else:
            bar.progress(current / max(total, 1), text=f"下载 {label}　{current}/{total}　{record.stock_code} {record.company_name}")
            box.dataframe(pd.DataFrame([item.__dict__ for item in download_records[-12:]]), hide_index=True)

    announcements = [ann for row in rows if (ann := announcement_for_row(row)) is not None]
    if source_mode == HK_AUTO_SOURCE and len(announcements) != len(companies):
        raise ValueError("港股名单缺少正式报告预检记录，请返回筛选页重新识别公司。")
    if announcements:
        pdfs, records = cninfo.download_announcements(announcements, CNINFO_CACHE, progress=update_download)
    else:
        pdfs, records = cninfo.download_reports_for_rows(companies, year, rtype, CNINFO_CACHE, progress=update_download)
    if source_mode == HK_AUTO_SOURCE and len(pdfs) != len(companies):
        failed = len(companies) - len(pdfs)
        raise ValueError(f"有 {failed} 家港股正式报告下载或校验失败，已停止提炼，避免分析错误文件。")
    bar.progress(1.0, text=f"{label} 下载完成：{len(pdfs)}/{len(companies)} 份")
    return pdfs, records


def save_uploaded_pdf(pdf: Path) -> Path:
    """Keep only matched PDFs for this study after the temporary ZIP is removed."""
    study = research_store.research_dir(ROOT, current_account(), st.session_state.research_id)
    target = study / "uploads" / engine.file_sha256(pdf) / pdf.name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.is_file():
        # Publish only complete copies, even if a second browser tab is active.
        with tempfile.TemporaryDirectory(dir=target.parent) as staging:
            temp = Path(staging) / "upload.pdf"
            shutil.copyfile(pdf, temp)
            temp.replace(target)
    return target


def _prepare_filings(selected: pd.DataFrame, job_dir: Path) -> list:
    grouped = defaultdict(list)
    for record in selected.to_dict("records"):
        grouped[(int(record["报告期年份"]), str(record["报告类型"]))].append(record)
    st.subheader("快速提炼进行中")
    st.caption("先下载报告全文，下载完成后再逐家提炼。")
    bar = st.progress(0.0, text="正在下载报告全文……")
    box = st.empty()
    prepared = []
    for index, ((year, rtype), rows) in enumerate(grouped.items(), start=1):
        companies = [engine.CompanyRow(i, str(row["证券代码"]), str(row["证券名称"]), {})
                     for i, row in enumerate(rows, start=2)]
        try:
            pdfs, records = _collect_pdfs(rows, companies, year, rtype, job_dir, bar, box,
                                          f"{index}/{len(grouped)}　{year}年{rtype}")
        except Exception as error:
            st.error(str(error))
            continue
        for company, record in zip(companies, rows):
            pdf, reason = engine.match_pdf(company, pdfs)
            if not pdf:
                reason = download_failure_for(records, company.stock_code) or reason
            elif pdf.is_relative_to(job_dir):
                pdf = save_uploaded_pdf(pdf)
            prepared.append((company, record, pdf, reason))
    if prepared:
        bar.progress(1.0, text="报告下载完成，开始提炼。")
    return prepared


def run_quick_pass() -> bool:
    selected = selected_worklist_rows()
    if selected.empty:
        st.error("请先在研究名单中勾选至少一家公司。")
        return False
    api_key, model, base_url = model_settings()
    test_mode = bool(st.session_state.ds_test_mode)
    if not test_mode and not api_key.strip():
        st.error("请填写 DeepSeek API Key，或先启用测试模式。")
        return False
    if limit := int(st.session_state.ds_test_limit):
        selected = selected.head(limit)
    with tempfile.TemporaryDirectory(prefix="filing_quick_") as job_dir:
        prepared = _prepare_filings(selected, Path(job_dir))
    if not prepared:
        st.error("没有形成任何快筛结果。")
        return False
    extract_bar = st.progress(0.0, text="正在快速提炼……")
    status_box = st.empty()
    summaries = []
    summarize = localized_generation(engine.summarize_one_fast)
    total = len(prepared)
    for done, (company, row, pdf, reason) in enumerate(prepared, start=1):
        item = summarize(
            company, pdf, report_type=row["报告类型"], report_year=int(row["报告期年份"]),
            cache_dir=ROOT / ".cache", api_key=api_key, model=model, base_url=base_url,
            test_mode=test_mode, disclosure_date=str(row.get("披露日期") or ""), match_message=reason,
        )
        item["test_mode"] = test_mode
        if not summary_eligible(item):
            item["selected"] = False
        summaries.append(item)
        label = f"Analyzing {done}/{total} · {company.stock_code}" if english() else (
            f"提炼 {done}/{total}　{company.stock_code} {company.company_name}")
        extract_bar.progress(done / total, text=label)
        status_box.info(item.get("headline") or item.get("message") or "完成")
    reset_selection()
    st.session_state.summaries = summaries
    persist_summaries()
    return True
