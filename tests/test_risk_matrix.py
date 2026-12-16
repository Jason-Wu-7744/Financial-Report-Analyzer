"""Regressions for the A/H bilingual interim-report review."""
import pytest

import screening_engine as risk


def q3(quote):
    return dict(id="Q3", evidence_state="不适用", finding="分母无效", basis="S1 财务摘要",
                source_ids=["S1"], evidence_quote=quote)


def normalize(row):
    report = risk.normalize_report({"checks": [row], "sources": [
        {"id": "S1", "title": "中报", "url": "https://example.org/report.pdf"}]},
        company_name="测试", stock_code="600519", industry="工业", screening_date="2026-12-16")
    return next(c for c in report["checks"] if c["id"] == row["id"])


@pytest.mark.parametrize("quote", [
    "", "期內盈利 105,769 91,017", "2025年上半年归母净利润为45,402,962,298.10元",
    "近三年累计合并净利润为0.01万元", "三年累计净利润≤0时为不适用",
    "近三年累计归母净利润为-10万元", "当年合并净利润为-300万元",
])
def test_single_period_or_missing_evidence_not_an_exemption(quote):
    row = q3(quote)
    row["finding"] = "累计净利润为正，分母未失效，但未提供近3年累计现金流量。"
    for result in (risk.validate_check_evidence(row, quote), normalize(row)):
        assert result["evidence_state"] == "证据不足"
        assert "分母未失效" not in result["finding"]


@pytest.mark.parametrize("quote", ["近三年累计合并净利润为-100,000元", "近3年累計淨利潤：0.00元", "近三年累计净利润为零"])
def test_direct_nonpositive_denominator_requires_traceable_period_and_amount(quote):
    checked = risk.validate_check_evidence(q3(quote), "合并报表\n" + quote)
    assert normalize(checked)["evidence_state"] == "不适用"
    assert risk.validate_check_evidence(q3(quote), "其他材料")["evidence_state"] == "证据不足"


def test_truncated_zero_does_not_prove_nonpositive_denominator():
    quote = "三年累计净利润为0"
    assert risk.validate_check_evidence(q3(quote), quote + ".3万元")["evidence_state"] == "证据不足"


def test_retains_late_consolidated_statement_rows_with_page_provenance():
    rows = {24: "合并资产负债表\n单位：元\n应收账款 5 37,961,242.39 18,974,192.75\n资产总计 292,257,789,095.51",
            25: "负债合计\n43,122,000,000.00\n母公司资产负债表\n负债合计 999,999",
            28: "合并利润表\n其中：营业收入 89,389,354,416.84 81,930,977,667.75",
            33: "綜合財務狀況表\n資產總額 2,013,310 1,780,995\n應收賬款 23 51,315 48,203",
            34: "負債總額 810,461 727,099", 36: "綜合收益表\n收入 364,526 320,618"}
    text = "\n\n".join(f"===== PDF第{n}页 =====\n" + ("业务回顾\n" * 900 if n < 24 else "") + rows.get(n, "")
                         for n in [*range(1, 13), *rows])
    digest = risk.risk_prompt_evidence(text)
    assert len(digest) <= 32000
    for n, page in rows.items():
        assert f"===== PDF第{n}页 =====" in digest
        for line in page.split("母公司")[0].splitlines():
            if any(x.isdigit() for x in line):
                assert line in digest
    assert "999,999" not in digest.split("[材料为")[0]
    assert risk.risk_prompt_evidence(rows[25]) == rows[25]


def test_q5_uses_only_direct_structured_proof_and_unrounded_threshold():
    row = dict(id="Q5", evidence_state="已核验未触发", finding="应收账款/营收低于40%，未取得账龄。",
               basis="本期应收与收入", source_ids=["S1"], proof_type="and_condition_disproved",
               disproven_condition="应收账款/营收>40%")
    numerator = "应收账款 5 37,961,242.39 18,974,192.75"
    denominator = "营业收入 89,389,354,416.84 81,930,977,667.75"
    text = numerator + "\n" + denominator
    assert risk.validate_check_evidence(row, text)["evidence_state"] == "证据不足"
    row["disproof"] = dict(numerator=37961242.39, denominator=89389354416.84, ratio_pct=0.04,
                            threshold_pct=40, period="2025H1", unit="元",
                            numerator_quote=numerator, denominator_quote=denominator)
    assert normalize(risk.validate_check_evidence(row, text))["evidence_state"] == "已核验未触发"
    assert risk.validate_check_evidence(row, numerator)["evidence_state"] == "证据不足"
    row["disproof"].update(numerator=40001, denominator=100000, ratio_pct=40,
                           numerator_quote="应收账款 40,001", denominator_quote="营业收入 100,000")
    assert risk.validate_check_evidence(row, "应收账款 40,001\n营业收入 100,000")["evidence_state"] == "证据不足"
