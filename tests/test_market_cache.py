import json
from unittest.mock import patch

import pytest

from market_data import fetch_eastmoney_metrics


@pytest.mark.parametrize("code,fields", [
    ("600519.SH", {"TOTALOPERATEREVE": 100_000_000, "KCFJCXSYJLR": 1}),
    ("00700.HK", {"OPERATE_INCOME": 100_000_000}),
])
@pytest.mark.parametrize("broken", [
    b'{"raw":', b"\xff", b"[]", b'{"raw": [1]}',
    b'{"revenue_billion": 9, "report_date": "2024-06-30"}',
    b'{"revenue_billion": 9, "report_date": "2025-06-30", "raw": {"REPORT_DATE": "2024-06-30 00:00:00"}}',
    b'{"revenue_billion": 9, "raw": {"REPORTDATE": "2025-03-31"}}',
])
def test_invalid_metrics_cache_is_rebuilt_and_reused(tmp_path, code, fields, broken):
    path = tmp_path / f"{code}_2025-06-30.json"
    path.write_bytes(broken)
    row = {"REPORT_DATE": "2025-06-30 00:00:00", **fields}
    with patch("market_data._request_json", return_value={"result": {"data": [row]}}) as request:
        fresh = fetch_eastmoney_metrics(code, 2025, "半年度报告", tmp_path)
        cached = fetch_eastmoney_metrics(code, 2025, "半年度报告", tmp_path)

    request.assert_called_once()
    assert fresh.revenue_billion == 1
    assert cached == fresh
    assert json.loads(path.read_text(encoding="utf-8"))["report_date"] == "2025-06-30"


@pytest.mark.parametrize("metadata", [
    {},
    {"report_date": "2025-06-30", "raw": {"REPORT_DATE": None}},
    {"raw": {"REPORTDATE": "2025-06-30T00:00:00"}},
])
def test_compatible_metrics_cache_needs_no_request(tmp_path, metadata):
    path = tmp_path / "600519.SH_2025-06-30.json"
    path.write_text(json.dumps({"revenue_billion": 1, **metadata}), encoding="utf-8")
    with patch("market_data._request_json") as request:
        metrics = fetch_eastmoney_metrics("600519", 2025, "半年度报告", tmp_path)

    request.assert_not_called()
    assert metrics.revenue_billion == 1


@pytest.mark.parametrize("broken", [
    b'{"revenue_billion":',
    b'{"revenue_billion": 9, "report_date": "2024-06-30"}',
])
def test_failed_refresh_keeps_existing_cache_and_returns_source_error(tmp_path, broken):
    path = tmp_path / "600519.SH_2025-06-30.json"
    path.write_bytes(broken)
    with patch("market_data._request_json", side_effect=RuntimeError("offline")):
        metrics = fetch_eastmoney_metrics("600519", 2025, "半年度报告", tmp_path)

    assert "offline" in metrics.error
    assert not metrics.has_any()
    assert path.read_bytes() == broken
