import unittest
from unittest.mock import patch

from market_data import _metrics_from_cache, fetch_eastmoney_metrics


class MarketGrowthTests(unittest.TestCase):
    def test_zero_growth_takes_priority_over_alternate_fields(self):
        for code, primary, alternate, metric in [
            ("600519", "TOTALOPERATEREVETZ", "OI_YOYRATIO_PK", "revenue_yoy_pct"),
            ("00700.HK", "OPERATE_INCOME_YOY", "TOTAL_OPERATE_INCOME_YOY", "revenue_yoy_pct"),
            ("00700.HK", "HOLDER_PROFIT_YOY", "PARENT_NETPROFIT_YOY", "parent_profit_yoy_pct"),
        ]:
            for value, expected in [(0, 0), (None, 8), ("", 8), (-2, -2)]:
                with self.subTest(code=code, field=primary, value=value):
                    row = {"REPORT_DATE": "2025-06-30", "KCFJCXSYJLR": 1,
                           primary: value, alternate: 8}
                    with patch("market_data._request_json", return_value={"result": {"data": [row]}}):
                        metrics = fetch_eastmoney_metrics(code, 2025, "半年度报告")
                    self.assertEqual(getattr(metrics, metric), expected)

    def test_cached_zero_growth_overrides_stale_fallback(self):
        metrics = _metrics_from_cache({"raw": {"TOTALOPERATEREVETZ": 0}, "revenue_yoy_pct": 8})
        self.assertEqual(metrics.revenue_yoy_pct, 0)
