"""Offline UI regressions for per-session settings, files and card eligibility."""
import io
from pathlib import Path
from types import SimpleNamespace
import sys
from zipfile import ZipFile

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import background_jobs
import i18n
import research_store
import ui_chat
import ui_quick
import ui_session


@pytest.fixture
def study(tmp_path, monkeypatch):
    user_dir = research_store.user_dir
    monkeypatch.setattr(research_store, 'user_dir', lambda root, account: user_dir(tmp_path, account))
    monkeypatch.setenv('DEEPSEEK_API_KEY', '')
    monkeypatch.setenv('OPENAI_API_KEY', '')
    i18n.configure('zh')
    meta = research_store.create_research(ROOT, 'qa', 'Card eligibility')
    yield meta['id']
    i18n.configure('zh')


def test_server_credentials_are_bound_to_the_server_endpoint(monkeypatch):
    monkeypatch.setenv('DEEPSEEK_API_KEY', 'server-only')
    monkeypatch.setenv('DEEPSEEK_BASE_URL', 'https://server.invalid')
    state = dict(ds_model='sample', ds_base_url='https://custom.invalid')
    monkeypatch.setattr(ui_session, 'st', SimpleNamespace(session_state=state))
    assert ui_session.model_settings() == ('server-only', 'sample', 'https://server.invalid')
    state['api_key_override_input'] = 'personal'
    assert ui_session.model_settings() == ('personal', 'sample', 'https://custom.invalid')
    state['api_key_override_input'] = ' '
    assert ui_session.model_settings() == ('server-only', 'sample', 'https://server.invalid')


def test_uploaded_pdf_survives_temporary_extraction_and_stays_in_its_study(study, tmp_path, monkeypatch):
    import pandas as pd
    import tempfile
    upload = io.BytesIO()
    with ZipFile(upload, 'w') as archive:
        archive.writestr("filings/00700.HK.pdf", b"matching report")
        archive.writestr("other.pdf", b"unused")
    state = dict(source_mode="ZIP 压缩包", _zip_upload=upload)
    progress = SimpleNamespace(progress=lambda *a, **kw: None)
    ui = SimpleNamespace(session_state=state, subheader=lambda *_: None, caption=lambda *_: None,
                         progress=lambda *a, **kw: progress, empty=lambda: None)
    monkeypatch.setattr(ui_quick, 'st', ui)
    monkeypatch.setattr(ui_quick, 'current_account', lambda: 'qa')
    # Streamlit's session proxy supports both mapping and attribute access.
    class State(dict):
        __getattr__ = dict.__getitem__
    ui.session_state = State(state, research_id=study)
    frame = pd.DataFrame([{"证券代码": "00700.HK", "证券名称": "腾讯控股", "报告期年份": 2025, "报告类型": "年度报告"}])
    with tempfile.TemporaryDirectory(dir=tmp_path) as folder:
        [(_, _, pdf, _)] = ui_quick._prepare_filings(frame, Path(folder))
    assert pdf.read_bytes() == b'matching report'
    assert pdf.is_relative_to(research_store.research_dir(ROOT, 'qa', study))
    assert not list(tmp_path.rglob('other.pdf'))

    monkeypatch.setattr(ui_chat, 'ROOT', tmp_path)
    monkeypatch.setattr(ui_chat, 'st', ui)
    monkeypatch.setattr(ui_chat, 'current_account', lambda: 'qa')
    assert ui_chat._resolve_summary_pdf({'matched_pdf': pdf.name}) == pdf
    monkeypatch.setattr(ui_chat, 'current_account', lambda: 'different-user')
    assert ui_chat._resolve_summary_pdf({'matched_pdf': pdf.name}) is None


@pytest.mark.parametrize('lang', ['zh', 'en'])
@pytest.mark.parametrize('code, market', [('600519', 'A股'), ('00700.HK', '港股')])
def test_only_eligible_cards_are_dispatched(study, monkeypatch, lang, code, market):
    def summary(year, **extra):
        return dict(stock_code=code, company_name='Sample', report_type='年度报告',
                    report_year=year, status='通过', selected=True, business='Services',
                    driver='Volume', substance='Sales rose.', screening_conclusion='暂定通过', **extra)
    items = [summary(2025), summary(2024, translation_failed=True), summary(2023, test_mode=True),
             {**summary(2022), 'status': '失败'}]
    dispatched = []
    monkeypatch.setattr(background_jobs, 'launch_job', lambda root, folder, language, request, key:
                        dispatched.append((language, request)))
    at = AppTest.from_file(str(ROOT / 'app.py'), default_timeout=30)
    for key, value in dict(ui_language=lang, user_name='QA', user_account='qa', view='research',
                           research_id=study, market_mode=market, summaries=items, ds_test_mode=True).items():
        at.session_state[key] = value
    at.run()
    assert not at.exception
    for index, year in enumerate(range(2025, 2021, -1)):
        box = at.checkbox(key=f'pick_{code}_年度报告_{year}_{index}')
        assert box.disabled == bool(index)
        assert box.value == (index == 0)
    at.button(key='sum_all').click().run()
    assert not at.exception
    assert [item['selected'] for item in at.session_state['summaries']] == [True, False, False, False]
    at.button(key='resume_deep_pass').click().run()
    assert not at.exception
    [(language, request)] = dispatched
    assert language == lang
    assert [item['report_year'] for item in request['chosen']] == [2025]
    assert 'api_key' not in request


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_sign_out_and_relogin_isolate_accounts_and_keep_saved_work(study, monkeypatch, lang):
    import auth
    monkeypatch.setattr("openai.OpenAI", lambda **kw: pytest.fail("Settings changes must stay offline"))
    monkeypatch.setattr(auth, "authenticate", lambda name, password: (
        {"username": name, "display_name": name.upper()} if password == "test-only" else None))
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45)
    app.session_state["ui_language"] = lang
    app.run()

    def submit(name, password="test-only"):
        app.text_input[0].set_value(name)
        app.text_input[1].set_value(password)
        app.button[0].click().run()
        assert not app.exception

    def sign_out():
        next(x for x in app.button if x.label in ("退出登录", "Sign out")).click().run()
        assert not app.exception
        assert app.session_state["user_account"] is None
        assert app.session_state["ui_language"] == lang
        assert app.session_state["api_key_override_input"] == ""
        assert app.session_state["ui_theme"] == "Dark"
        assert app.session_state["llm_chat_messages"] == []
        assert app.session_state["research_id"] is None
        for key in ("llm_chat_answer_drafts", "llm_chat_conversations", "_zip_upload"):
            assert key not in app.session_state
        assert [widget.value for widget in app.text_input] == ["", ""]

    submit("qa", "wrong")
    assert app.error and app.session_state["user_account"] is None
    submit("qa")
    app.button(key="open_" + study).click().run()
    assert not app.exception
    assert app.session_state["research_id"] == study
    app.selectbox(key="ui_theme").set_value("Light").run()
    app.text_input(key="api_key_override_input").set_value("session-only").run()
    assert not app.text_input(key="ds_base_url").disabled
    app.text_input(key="ds_base_url").set_value("https://custom.invalid").run()
    assert app.session_state["_translator"].base_url == "https://custom.invalid"
    app.text_input(key="api_key_override_input").set_value("").run()
    assert app.text_input(key="ds_base_url").disabled
    assert app.session_state["_translator"].base_url == ui_session.server_endpoint()
    app.text_input(key="api_key_override_input").set_value("session-only").run()
    for name in ("llm_chat_answer_drafts", "llm_chat_conversations", "_zip_upload"):
        app.session_state[name] = {"sample": "account-specific"}
    app.session_state["llm_chat_messages"] = [{"role": "user", "content": "Private question"}]
    sign_out()
    submit("second")
    assert app.session_state["user_account"] == "second"
    assert not any(button.key == "open_" + study for button in app.button)
    sign_out()
    submit("qa")
    app.button(key="open_" + study).click().run()
    assert not app.exception
    assert app.session_state["research_id"] == study
    assert app.session_state["llm_chat_messages"] == []


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_report_selector_distinguishes_filing_periods(study, tmp_path, lang):
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45)
    summaries, comments = [], []
    for year, kind, text in [(2024, "年度报告", "First brief"), (2025, "半年度报告", "Second brief")]:
        item = dict(stock_code="00700.HK", company_name="腾讯控股", report_year=year,
                    report_type=kind, status="通过", business="Technology services.",
                    driver="Volume", substance="Sales rose.", screening_conclusion="暂定通过")
        brief = tmp_path / f"{year}.md"
        brief.write_text(text, encoding="utf-8")
        summaries.append(item)
        comments.append(dict(item, path=str(brief), status="完成"))
    for key, value in dict(ui_language=lang, user_name="QA", user_account="qa", view="research",
                           research_id=study, summaries=summaries, comments=comments, ds_test_mode=True).items():
        app.session_state[key] = value
    app.run()
    assert not app.exception
    box = app.selectbox(key="final_report_company")
    assert "2024" in box.options[0] and "2025" in box.options[1]
    assert ("半年度报告" if lang == "zh" else "Interim Report") in box.options[1]
    assert any(x.value == "First brief" for x in app.markdown)
    box.set_value("00700.HK|2025|半年度报告").run()
    assert not app.exception
    assert any(x.value == "Second brief" for x in app.markdown)
    assert not any(x.value == "First brief" for x in app.markdown)


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_company_table_to_demo_summary_and_reopen(study, tmp_path, monkeypatch, lang):
    import cninfo
    import engine
    from datetime import date

    companies = [cninfo.ResolvedCompany("600519", "贵州茅台"), cninfo.ResolvedCompany("300750", "宁德时代")]
    reports = [cninfo.CninfoAnnouncement(c.stock_code, c.company_name, "", c.stock_code, "Interim report",
               "2025-08-12", "", "", 2025, "半年度报告") for c in companies]
    searched = []
    def by_date(cache, day, kinds):
        searched.append((day, kinds))
        return reports

    def download(announcements, cache, progress):
        assert announcements == reports[:1]
        pdf = tmp_path / "600519.pdf"
        pdf.write_bytes(b"test only")
        entry = cninfo.CninfoDownloadRecord("600519", "贵州茅台", "已下载", "", str(pdf))
        progress(1, 1, entry)
        return [pdf], [entry]

    def summary(company, pdf, **opts):
        assert opts["test_mode"] and pdf.name == "600519.pdf"
        return dict(stock_code=company.stock_code, company_name=company.company_name,
                    report_year=opts["report_year"], report_type=opts["report_type"],
                    status="需复核", business="Consumer products", message="测试模式未调用模型")

    monkeypatch.setattr(cninfo, "list_reports_by_date", by_date)
    monkeypatch.setattr(cninfo, "download_announcements", download)
    monkeypatch.setattr(engine, "summarize_one_fast", summary)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45)
    for key, value in dict(ui_language=lang, user_name="QA", user_account="qa", view="research",
                           research_id=study, ds_test_mode=True).items():
        app.session_state[key] = value
    app.run()

    def click(zh, en):
        next(x for x in app.button if x.label == (en if lang == "en" else zh)).click().run()
        assert not app.exception

    app.date_input(key="yesterday_disclosure_date").set_value(date(2025, 8, 12))
    app.multiselect(key="disclosure_report_types").set_value(["半年度报告"])
    click("查询新披露名单", "Find new filings")
    assert searched == [(date(2025, 8, 12), ["半年度报告"])]
    assert len(app.session_state["worklist"]) == 2
    app.text_input(key=f"company_filter_{study}").set_value("300750").run()
    assert not app.exception and len(app.dataframe[0].value) == 1
    click("清空勾选", "Clear selection")
    assert not any(row["研究"] for row in app.session_state["worklist"])
    click("全选", "Select all")
    assert all(row["研究"] for row in app.session_state["worklist"])
    app.text_input(key=f"company_filter_{study}").set_value("")
    app.number_input(key="ds_test_limit").set_value(1)
    click("开始快速提炼", "Start Quick Analysis")
    [result] = app.session_state["summaries"]
    assert result["test_mode"] and not result["selected"]
    assert app.checkbox(key="pick_600519_半年度报告_2025_0").disabled
    app.button(key="topbar_history").click().run()
    app.button(key="open_" + study).click().run()
    assert not app.exception
    assert app.session_state["summaries"] == [result]
    app.radio(key="market_mode").set_value("港股").run()
    assert not app.exception
    assert not app.session_state["summaries"] and not app.session_state["worklist"]
    assert app.session_state["source_mode"] == "港交所披露易自动下载"


def test_cover_samples_switch_languages_without_modifying_originals(study, tmp_path, monkeypatch):
    import json
    import ui_navigation
    samples = tmp_path / "samples"
    samples.mkdir()
    raw = {"zh": "集團收入增長 5%", "en": "Group revenue rose 5%."}
    entries = []
    for language, content in raw.items():
        file = samples / ("財報.md" if language == "zh" else "report.md")
        file.write_text(content, encoding="utf-8")
        entries.append(dict(path=file.name, ticker="00700.HK", report_year=2025, language=language,
                            company_name="騰訊控股" if language == "zh" else "Tencent Holdings",
                            report_type="半年度报告", source_url="https://www1.hkexnews.hk/test.pdf"))
    (samples / "manifest.json").write_text(json.dumps(dict(status="ready", samples=entries)), encoding="utf-8")
    monkeypatch.setattr(ui_navigation, "ROOT", tmp_path)
    downloaded = []
    real_download = ui_navigation.native_st.download_button
    def capture(label, data, **kwargs):
        downloaded.append((kwargs["file_name"], data.decode("utf-8")))
        return real_download(label, data, **kwargs)
    monkeypatch.setattr(ui_navigation.native_st, "download_button", capture)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
    app.button(key="cover_sample").click().run()
    for lang in ("zh", "en", "zh"):
        if app.session_state["ui_language"] != lang:
            app.selectbox(key="ui_language").set_value(lang).run()
        assert not app.exception
        name, content = (("财报.md", "集团收入增长 5%") if lang == "zh" else ("report.md", raw["en"]))
        assert downloaded[-1] == (name, content)
        assert any(item.value == content for item in app.markdown)
        assert any("https://www1.hkexnews.hk/test.pdf" in item.value for item in app.markdown)
        assert ("腾讯控股" if lang == "zh" else "Tencent Holdings") in app.selectbox(key="cover_sample_choice").options[0]
    assert (samples / "財報.md").read_text(encoding="utf-8") == raw["zh"]


@pytest.mark.parametrize("language", ["zh", "en"])
def test_published_sample_downloads_match_manifest(monkeypatch, language):
    import hashlib
    import json
    from unittest.mock import MagicMock

    import ui_navigation
    from simplified_chinese import simplify_text

    samples = ROOT / "samples"
    manifest = json.loads((samples / "manifest.json").read_text(encoding="utf-8"))
    entries = [entry for entry in manifest["samples"] if entry["language"] == language]
    monkeypatch.setattr(ui_navigation, "english", lambda: language == "en")
    monkeypatch.setattr(ui_navigation, "st", MagicMock())
    for index, entry in enumerate(entries):
        ui = MagicMock()
        ui.selectbox.return_value = index
        monkeypatch.setattr(ui_navigation, "native_st", ui)
        ui_navigation.render_sample()
        downloads = {call.kwargs["file_name"]: call.args[1] for call in ui.download_button.call_args_list}
        path = samples / entry["path"]
        digest = hashlib.sha256(downloads[path.name]).hexdigest()
        assert digest == entry["provenance"]["artifact_sha256"], path.name

        original = path.read_text(encoding="utf-8")
        preview = simplify_text(original) if language == "zh" else original
        ui.markdown.assert_any_call(preview)
        preview_name = f"{path.stem}-simplified.md" if preview != original else path.name
        assert downloads[preview_name] == preview.encode("utf-8")
        assert ui.download_button.call_count == (2 if preview != original else 1)


def test_changing_language_after_switching_market_keeps_other_language_files(study, tmp_path):
    item = dict(stock_code="600519", company_name="贵州茅台", report_type="半年度报告", report_year=2025,
                status="通过", selected=True, business="Consumer products.", substance="Sales rose.")
    report = tmp_path / "a-brief.md"
    report.write_text("A-share memo", encoding="utf-8")
    i18n.configure("en")
    research_store.save_summaries(ROOT, "qa", study, [item])
    research_store.save_comments(ROOT, "qa", study, [dict(item, path=str(report), status="完成")])
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45)
    for key, value in dict(ui_language="zh", user_name="QA", user_account="qa", view="research",
                           research_id=study, ds_test_mode=True).items():
        app.session_state[key] = value
    app.run()
    app.radio(key="market_mode").set_value("港股").run()
    app.selectbox(key="ui_language").set_value("en").run()
    assert not app.exception
    assert app.session_state["market_mode"] == "港股"
    assert not app.session_state["summaries"] and not app.session_state["comments"]
    app.button(key="topbar_history").click().run()
    app.button(key="open_" + study).click().run()
    assert not app.exception
    assert not app.session_state["summaries"] and not app.session_state["comments"]
    assert research_store.load_summaries(ROOT, "qa", study) == [item]
    assert research_store.load_comments(ROOT, "qa", study)[0]["path"] == str(report)
