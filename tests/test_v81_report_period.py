"""Regression coverage for cross-period source selection and report exports."""
import json
from datetime import date
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
import requests

import cninfo
import engine
import hkex
import screening_engine


@pytest.mark.parametrize(("title", "expected"), [
    ("二零二五年年報", 2025),
    ("二〇二五年度報告", 2025),
    ("2024/25 年報", 2025),
    ("年報 2025/2026", 2026),
    ("2025／26 年報", 2026),
    ("2025年《中電年報》(附《氣候願景2050》)", 2025),
    ("2025-03-31 Annual Report", 2025),
    ("2025年中期業績報告", 2025),
])
def test_fiscal_year_is_unique(title, expected):
    assert hkex.report_title_year(title) == expected
    assert [year for year in (2024, 2025, 2026) if hkex._year_matches(title, year)] == [expected]


def test_interim_report_not_annual():
    for title in ("2025年半年度報告", "2025年半年度报告", "2025 Semi-Annual Report"):
        assert not hkex._is_wanted_report(title, 2025, "年度报告")
    assert hkex.report_title_year("年度报告\n2026 年 4 月", cover=True) is None


def test_normalize_names_for_matching_only():
    assert hkex._company_name_key("中國移動") == hkex._company_name_key("中国移动")
    text = "EXAMPLE   CORP 2025年半年度报告"
    page = engine.ExtractedPage(1, text)
    assert not engine.validate_report_source([page], engine.CompanyRow(2, "600519", "Example Corp", {}), "半年度报告", 2025)
    assert page.text == text


def _response(content, expected=None):
    response = requests.Response()
    response.raw = BytesIO(content)
    response.headers['Content-Length'] = str(len(content) if expected is None else expected)
    return response


def test_interrupted_pdf_is_restarted_and_only_complete_body_is_cached(tmp_path, monkeypatch):
    client = hkex.HkexClient(tmp_path)
    bad = _response(b'partial')
    def interrupted(chunk_size):
        yield b'partial'
        raise requests.exceptions.ChunkedEncodingError('broken connection')
    bad.iter_content = interrupted
    content = _pdf('Annual Report 2025')
    responses = iter([bad, _response(b'truncated', len(content)), _response(content)])
    monkeypatch.setattr(client, '_get', lambda url, stream: next(responses))
    monkeypatch.setattr(hkex.time, 'sleep', lambda _: None)
    dest = tmp_path / 'filing.pdf'
    with cninfo.cache_write_path(dest) as temp:
        client._write_pdf('https://example.invalid/report.pdf', temp)
        assert not dest.exists()
    assert dest.read_bytes() == content
    assert not list(tmp_path.rglob('*.part'))


def test_stalled_pdf_terminates_without_publishing_partial_file(tmp_path, monkeypatch):
    client = hkex.HkexClient(tmp_path)
    times = iter([0,121,122,243,244,365])
    monkeypatch.setattr(hkex, 'time', SimpleNamespace(monotonic=lambda: next(times), sleep=lambda _: None))
    monkeypatch.setattr(client, '_get', lambda url, stream: _response(b'late'))
    dest = tmp_path / 'filing.pdf'
    with pytest.raises(requests.Timeout), cninfo.cache_write_path(dest) as temp:
        client._write_pdf('https://example.invalid/report.pdf', temp)
    assert not dest.exists() and not list(tmp_path.rglob('*.part'))


def _pdf(text):
    with pymupdf.open() as doc:
        for _ in range(8):
            doc.new_page().insert_text((50, 50), text)
        doc.set_metadata({"subject": "x" * 51000})
        return doc.tobytes()


def test_hk_undated_search_checks_pdf_and_caches_only_the_matching_period(tmp_path, monkeypatch):
    client = hkex.HkexClient(tmp_path)
    monkeypatch.setattr(client, "resolve_security", lambda *a: {
        "canonical_code": "00003.HK", "canonical_name": "香港中華煤氣", "stock_id": "3",
    })
    records = [
        {"TITLE": "年報", "FILE_LINK": f"/{year}.pdf", "DATE_TIME": f"{year+1}/04/01"}
        for year in (2024, 2025)
    ]
    monkeypatch.setattr(client, "raw_financial_documents", lambda *a: records)
    calls = []

    def fetch(url, *, stream):
        assert stream
        calls.append(url)
        return _response(_pdf(f"Annual Report {Path(url).stem}"))

    monkeypatch.setattr(client, "_get", fetch)
    path, chosen, cached = client.download_report("00003.HK", "", 2024, "年度报告")
    assert calls == [f"{hkex.HKEX_ROOT}/{year}.pdf" for year in (2025, 2024)]
    assert chosen.download_url == calls[-1] and path.is_file() and cached
    assert list(tmp_path.rglob("*.pdf")) == [path] and not list(tmp_path.rglob("*.part"))
    assert not client.search_reports("00003.HK", "", 2026, "年度报告")


def test_hk_filings_without_news_ids_do_not_share_pdfs_when_link_digits_match(tmp_path, monkeypatch):
    client = hkex.HkexClient(tmp_path)
    monkeypatch.setattr(client, "resolve_security", lambda *a: {
        "canonical_code": "00700.HK", "canonical_name": "騰訊控股", "stock_id": "700",
    })
    rows = [
        {"TITLE": "Annual Report 2025", "DATE_TIME": "01/04/2026", "FILE_LINK": f"/2026/0401/{name}.pdf"}
        for name in ("original", "revised")
    ]
    monkeypatch.setattr(client, "raw_financial_documents", lambda *a: rows)
    documents = {hkex.HKEX_ROOT + row["FILE_LINK"]: _pdf(row["FILE_LINK"]) for row in rows}
    calls = []

    def fetch(url, *, stream):
        assert stream
        calls.append(url)
        return _response(documents[url])

    monkeypatch.setattr(client, "_get", fetch)
    filings = client.search_reports("00700.HK", "", 2025, "年度报告")
    assert [item.download_url for item in filings] == list(documents)
    for item in filings:
        path, cached = client.download_announcement(item)
        assert not cached
        assert path.read_bytes() == documents[item.download_url]
        assert cninfo.load_cninfo_metadata(path)["source_url"] == item.download_url
    for item in filings:
        path, cached = client.download_announcement(item)
        assert cached and path.read_bytes() == documents[item.download_url]
        metadata = json.loads(path.with_suffix(".cninfo.json").read_text(encoding="utf-8"))
        assert metadata["announcement_id"] == ""
    assert calls == list(documents)


SHANGHAI_MIDNIGHT_MS = 1735660800000  # 2025-01-01 00:00:00 +08:00


@pytest.mark.parametrize(("revision_time", "expected_pdf"), [
    (SHANGHAI_MIDNIGHT_MS - 1, "original.pdf"),
    (SHANGHAI_MIDNIGHT_MS + 86_400_000 - 1, "revised.pdf"),
    (SHANGHAI_MIDNIGHT_MS + 86_400_000, "original.pdf"),
    (None, "original.pdf"),
    ("invalid", "original.pdf"),
    (10**30, "original.pdf"),
])
def test_cninfo_disclosure_date_filters_before_ranking_revisions(tmp_path, monkeypatch, revision_time, expected_pdf):
    client = cninfo.CninfoClient(tmp_path)
    original = {
        "secCode": "600519", "announcementTitle": "2024年年度报告",
        "adjunctType": "PDF", "adjunctUrl": "original.pdf",
        "announcementTime": SHANGHAI_MIDNIGHT_MS,
    }
    revision = {
        **original, "announcementTitle": "2024年年度报告（修订）",
        "adjunctUrl": "revised.pdf", "announcementTime": revision_time,
    }
    response = SimpleNamespace(json=lambda: {"announcements": [original, revision]})
    monkeypatch.setattr(client, "_post", lambda *a, **k: response)

    reports = client.search_reports_by_disclosure_date(date(2025, 1, 1))

    assert [(r.announcement_date, r.adjunct_url) for r in reports] == [("2025-01-01", expected_pdf)]


@pytest.mark.parametrize("announcement_id", [None, "   "])
def test_cninfo_caches_revisions_separately_without_an_id(tmp_path, monkeypatch, announcement_id):
    client = cninfo.CninfoClient(tmp_path)
    original = {
        "secCode": "600519", "secName": "贵州茅台", "announcementId": announcement_id,
        "announcementTitle": "2024年年度报告", "adjunctType": "PDF", "adjunctUrl": "original.pdf",
    }
    revision = {**original, "announcementTitle": "2024年年度报告（修订）", "adjunctUrl": "revised.pdf"}
    filings = [
        client._parse_announcement(row, report_year=2024, report_type="年度报告")
        for row in (original, revision)
    ]
    documents = {item.download_url: _pdf(item.adjunct_url) for item in filings}
    calls = []

    def fetch(url, *, stream):
        assert stream
        calls.append(url)
        return SimpleNamespace(content=documents[url])

    monkeypatch.setattr(client, "_get", fetch)
    paths = [client.download_announcement(item)[0] for item in filings]
    assert paths[0] != paths[1]
    for item, path in zip(filings, paths):
        assert path.read_bytes() == documents[item.download_url]
        assert cninfo.load_cninfo_metadata(path)["source_url"] == item.download_url
        assert client.download_announcement(item) == (path, True)
    assert calls == [item.download_url for item in filings]


def test_cninfo_exact_issuer_and_china_timezone(tmp_path, monkeypatch):
    client = cninfo.CninfoClient(tmp_path)
    monkeypatch.setattr(client, "stock_catalog", lambda: [{"code": "600519", "zwjc": "贵州茅台", "orgId": "1"}])
    with pytest.raises(ValueError):
        client.resolve_security("600518", "贵州茅台")
    rows = [{"secCode": code, "announcementTitle": "2025年年度报告", "adjunctType": "PDF",
             "adjunctUrl": f"{code}.pdf", "announcementTime": 1735660800000}
            for code in ("600518", "600519")]
    monkeypatch.setattr(client, "_post", lambda *a, **k: SimpleNamespace(json=lambda: {"announcements": rows}))
    reports = client.search_reports("600519", "贵州茅台", 2025, "年度报告")
    assert [item.sec_code for item in reports] == ["600519"]
    assert reports[0].announcement_date == "2025-01-01"
    monkeypatch.setattr(client, "_get", lambda *a, **k: SimpleNamespace(content=_pdf("Annual Report 2025")))
    path, _, cached = client.download_report("600519", "贵州茅台", 2025, "年度报告")
    assert not cached
    path.write_bytes(b"%PDF" + b" " * 11000)
    restored, cached = client.download_announcement(reports[0])
    assert not cached and path == restored
    assert client.download_announcement(reports[0]) == (restored, True)


@pytest.mark.parametrize(("ticker", "name", "title"), [
    ("600519", "贵州茅台", "贵州茅台酒股份有限公司 2024 年度报告\n2025年4月"),
    ("00005.HK", "匯豐控股", "滙豐控股有限公司 二零二四年度報告"),
    ("600519", "贵州茅台", "贵州茅台酒股份有限公司 2025 年度报告\n证券代码：600518"),
    ("00005.HK", "匯豐控股", "騰訊控股 2025 年度報告"),
])
def test_summary_stops_before_model_or_market_on_mismatched_pdf(tmp_path, monkeypatch, ticker, name, title):
    monkeypatch.setattr(engine, "extract_pdf_pages", lambda *a: [engine.ExtractedPage(1, title)])
    def forbidden(*a, **k):
        pytest.fail("mismatched source cannot be analysed")
    for function in ("load_market_metrics", "resolve_financial_metrics", "summarize_with_deepseek_fast", "screen_fast"):
        monkeypatch.setattr(engine, function, forbidden)
    result = engine.summarize_one_fast(engine.CompanyRow(2, ticker, name, {}), tmp_path / "source.pdf",
        report_year=2025, report_type="年度报告", cache_dir=tmp_path, api_key="mock", model="mock",
        base_url="https://example.invalid", test_mode=False)
    assert result["source_mismatch"] and result["source_unavailable"] and result["model_skipped"]
    assert result["status"] == "失败" and result["retryable"] and not result["selected"]


@pytest.mark.parametrize("folder", ["screenings", "screenings_en"])
def test_period_exports_keep_separate_originals_for_same_day_retry(tmp_path, monkeypatch, folder):
    monkeypatch.setattr(screening_engine, "OpenAI", lambda **k: object())
    monkeypatch.setattr(screening_engine, "_generate_complete_review", lambda *a, **k: {
        "checks": [screening_engine._blank_check(cid) for cid in screening_engine.CHECK_ORDER],
    })
    snapshots = {}
    for year, kind in [(2025, "年度报告"), (2025, "半年度报告"), (2024, "年度报告")]:
        result = screening_engine.screen_full(company_name="示例", stock_code="00003.HK",
            report_type=kind, report_year=year, metrics={}, evidence_text="Example issuer filing.",
            source_url="https://example.invalid/report.pdf", output_dir=tmp_path / folder,
            api_key="mock", model="mock", base_url="https://example.invalid", test_mode=False)
        assert result["status"] == "完成" and not result["docx_error"]
        for key in ("path", "docx_path", "json_path"):
            path = Path(result[key])
            assert path.is_file() and path not in snapshots
            snapshots[path] = path.read_bytes()
        data = json.loads(Path(result["json_path"]).read_text(encoding="utf-8"))
        assert f"{year}年{kind}" in data["sources"][0]["title"]
    assert all(path.read_bytes() == content for path, content in snapshots.items())
