"""Market selection, filing discovery and the editable company list."""
from __future__ import annotations

import os
import tempfile
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

import cninfo
import research_store
from company_list_ui import render_company_list
from engine import read_company_rows
from i18n import english
from simplified_chinese import simplify_text
from source_status import source_failure_message
from ui_i18n import st
from ui_session import (
    A_AUTO_SOURCE, A_SHARE, AUTO_SOURCES, HK_AUTO_SOURCE, HK_SHARE, ROOT, STRETCH,
    current_account, persist_screen, persist_screenings, persist_summaries, reset_selection,
)

REPORT_TYPES = ["一季度报告", "半年度报告", "三季度报告", "年度报告"]
WORKLIST_COLUMNS = ["研究", "证券代码", "证券名称", "报告类型", "报告期年份", "披露日期"]
CNINFO_CACHE = ROOT / ".cache" / "cninfo"


def default_report_year(report_type: str) -> int:
    now = datetime.now()
    if report_type == "年度报告":
        return now.year - 1
    if report_type == "半年度报告":
        return now.year - 1 if now.month < 9 else now.year
    if report_type == "一季度报告":
        return now.year - 1 if now.month < 5 else now.year
    return now.year - 1 if now.month < 11 else now.year


def worklist_frame() -> pd.DataFrame:
    rows = st.session_state.get("worklist") or []
    if not rows:
        return pd.DataFrame(columns=WORKLIST_COLUMNS)
    return pd.DataFrame(rows)[WORKLIST_COLUMNS]


def set_worklist(rows: list[dict], announcements: dict[str, dict] | None = None) -> None:
    st.session_state.worklist = rows
    if announcements is not None:
        st.session_state.worklist_announcements = announcements
    st.session_state.pop("worklist_editor", None)
    st.session_state.pop("company_selection_v81", None)


def clear_for_market_change() -> None:
    """Keep a research project single-market when the market selector changes."""
    st.session_state.worklist = []
    st.session_state.worklist_announcements = {}
    st.session_state.summaries = []
    st.session_state.comments = []
    st.session_state.screenings = []
    st.session_state.market_messages = []
    st.session_state.source_mode = A_AUTO_SOURCE if st.session_state.market_mode == A_SHARE else HK_AUTO_SOURCE
    reset_selection()
    st.session_state.pop("disclosure_search_count", None)
    persist_screen(source=f"{st.session_state.market_mode}研究")
    persist_summaries()
    persist_screenings()
    if st.session_state.research_id:
        research_store.save_comments(ROOT, current_account(), st.session_state.research_id, [])
        research_store.update_meta(
            ROOT,
            current_account(),
            st.session_state.research_id,
            stage="screen",
            quick_count=0,
            selected_count=0,
            deep_count=0,
            screening_count=0,
        )


def worklist_key(code: str, report_type: str, year: int, extra: str = "") -> str:
    return f"{code}|{report_type}|{year}|{extra}"


def selected_worklist_rows() -> pd.DataFrame:
    frame = worklist_frame()
    if frame.empty:
        return frame
    mask = frame["研究"].fillna(False).astype(bool)
    return frame.loc[mask].copy()


def announcement_for_row(row: dict) -> cninfo.CninfoAnnouncement | None:
    payload = st.session_state.worklist_announcements.get(
        worklist_key(str(row["证券代码"]), str(row["报告类型"]), int(row["报告期年份"]))
    )
    if not payload:
        return None
    try:
        return cninfo.CninfoAnnouncement(**payload)
    except TypeError:
        return None


def _date_search() -> None:
    default_yesterday = date.today() - timedelta(days=1)
    disclosure_date = st.date_input(
        "披露日期",
        value=default_yesterday,
        max_value=date.today(),
        format="YYYY-MM-DD",
        help="默认昨天。按巨潮公告披露日检索 A 股定期报告全文。",
        key="yesterday_disclosure_date",
    )
    if disclosure_date.weekday() >= 5:
        st.caption("昨天是周末时往往没有新披露，可改选最近交易日。")
    yesterday_types = st.multiselect(
        "报告类型",
        REPORT_TYPES,
        default=REPORT_TYPES,
        key="disclosure_report_types",
        help="可同时勾选季报、半年报、年报。",
    )
    if st.button("查询新披露名单", type="primary", **STRETCH):
        if not yesterday_types:
            st.error("请至少选择一种报告类型。")
        else:
            try:
                with st.spinner("正在从巨潮资讯检索名单……"):
                    found = cninfo.list_reports_by_date(CNINFO_CACHE, disclosure_date, yesterday_types)
            except Exception:
                st.error("财报数据源暂时无法连接，请稍后重试。现有名单未被修改。")
                found = None
            if found is None:
                return
            rows = []
            announcements = {}
            default_checked = len(found) <= 30
            for item in found:
                key = worklist_key(item.sec_code, item.report_type, item.report_year)
                rows.append(
                    {
                        "研究": default_checked,
                        "证券代码": item.sec_code,
                        "证券名称": item.sec_name,
                        "报告类型": item.report_type,
                        "报告期年份": item.report_year,
                        "披露日期": item.announcement_date,
                    }
                )
                announcements[key] = asdict(item)
            set_worklist(rows, announcements)
            st.session_state.market_messages = []
            st.session_state.disclosure_search_count = len(rows)
            st.session_state.source_mode = A_AUTO_SOURCE
            persist_screen(
                source="按日期选择",
                title=f"{disclosure_date.isoformat()} 新披露 · {len(rows)}家",
            )
            st.rerun()
    if st.session_state.get("disclosure_search_count") == 0:
        st.info("所选披露日和报告类型没有匹配的财报。请尝试其他披露日；披露日期不是报告期截止日。")


def _identify_companies(input_mode, market_mode, excel_upload, company_text):
    if input_mode == "上传 Excel":
        if not excel_upload:
            raise ValueError("请先上传 Excel。")
        with tempfile.TemporaryDirectory(prefix="filing_preview_") as preview_dir:
            preview_excel = Path(preview_dir) / "input.xlsx"
            preview_excel.write_bytes(excel_upload.getvalue())
            _, rows = read_company_rows(preview_excel)
        return cninfo.normalise_company_rows(rows, CNINFO_CACHE, market=market_mode), "上传 Excel"
    if not company_text.strip():
        raise ValueError("请填写至少一个股票名称或证券代码。")
    return cninfo.parse_company_identifiers(company_text, CNINFO_CACHE, market=market_mode), "名称/代码"


def _build_worklist(companies, market_mode, report_year, report_type, source_mode, source_name):
    rows = []
    announcements: dict[str, dict] = {}
    missing_reports: list[str] = []
    for company in companies:
        code, name = company.stock_code, company.company_name
        announcement = None
        if source_mode in AUTO_SOURCES:
            candidates = cninfo.search_reports_for_company(
                code,
                name,
                int(report_year),
                report_type,
                CNINFO_CACHE,
            )
            if not candidates:
                if english():
                    missing_reports.append(source_failure_message({
                        'stock_code': code, 'report_year': int(report_year),
                        'report_type': report_type}, is_english=True))
                else:
                    source = '港交所' if market_mode == HK_SHARE else '巨潮资讯'
                    missing_reports.append(f"{code} {simplify_text(name)}：{source}未找到{int(report_year)}年正式{report_type}全文。"
                                           "请核对报告期年份/类型；可改选已披露的报告或上传原版 PDF，不会自动替换为往年报告。")
                continue
            announcement = candidates[0]
        row = {
            "研究": True,
            "证券代码": code,
            "证券名称": name,
            "报告类型": report_type,
            "报告期年份": int(report_year),
            "披露日期": announcement.announcement_date if announcement else "",
        }
        rows.append(row)
        if announcement is not None:
            announcements[worklist_key(code, report_type, int(report_year))] = asdict(announcement)
    st.session_state.market_messages = missing_reports
    set_worklist(rows, announcements)
    persist_screen(source=source_name, title=f"{source_name} · {len(rows)}家")
    if not rows and missing_reports:
        raise ValueError(missing_reports[0])


def _manual_search(input_mode, market_mode) -> None:
    excel_upload = None
    company_text = ""
    zip_upload = None
    folder_value = ""
    auto_source = A_AUTO_SOURCE if market_mode == A_SHARE else HK_AUTO_SOURCE
    if input_mode == "上传 Excel":
        excel_upload = st.file_uploader(
            "原始 Excel（.xlsx）",
            type=["xlsx"],
            help="只需有证券代码或证券名称任一列。",
        )
    else:
        company_text = st.text_area(
            "股票名称或代码",
            placeholder=(
                "贵州茅台/600519/巨星科技/002444"
                if market_mode == A_SHARE
                else "腾讯控股/00700.HK/汇丰控股/00005.HK"
            ),
            height=92,
        )
    report_type = st.selectbox("报告类型", REPORT_TYPES, index=1)
    report_year = st.number_input(
        "报告期年份",
        min_value=2000,
        max_value=datetime.now().year,
        value=default_report_year(report_type),
        step=1,
        help="填写报告所属年份，不是公告发布年份。",
    )
    source_choices = [auto_source, "ZIP 压缩包"]
    if os.getenv("CLOUD_SHARE", "1").strip() in {"0", "false", "False", ""}:
        source_choices.append("本机文件夹")
    if st.session_state.get("source_mode") not in source_choices:
        st.session_state.source_mode = auto_source
    source_mode = st.radio(
        "PDF 来源",
        source_choices,
        horizontal=True,
        key="source_mode",
    )
    if source_mode == "ZIP 压缩包":
        zip_upload = st.file_uploader("包含财报 PDF 的 ZIP", type=["zip"])
    elif source_mode == "本机文件夹":
        folder_value = st.text_input("PDF 文件夹完整路径")
    st.session_state["_zip_upload"] = zip_upload
    st.session_state["_folder_value"] = folder_value
    if st.button("识别公司并列入右侧名单", **STRETCH):
        try:
            companies, source = _identify_companies(input_mode, market_mode, excel_upload, company_text)
            _build_worklist(companies, market_mode, int(report_year), report_type, source_mode, source)
        except Exception as error:
            st.error(str(error))
        else:
            st.rerun()


def _render_worklist() -> None:
    st.subheader("研究名单")
    current = worklist_frame()
    if current.empty:
        if st.session_state.market_mode == A_SHARE:
            st.info("按日期选择查询新披露，或识别 Excel / 名称代码后，A股公司会列在这里供勾选。")
        else:
            st.info("仅已找到港交所正式报告的港股公司会进入名单；业绩公告和未发布报告会被拦截。")
        return
    selected_count = int(current['研究'].fillna(False).astype(bool).sum())
    if english():
        total_n = len(current)
        st.caption(
            f"Total: {total_n} {'company' if total_n == 1 else 'companies'}; "
            f"selected: {selected_count} {'company' if selected_count == 1 else 'companies'}. "
            "Continue to quick analysis after selecting."
        )
    else:
        st.caption(f"共 {len(current)} 家，已勾选 {selected_count} 家。勾选后进入快速提炼。")
    if english():
        st.caption("股票名称按中文（英文）显示，可直接在表格中勾选。")
    for col, label, selected in zip(st.columns(2), ("全选", "清空勾选"), (True, False)):
        if col.button(label, **STRETCH):
            current["研究"] = selected
            set_worklist(current.to_dict("records"))
            persist_screen()
            st.rerun()
    edited = render_company_list(current, str(st.session_state.research_id))
    if not current["研究"].equals(edited["研究"]):
        st.session_state.worklist = edited.to_dict("records")
        persist_screen()
        st.rerun()


def render_screen_panel() -> None:
    left, right = st.columns([1.05, 1.15], gap="large")
    with left:
        st.subheader("研究输入")
        st.radio(
            "上市市场",
            [A_SHARE, HK_SHARE],
            horizontal=True,
            key="market_mode",
            on_change=clear_for_market_change,
            help="每项研究只能选择一个市场；切换市场会清空当前研究名单及后续结果。",
        )
        market_mode = st.session_state.market_mode
        st.caption(
            "A股财报从巨潮资讯下载。"
            if market_mode == A_SHARE
            else "港股会先核验港交所正式报告；业绩公告不会被当作中期报告或年报。"
        )
        for message in st.session_state.get("market_messages") or []:
            st.warning(str(message))
        input_modes = (
            ["按日期选择", "上传 Excel", "直接输入名称/代码"]
            if market_mode == A_SHARE
            else ["上传 Excel", "直接输入名称/代码"]
        )
        input_mode = st.radio(
            "公司来源",
            input_modes,
            horizontal=True,
            key=f"company_source_{market_mode}",
        )
        if input_mode == "按日期选择":
            _date_search()
        else:
            _manual_search(input_mode, market_mode)
    with right:
        _render_worklist()
