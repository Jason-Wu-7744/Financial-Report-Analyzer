"""Chinese output is localized only after the source-language checks."""
import json
from pathlib import Path

from docx import Document
import pytest

import i18n
from simplified_chinese import SUMMARY_FIELDS, simplify_text
from ui_i18n import company_display_label


@pytest.fixture(autouse=True)
def language():
    i18n.configure('zh')
    yield
    i18n.configure('zh')


def test_real_memos_preserve_figures_references_and_existing_simplified_text():
    samples = Path(__file__).resolve().parents[1] / 'samples'
    hk = (samples / 'hk-00700-hk-2025h1-zh.md').read_text(encoding='utf-8')
    assert simplify_text(hk) == hk.replace('騰訊', '腾讯').replace('報', '报')
    mainland = (samples / 'a-600519-2025h1-zh.md').read_text(encoding='utf-8')
    assert simplify_text(mainland) == mainland


def test_summary_and_labels_preserve_issuer_identity():
    original = dict.fromkeys(SUMMARY_FIELDS, '騰訊業績增長 8.2% [S1]')
    original.update(company_name='騰訊控股', matched_pdf_path='財報/騰訊.pdf', status='通过')
    localized = i18n.localized_generation(lambda: original)()
    for field in SUMMARY_FIELDS:
        assert localized[field] == '腾讯业绩增长 8.2% [S1]'
        assert original[field] == '騰訊業績增長 8.2% [S1]'
    assert localized['company_name'] == '騰訊控股'
    assert localized['matched_pdf_path'] == '財報/騰訊.pdf'
    assert company_display_label(localized['company_name'], '00700.HK') == '腾讯控股（00700.HK）'
    i18n.configure('en')
    assert company_display_label(localized['company_name'], '00700.HK') == 'TENCENT (00700.HK)'


@pytest.mark.parametrize('lang,query', [('zh', '腾讯'), ('zh', '騰訊'), ('en', '騰訊')])
def test_company_filter_and_csv_simplify_but_keep_exchange_name(monkeypatch, lang, query):
    from unittest.mock import Mock
    import pandas as pd
    import company_list_ui as ui
    i18n.configure(lang)
    frame = pd.DataFrame([{'研究': False, '证券名称': '騰訊控股', '证券代码': '00700.HK', '报告类型': '年度报告'},
                          {'研究': False, '证券名称': '匯豐控股', '证券代码': '00005.HK', '报告类型': '年度报告'}])
    controls = Mock()
    controls.text_input.return_value = query
    controls.selectbox.return_value = 1
    monkeypatch.setattr(ui, 'st', controls)

    def editor(visible, **kwargs):
        assert len(visible) == 1 and visible.iloc[0, 1].startswith('腾讯控股')
        visible.iloc[0, 0] = True
        return visible

    monkeypatch.setattr(ui.native_st, 'data_editor', editor)
    result = ui.render_company_list(frame, 'qa')
    assert result['证券名称'].tolist() == ['騰訊控股', '匯豐控股']
    assert result['研究'].tolist() == [True, False]
    csv = controls.download_button.call_args.args[1].decode('utf-8-sig')
    assert '腾讯控股' in csv and '汇丰控股' in csv and 'True' in csv


def test_generated_files_keep_raw_sources_and_quotes_and_refresh_on_retry(tmp_path):
    md = tmp_path / '匯豐.md'
    docx, data = md.with_suffix('.docx'), md.with_suffix('.json')
    url = 'https://example.org/匯豐.pdf?file=財報'
    md.write_text(f'# 匯豐\n[財報]({url}) [本期PDF第7頁] 2.5%', encoding='utf-8')
    quote = '本集團收入增加2.5%'
    data.write_text(json.dumps({'checks': [{'finding': quote, 'evidence_quote': quote,
        'evidence_quotes': [quote], 'disproof': {'numerator_quote': quote}}],
        'sources': [{'title': '財報', 'url': url}]}), encoding='utf-8')
    document = Document()
    document.sections[0].header.paragraphs[0].text = '集團'
    document.add_table(1, 1).cell(0, 0).text = quote
    document.add_paragraph().add_run('財報').bold = True
    document.save(docx)
    files = {path: path.read_bytes() for path in (md, data, docx)}
    generate = i18n.localized_generation(lambda: {'path': str(md), 'filename': md.name,
        'docx_path': str(docx), 'json_path': str(data), 'status': '完成'})
    report = generate()
    display = Path(report['path'])
    assert report['filename'] == display.name == '汇丰.md'
    assert display.read_text(encoding='utf-8') == f'# 汇丰\n[财报]({url}) [本期PDF第7页] 2.5%'
    assert i18n.localize_artifact(display) == i18n.localize_artifact(md) == display
    converted = Document(report['docx_path'])
    assert converted.sections[0].header.paragraphs[0].text == '集团'
    assert converted.tables[0].cell(0, 0).text == '本集团收入增加2.5%'
    assert converted.paragraphs[0].runs[0].bold and converted.paragraphs[0].text == '财报'
    exported = json.loads(Path(report['json_path']).read_text(encoding='utf-8'))
    assert exported['sources'] == [{'title': '财报', 'url': url}]
    check = exported['checks'][0]
    assert check['finding'] == '本集团收入增加2.5%'
    assert check['evidence_quote'] == check['evidence_quotes'][0] == check['disproof']['numerator_quote'] == quote
    assert all(path.read_bytes() == raw for path, raw in files.items())
    md.write_text('更新報告', encoding='utf-8')
    assert Path(generate()['path']).read_text(encoding='utf-8') == '更新报告'


def test_streamed_answer_simplifies_without_touching_user_question_or_link():
    from streamlit.testing.v1 import AppTest
    source = '''
import streamlit as st
from chat_panel import render_chat_drawer
st.session_state.setdefault('llm_chat_messages', [])
def stream(*args, **kwargs):
    yield "content", "匯豐[業績](https://example.org/"
    yield "content", "匯豐.pdf)增長 2.5%"
render_chat_drawer(st.session_state, model="test", is_english=False,
                   summary={}, display_label=lambda *_: "",
                   build_messages=lambda _: ([], "", ""), stream_reply=stream)
'''
    app = AppTest.from_string(source, default_timeout=30).run()
    app.chat_input[0].set_value('匯豐業績？').run()
    assert not app.exception
    question, answer = app.session_state['llm_chat_messages']
    assert question['content'] == '匯豐業績？'
    assert answer['content'] == '汇丰[业绩](https://example.org/匯豐.pdf)增长 2.5%'


def test_switch_language_in_saved_hk_research_keeps_original_files(tmp_path, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import research_store

    root = Path(__file__).resolve().parents[1]
    user_dir = research_store.user_dir
    monkeypatch.setattr(research_store, 'user_dir', lambda _, account: user_dir(tmp_path, account))
    monkeypatch.setenv('DEEPSEEK_API_KEY', '')
    monkeypatch.setenv('OPENAI_API_KEY', '')
    account = 'switch'
    rid = research_store.create_research(root, account, 'Switch test')['id']
    for lang in ('en', 'zh'):
        i18n.configure(lang)
        brief = tmp_path / f'brief-{lang}.md'
        brief.write_text('騰訊股份 12.3%' if lang == 'zh' else 'TENCENT 12.3%', encoding='utf-8')
        item = dict(stock_code='00700.HK', company_name='騰訊控股', report_year=2025,
                    report_type='半年度报告', selected=True, status='通过',
                    business='金融科技與企業服務' if lang == 'zh' else 'Enterprise services',
                    substance='毛利率增長' if lang == 'zh' else 'Gross margin rose.',
                    screening_conclusion='暂定待补证')
        comment = dict(item, path=str(brief), status='完成', message='財報已核實' if lang == 'zh' else 'Ready.')
        research_store.save_summaries(root, account, rid, [item])
        research_store.save_comments(root, account, rid, [comment])
    app = AppTest.from_file(str(root / 'app.py'), default_timeout=45)
    for key, value in dict(ui_language='zh', user_name='QA', user_account=account, view='research',
                           research_id=rid, summaries=[item], comments=[comment], ds_test_mode=True).items():
        app.session_state[key] = value
    app.run()
    for index, lang in enumerate(('zh', 'en', 'zh')):
        if index:
            app.selectbox(key='ui_language').set_value(lang).run()
        assert not app.exception
        display = '\n'.join(x.value for x in [*app.markdown, *app.caption])
        for phrase in ('腾讯控股', '金融科技与企业服务', '毛利率增长', '腾讯股份 12.3%', '财报已核实'):
            assert (phrase in display) == (lang == 'zh')
        assert ('TENCENT 12.3%' in display) == (lang == 'en')
    assert (tmp_path / 'brief-zh.md').read_text(encoding='utf-8') == '騰訊股份 12.3%'
