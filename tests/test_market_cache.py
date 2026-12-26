import json
from unittest.mock import patch

import pytest

from market_data import fetch_eastmoney_metrics


@pytest.mark.parametrize("code,fields", [
    ("600519.SH", {"TOTALOPERATEREVE": 100_000_000, "KCFJCXSYJLR": 1}),
    ("00700.HK", {"OPERATE_INCOME": 100_000_000}),
])
@pytest.mark.parametrize("broken", [b'{"raw":', b"\xff", b"[]", b'{"raw": [1]}'])
def test_invalid_metrics_cache_is_rebuilt_and_reused(tmp_path, code, fields, broken):
    path = tmp_path / f"{code}_2025-06-30.json"
    path.write_bytes(broken)
    row = {"REPORT_DATE": "2025-06-30", **fields}
    with patch("market_data._request_json", return_value={"result": {"data": [row]}}) as request:
        fresh = fetch_eastmoney_metrics(code, 2025, "半年度报告", tmp_path)
        cached = fetch_eastmoney_metrics(code, 2025, "半年度报告", tmp_path)

    request.assert_called_once()
    assert fresh.revenue_billion == 1
    assert cached == fresh
    assert json.loads(path.read_text(encoding="utf-8"))["report_date"] == "2025-06-30"


def test_failed_refresh_keeps_existing_cache_and_returns_source_error(tmp_path):
    path = tmp_path / "600519.SH_2025-06-30.json"
    broken = b'{"revenue_billion":'
    path.write_bytes(broken)
    with patch("market_data._request_json", side_effect=RuntimeError("offline")):
        metrics = fetch_eastmoney_metrics("600519", 2025, "半年度报告", tmp_path)

    assert "offline" in metrics.error
    assert not metrics.has_any()
    assert path.read_bytes() == broken
