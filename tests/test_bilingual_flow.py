"""Real failure patterns from four independent interim-report runs."""
import pytest
import i18n
import source_status


def test_english_risk_header_and_singular_count():
    assert i18n.normalize_english_grammar("Fatal risk risk screening · 1 items, 11 items") == "Fatal risk screening · 1 item, 11 items"


def test_cash_bridge_accounting_sign_and_real_mismatch():
    from statement_scope import displayed_cash_bridge_issues
    line = "现金桥：期初132,519+经营151,265+投资(72,407)+融资(30,111)+汇兑791=期末182,057，差额0"
    assert not displayed_cash_bridge_issues(line)
    assert not displayed_cash_bridge_issues(line.replace('(72,407)', '(-72,407)'))
    assert displayed_cash_bridge_issues(line.replace('182,057','182,058'))
    assert displayed_cash_bridge_issues(line.replace('(72,407)','72,407'))


def test_report_scope_can_describe_model_work_without_claiming_verification():
    from deep_research import clarify_deep_review_labels
    note = '**程序检查范围：** 模型已列示现金桥加减等式及利润归属等式，待人工复核。无人工审阅记录，未声称已核对原文或交叉核验。'
    assert clarify_deep_review_labels(note) == (note, [])
    assert clarify_deep_review_labels('本次已核对原文。')[1]
    assert clarify_deep_review_labels('程序检查范围：程序已核对现金桥。')[1]
    assert clarify_deep_review_labels('未声称完全准确。已核对原文。')[1]


def test_unbracketed_page_range_stays_intact_in_long_prose():
    source = '本期PDF第5、6、7、9、13、15、17、18、19、21、23、24、25、26、27、28、32、33、34、86–88页'
    plan = i18n.translation_plan('财报原文，' + source + '。' , limit=35)
    assert any(source in part for part, _ in plan)
    _, locked = i18n.protected_translation_input(source, financial_context=True)
    assert len(locked) == 1
    assert list(locked.values())[0].startswith('Current filing PDF pp. 5, 6, 7, 9')
    assert i18n.numeric_tokens(source) == i18n.numeric_tokens(list(locked.values())[0])


@pytest.mark.parametrize('change', ['102%至46,583百万元', '102%到46,583百萬元', '102%至46,583.5百万元'])
def test_growth_and_grouped_amount_are_separate_locked_facts(change):
    masked, tokens = i18n.protected_translation_input('资本开支增'+change, financial_context=True)
    assert '102%' in tokens.values()
    assert any(value.startswith('46,583') and value.endswith('million') for value in tokens.values())
    assert not i18n.translation_validation_errors(change, i18n.restore_translation_tokens(
        'Up __KEEP_A__ to __KEEP_B__', tokens))


@pytest.mark.parametrize('cn,en', [
    ('[本期PDF第45页，模型计算]', '[Current filing PDF p. 45, model calculation]'),
    ('[本期PDF第24页、第33页]', '[Current filing PDF pp. 24, 33]'),
    ('[本期PDF第24頁、第33頁、第45頁，模型計算]', '[Current filing PDF pp. 24, 33, 45, model calculation]'),
])
def test_embedded_page_list_and_attribution_are_english(cn, en):
    masked, tokens = i18n.protected_translation_input(cn, financial_context=True)
    assert i18n.restore_translation_tokens(masked, tokens) == en
    assert not i18n.translation_validation_errors(cn, en)
    assert i18n.translation_validation_errors(cn, en.replace('p.', 'page').replace('pp.', 'pages'))


def test_quarter_label_is_not_a_risk_rule():
    source = '2025Q2经营现金流，风险Q2'
    target = '2025 Q2 operating cash flow, risk Q2'
    assert i18n.protected_tokens(source) == i18n.protected_tokens(target) == {'Q2': 1}
    assert not i18n.translation_validation_errors(source, target)
    assert 'references changed' in i18n.translation_validation_errors(source, target.replace('risk Q2', 'risk C2'))
    _, tokens = i18n.protected_translation_input(source, financial_context=True)
    assert list(tokens.values())[0] == '2025Q2'


@pytest.mark.parametrize('failure', [
    {'status': '失败'}, {'retryable': True}, {'translation_failed': True}, {'test_mode': True},
    {'message': '测试模式未调用模型'}, {'message': 'DEMO ONLY: no model analysis was performed.'},
    {'canonical_result': {'source_unavailable': True}}, {'model_skipped': True},
])
def test_ineligible_cards_do_not_feed_the_worker(failure):
    assert not source_status.summary_eligible({'stock_code': '00700.HK', **failure})
    assert source_status.summary_eligible({'stock_code': '00700.HK', 'status': '需复核'})


def test_worker_revalidates_source_and_keeps_metrics_on_risk_retry(tmp_path, monkeypatch):
    import background_jobs as jobs
    import research_store as store
    import job_worker
    import engine
    import screening_engine
    monkeypatch.setattr(job_worker, 'ROOT', tmp_path)
    i18n.configure('zh')
    pdf = tmp_path / 'source.pdf'
    pdf.write_bytes(b'%PDF-stub')
    item = dict(stock_code='600519', company_name='贵州茅台', report_year=2025,
                report_type='半年度报告', matched_pdf_path=str(pdf), revenue_billion=10)
    folder = store.research_dir(tmp_path, 'qa', 'run')
    md = folder / 'deep.md'
    md.write_text('Verified')
    store.save_comments(tmp_path, 'qa', 'run', [dict(item, status='通过', path=str(md),
                                                     report_schema='research-memo-v8.1')])
    calls = []
    def review(**kwargs):
        calls.append(kwargs['metrics'])
        return dict(item, status='完成', path=str(md), docx_error='Word error', docx_path='',
                    review_schema='evidence-review-v8.1')
    monkeypatch.setattr(screening_engine, 'screen_full', review)
    for year in (2024, 2025):
        pages = [engine.ExtractedPage(1, f'贵州茅台{year}年半年度报告\n经营现金流 100')]
        monkeypatch.setattr(engine, 'extract_pdf_pages', lambda *args: pages)
        request = folder / 'request.json'
        jobs.atomic_json(request, dict(account='qa', research_id='run', language='zh',
                         model='test', base_url='https://invalid.example', job_token=str(year), chosen=[item]))
        jobs.atomic_json(jobs.job_path(folder, 'zh'), dict(token=str(year)))
        job_worker.execute(request)
        assert jobs.read_job(jobs.job_path(folder, 'zh'))['status'] == 'partial'
        if year == 2024:
            assert not calls
    assert len(calls) == 1 and '10.0000' in calls[0].values()
    assert store.load_screenings(tmp_path, 'qa', 'run')[0]['retryable']
