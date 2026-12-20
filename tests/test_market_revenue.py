import unittest
from unittest.mock import patch

from market_data import _metrics_from_cache, fetch_eastmoney_metrics


class MarketRevenueTests(unittest.TestCase):
    def fetch(self, code, row):
        row = {"REPORT_DATE": "2025-12-31", **row}
        with patch("market_data._request_json", return_value={"result": {"data": [row]}}):
            return fetch_eastmoney_metrics(code, 2025, "年度报告")

    def test_only_missing_revenue_uses_alternate(self):
        for primary, alternate, expected in [
            (0, 100_000_000, (0, None, 0)),
            (0, None, (0, None, 0)),
            (None, 0, (0, None, 0)),
            (None, 100_000_000, (1, 12, 0.5)),
            ("", 100_000_000, (1, 12, 0.5)),
            (100_000_000, 0, (1, 12, 0.5)),
        ]:
            for code, row in [
                ("600519", {
                    "TOTALOPERATEREVE": primary, "OPERATE_INCOME_PK": alternate,
                    "PARENTNETPROFIT": 12_000_000, "TOTAL_ASSETS_PK": 200_000_000, "KCFJCXSYJLR": 1,
                }),
                ("00700.HK", {
                    "OPERATE_INCOME": primary, "TOTAL_OPERATE_INCOME": alternate,
                    "HOLDER_PROFIT": 12_000_000, "TOTAL_ASSETS": 200_000_000,
                }),
            ]:
                with self.subTest(code=code, primary=primary, alternate=alternate):
                    metrics = self.fetch(code, row)
                    self.assertEqual((metrics.revenue_billion, metrics.npm_pct, metrics.asset_turnover), expected)

    def test_zero_revenue_repairs_stale_cache_and_respects_reported_ratios(self):
        for code, row, margin, turnover in [
            ("600519", {"TOTALOPERATEREVE": 0, "TOTAL_ASSETS_PK": 200_000_000}, None, 0),
            ("00700.HK", {
                "OPERATE_INCOME": 0, "TOTAL_OPERATE_INCOME": 100_000_000, "TOTAL_ASSETS": 200_000_000,
            }, None, 0),
            ("00700.HK", {"OPERATE_INCOME": None, "TOTAL_OPERATE_INCOME": 0, "TOTAL_ASSETS": 10}, None, 0),
            ("600519", {"TOTALOPERATEREVE": 0, "XSJLL": 3.5, "TOAZZL": 0.25}, 3.5, 0.25),
            ("00700.HK", {"OPERATE_INCOME": 0, "NET_PROFIT_RATIO": 3.5, "TOTAL_ASSETS": 0}, 3.5, None),
        ]:
            with self.subTest(code=code, row=row):
                fresh = self.fetch(code, {"KCFJCXSYJLR": 1, **row})
                cached = _metrics_from_cache({
                    "raw": row, "revenue_billion": 1, "npm_pct": 12, "asset_turnover": 0.5,
                })
                for metrics in (fresh, cached):
                    self.assertEqual(metrics.revenue_billion, 0)
                    self.assertEqual(metrics.npm_pct, margin)
                    self.assertEqual(metrics.asset_turnover, turnover)
