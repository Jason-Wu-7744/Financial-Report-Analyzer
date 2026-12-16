"""Distinguish missing note disclosures from missing statement rows."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from deep_research import cash_bridge_missing_claim_sections


@pytest.fixture
def pages():
    raw = (Path(__file__).parent / "fixtures" / "hsbc_2025h1_cashflow_pdf85.txt").read_text(encoding="utf-8")
    return [SimpleNamespace(page=85, text=raw)]


@pytest.mark.parametrize("text", [
    "经营现金流高于净利润，部分因折旧摊销等非现金费用及营运资本变动，但未取得完整利润到现金调节表。",
    "**完整利润到现金调节表缺失**——影响：无法量化折旧、营运资本等对经营现金流与净利润差额的贡献。",
    "未取得净利润到经营现金流调节表，经营现金流151,265百万元。",
    "未取得经营现金流净额的明细。",
    "未取得期末现金的可用性说明，无法核验受限部分。",
    "期初现金余额已披露，母公司期初现金未提供。",
    "上年同期经营现金流净额缺失。",
    "筹资活动现金流净额见第33页，未见授信额度明细。",
    "本期已给出完整现金桥，但经营现金流量表附注缺失。",
    "| 经营现金流与净利润 | 经营现金流净额151,265百万元 | 模型计算，待人工复核；完整调节表未取得 |",
])
def test_missing_ancillary_evidence_is_not_a_missing_total(pages, text):
    assert cash_bridge_missing_claim_sections({"三": text}, pages) == []


@pytest.mark.parametrize("text", [
    "经营、投资、融资现金净额及期末现金未取得，无法完成现金桥核验。",
    "期末现金及现金等价物余额尚未披露。",
    "未取得本期投资活动产生的现金流量净额。",
    "未提供完整的现金桥。",
    "缺少三类现金流量净额。",
    "融資活動耗用現金淨額未見。",
    "利润到现金调节表缺失，期初现金也有披露，但经营现金流净额未提供。",
    "| 经营现金流净额 | 未提取 |",
    "未取得期初和期末现金。",
    "未提取经营、投资、融资现金流净额。"
])
def test_claim_about_a_supplied_total_still_requires_repair(pages, text):
    assert cash_bridge_missing_claim_sections({"三": text, "七": "明细缺失。"}, pages) == ["三"]
    assert cash_bridge_missing_claim_sections({"三": text}, []) == []
