"""Login, example reports, settings, and research history."""
from __future__ import annotations

import json
from html import escape

import streamlit as native_st

import auth
import research_store
from chat_state import close_chat
from engine import test_deepseek_connection
from i18n import english, static_text
from sample_provenance import official_filing_url
from simplified_chinese import simplify_text
from styles import css_for_theme, login_css
from ui_i18n import st
from ui_session import (
    ROOT, STRETCH, configure_translation, current_account, model_settings, open_research,
    persist_screen, reload_results, server_endpoint,
)


def select_language():
    native_st.selectbox(
        "Language / 语言" if not english() else "Language",
        ["zh", "en"],
        format_func=lambda value, is_en=english(): ("Chinese" if is_en else "中文") if value == "zh" else "English",
        key="ui_language", on_change=change_language,
    )


def change_language():
    close_chat(st.session_state)
    native_st.query_params["lang"] = st.session_state.ui_language
    configure_translation()
    reload_results()
    st.session_state.llm_pending_prompt = ""


def render_sample() -> None:
    """Show explicitly dated, pre-generated research without a model call."""
    sample_root = (ROOT / "samples").resolve()
    manifest = json.loads((sample_root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("status") != "ready":
        return
    language = "en" if english() else "zh"
    entries = [item for item in manifest.get("samples", []) if item.get("language") == language]
    if not entries:
        return
    st.caption("Pre-generated research based on official filings. Review the dated evidence and scope below."
               if english() else "根据官方财报预生成的研究示例；请留意披露时间与证据范围。")
    labels = [f"{item['company_name']} ({item['ticker']}) · {item['report_year']}" for item in entries]
    if not english():
        labels = [simplify_text(label) for label in labels]
    index = native_st.selectbox("Research example" if english() else "研究示例", range(len(entries)),
                                format_func=labels.__getitem__, key="cover_sample_choice")
    entry = entries[index]
    report_type = str(entry.get("report_type", "—"))
    report_type = static_text(report_type) if english() else simplify_text(report_type)
    path = (sample_root / str(entry.get("path", ""))).resolve()
    if path.suffix.lower() != ".md" or not path.is_relative_to(sample_root) or not path.is_file():
        st.error("The sample file is unavailable." if english() else "示例文件暂不可用。")
        return
    st.caption(("Sample prepared {generated}; automated checks {validated}. Source period: {year} {kind}."
                if english() else "样例整理于 {generated}；自动校验于 {validated}。财报期间：{year} {kind}。")
               .format(generated=entry.get("generated_at", "—"), validated=entry.get("validated_at", "—"),
                       year=entry.get("report_year", "—"), kind=report_type))
    source_url = official_filing_url(entry.get("source_url"))
    if source_url:
        label = "Official filing" if english() else "财报原文"
        native_st.markdown(f"[{label}]({source_url})")
    # The manifest covers the published Markdown with LF line endings, before conversion.
    original = path.read_bytes().replace(b"\r\n", b"\n")
    content = original.decode("utf-8")
    if not english():
        content = simplify_text(content)
    with st.expander("View research brief" if english() else "查看研究简报", expanded=True):
        native_st.markdown(content)
    download = content.encode("utf-8")
    label = "Download sample MD" if english() else "下载示例 MD"
    filename = path.name if english() else simplify_text(path.name)
    if download != original and (entry.get("provenance") or {}).get("artifact_sha256"):
        native_st.download_button("下载原版 MD（用于校验）", original, file_name=path.name,
                                  mime="text/markdown", key="sample_original_download")
        label = "下载简体版 MD"
        filename = f"{simplify_text(path.stem)}-simplified.md"
    native_st.download_button(label, download, file_name=filename, mime="text/markdown", key="sample_download")


def render_login() -> None:
    st.markdown(login_css(ROOT / "static" / "cover-v81.webp"), unsafe_allow_html=True)
    with st.container():
        st.markdown('<div class="login-shell-anchor"></div>', unsafe_allow_html=True)
        brand, credentials = st.columns([1.65, 1], gap="large")
        with brand:
            st.markdown(
                '<div class="hero-mini"><div class="page-kicker">FINANCIAL RESEARCH · V8.1</div>'
                '<div class="page-title">财报经营分析助手</div>'
                '<div class="cover-rule"></div>'
                '<div class="page-subtitle">从财报披露到深入研究，让分析更有依据。</div>'
                '<div class="cover-workflow">市场筛选 · 快速分析 · 深度研究</div></div>',
                unsafe_allow_html=True,
            )
        with credentials:
            select_language()
            with st.form("login_form"):
                username = st.text_input("账号", placeholder="demo1")
                password = st.text_input("密码", type="password", placeholder="请输入发放的密码")
                submitted = st.form_submit_button("登录", type="primary", **STRETCH)
            if submitted:
                user = auth.authenticate(username, password)
                if user:
                    st.session_state.user_name = user["display_name"]
                    st.session_state.user_account = user["username"]
                    st.session_state.view = "history"
                    st.session_state.research_id = None
                    st.rerun()
                st.error("账号或密码不正确。")
            st.caption("输出仅供研究辅助，不构成投资建议。")
            sample_manifest = ROOT / "samples" / "manifest.json"
            if sample_manifest.is_file() and json.loads(sample_manifest.read_text(encoding="utf-8")).get("status") == "ready":
                if st.button("查看真实研究示例", key="cover_sample", **STRETCH):
                    st.session_state.show_sample = True
            if st.session_state.get("show_sample"):
                render_sample()
    st.stop()


def logout_session() -> None:
    st.session_state.pending_logout = True
    st.rerun()


def start_new_research(title: str = "") -> None:
    st.session_state.new_research_open = False
    meta = research_store.create_research(ROOT, current_account(), (title or "").strip() or "未命名研究")
    open_research(meta["id"])


def new_research_dialog() -> None:
    title = st.text_input("研究名称", placeholder="例如：2026半年报初筛", max_chars=80)
    create_col, cancel_col = st.columns(2)
    if create_col.button("创建", type="primary", **STRETCH):
        start_new_research(title)
    if cancel_col.button("取消", **STRETCH):
        st.session_state.new_research_open = False
        st.rerun()


def go_history() -> None:
    persist_screen()
    # Selection changes are saved when made. Never overwrite a different
    # market's saved summaries with the current filtered view on navigation.
    st.session_state.view = "history"
    st.rerun()


def render_topbar(in_research: bool) -> None:
    st.markdown(css_for_theme(st.session_state.ui_theme, None), unsafe_allow_html=True)
    st.markdown(
        f'<div class="app-topbar"><div class="app-topbar-user">{escape(str(st.session_state.user_name))}'
        f'<span class="app-topbar-account">{escape(str(st.session_state.user_account or ""))}</span></div></div>',
        unsafe_allow_html=True,
    )

    if in_research:
        st.markdown('<div class="nav-history"></div>', unsafe_allow_html=True)
        if st.button("研究历史", key="topbar_history"):
            go_history()

    st.markdown('<div class="topbar-dots"></div>', unsafe_allow_html=True)
    with st.popover("⋮", help="设置"):
        select_language()
        if english():
            st.caption("English reports are translated after source-language validation. Translation uses additional model tokens; demo mode stays offline.")
            translator = st.session_state.get("_translator")
            if translator:
                st.caption(f"Translation tokens this session: {translator.input_tokens} input / {translator.output_tokens} output")
        with st.expander("页面风格", expanded=False):
            st.selectbox("界面风格", ["Dark", "Light"], key="ui_theme")
            st.caption("默认 Dark。可切换为浅色纸感界面，仅对本次登录有效。")
        if st.button("退出登录", **STRETCH):
            logout_session()
        with st.expander("API Key 设置", expanded=False):
            st.text_input(
                "API Key",
                type="password",
                placeholder="留空则用管理员密钥",
                help="所有人默认使用服务器密钥。原密钥不显示、不可复制；填写后仅本次登录有效。",
                key="api_key_override_input",
                autocomplete="off",
            )
            st.selectbox("模型", ["deepseek-v4-flash", "deepseek-v4-pro"], key="ds_model")
            custom = bool((st.session_state.get("api_key_override_input") or "").strip())
            if not custom:
                st.session_state.ds_base_url = server_endpoint()
            st.text_input("API 地址", key="ds_base_url", disabled=not custom)
            st.slider("候选页数（深度点评）", 12, 48, key="ds_max_pages")
            st.slider("候选字符数（深度点评）", 30000, 120000, step=5000, key="ds_max_chars")
            st.checkbox("测试模式：不调用 DeepSeek", key="ds_test_mode")
            st.number_input("最多处理公司数（0=全部）", min_value=0, max_value=10000, step=1, key="ds_test_limit")
            if st.button("测试连接", disabled=st.session_state.ds_test_mode, **STRETCH):
                try:
                    with st.spinner("正在测试……"):
                        connected_model = test_deepseek_connection(*model_settings())
                    st.success(f"连接成功：{connected_model}")
                except Exception as error:
                    st.error(f"Connection failed ({type(error).__name__})" if english() else f"连接失败：{type(error).__name__}")

    configure_translation()


def render_history() -> None:
    st.markdown('<div class="page-mode-history"></div>', unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown('<div class="history-hero-anchor"></div>', unsafe_allow_html=True)
        st.markdown(
            """
            <div class="brandline"><span class="brandmark">研</span><span>财报经营分析助手 · V8.1</span></div>
            <div class="page-kicker">RESEARCH HISTORY</div>
            """,
            unsafe_allow_html=True,
        )
        title_col, new_col = st.columns([6.4, 0.9], vertical_alignment="center")
        with title_col:
            st.markdown('<div class="page-title history-page-title">研究历史</div>', unsafe_allow_html=True)
        with new_col:
            st.markdown('<div class="title-new"></div>', unsafe_allow_html=True)
            if st.button("新建", key="history_new", **STRETCH):
                st.session_state.new_research_open = True
            if st.session_state.get("new_research_open"):
                # Bind the title after the current session language is known.
                st.dialog("新建研究", width="small")(new_research_dialog)()
        st.markdown(
            '<div class="page-subtitle">每位用户独立保存。先全市场筛选，再快速提炼，最后只对有意思的公司写点评。</div>',
            unsafe_allow_html=True,
        )
    items = research_store.list_researches(ROOT, current_account())
    if not items:
        st.info("还没有研究记录。点击标题右侧「新建」开始。")
        return
    st.caption(f"共 {len(items)} 条，仅显示当前账号。")
    for start in range(0, len(items), 2):
        cols = st.columns(2, gap="medium")
        for offset, col in enumerate(cols):
            index = start + offset
            if index >= len(items):
                break
            item = items[index]
            stage = research_store.STAGE_LABELS.get(str(item.get("stage") or "screen"), "全市场筛选")
            with col:
                with st.container(border=True):
                    st.markdown('<div class="history-card-anchor"></div>', unsafe_allow_html=True)
                    st.markdown(
                        f"<div class='pick-title'>{escape(str(item.get('title') or '未命名研究'))}</div>"
                        f"<div class='history-card'><div class='meta'>{escape(str(item.get('updated_at') or ''))}"
                        f"　{escape(stage)}　名单 {int(item.get('company_count') or 0)}"
                        f"　快筛 {int(item.get('quick_count') or 0)}"
                        f"　点评 {int(item.get('deep_count') or 0)}</div></div>",
                        unsafe_allow_html=True,
                    )
                    if st.button("打开", key=f"open_{item.get('id')}", **STRETCH):
                        open_research(str(item.get("id")))
