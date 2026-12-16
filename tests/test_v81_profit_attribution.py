from pathlib import Path
from types import SimpleNamespace

import pytest

import engine
from profit_attribution import profit_attribution_issues, repair_profit_attribution


BAD = ("| 合并净利润与归属 | 46,986,681,449.24元=归母45,402,962,298.10+少数15,583,719,151.14（2025H1） "
       "| [本期PDF第29页]；勾稽等式 | 模型计算，待人工复核 |")
GOOD = BAD.replace("15,583,719", "1,583,719")
PAGE = engine.ExtractedPage(29, "合并利润表\n单位：元\n净利润46,986,681,449.24\n"
                              "归属母公司股东45,402,962,298.10\n少数股东损益1,583,719,151.14")


@pytest.mark.parametrize("line", [
    GOOD,
    "归母45,402,962,298.10+少数股东1,583,719,151.14=46,986,681,449.24元",
    "| 合并净利润=归母+少数 | 46,986,681,449.24 = 45,402,962,298.10 + 1,583,719,151.14 |",
    "合并净利润2亿元=归母1亿元+少数股东10000万元",
    "合并净利润150百万元=归母165+少数股东(-15)",
    "合併淨利潤150＝歸母165＋少數股東(15)",
    "合并净利润10.00亿元=归母8.00亿元+少数股东1.99亿元，尾差0.01亿元，可能为列示舍入。",
    "归母净利润: 100亿元，少数股东权益缺失。",
    "营业收入差额=210-150=61。",
])
def test_attribution_exact_or_explicit_rounding(line):
    assert not profit_attribution_issues(line)


@pytest.mark.parametrize("line", [
    BAD,
    "合并净利润3亿元=归母1亿元+少数股东10000万元",
    "合併淨利潤150＝歸母164＋少數股東(-15)",
    "合并净利润10.00亿元=归母8.00亿元+少数股东1.99亿元，舍入后差额为0。",
    "合并净利润10.00亿元=归母8.00亿元+少数股东1.80亿元，尾差0.20亿元，可能为列示舍入。",
    "合并净利润1美元=归母1美元+少数1港元",
    "合并净利润1亿元=归母1000+少数1万元",
])
def test_attribution_failure_is_retryable(line):
    issue, = profit_attribution_issues(line)
    result = engine._comment_payload(engine.CompanyRow(2, "600519", "测试", {}), Path("memo.md"),
                                     "半年度报告", 2025, "需复核", issue)
    assert result["retryable"] and not result["generation_complete"]


@pytest.mark.parametrize("response", [
    BAD, "", "暂无数据", GOOD.replace("第29页", "第99页"),
    GOOD.replace("1,583,719,151.14", "1,583,719,151.13").replace("45,402,962,298.10", "45,402,962,298.11"),
])
def test_model_cannot_drop_equation_or_invent_balancing_figures(response):
    assert repair_profit_attribution(BAD, [PAGE], [], lambda *_: response) == BAD
    assert repair_profit_attribution(BAD, [], [], lambda *_: GOOD) == BAD


def test_only_affected_line_is_repaired_from_cited_evidence(monkeypatch):
    sections = {n: f"## {n}、{heading}\n\n本期收入及经营变化需要对照会计报表附注进一步查证，模型计算待复核。[本期PDF第29页]"
                for n, heading in zip(engine.DEEP_SECTION_NUMERALS, engine.DEEP_SECTION_TITLES)}
    sections["六"] += "\n\n| 项目 | 金额 | 引用 | 备注 |\n|---|---|---|---|\n" + BAD
    draft = engine._assemble_deep_report("# 报告", sections)
    responses = iter([draft, GOOD])
    calls = []
    def create(**kwargs):
        calls.append(kwargs["messages"][1]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(responses)))],
                               usage=SimpleNamespace(prompt_tokens=20, completion_tokens=10))
    mock = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(engine, "OpenAI", lambda **_: mock)
    report, tin, tout, _ = engine.generate_deep_report_markdown(
        engine.CompanyRow(2, "600519", "测试", {}), [PAGE], engine.KeyFinancialMetrics(), "mock", "mock",
        "https://example.invalid", "半年度报告", 2025, "", [], engine.KeyFinancialMetrics(), "")
    assert report == draft.replace(BAD, GOOD)
    assert PAGE.text in calls[1] and BAD in calls[1]
    assert (len(calls), tin, tout) == (2, 40, 20)
