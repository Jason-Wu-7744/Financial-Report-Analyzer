"""Check displayed profit attribution equations without inferring missing amounts."""
from decimal import Decimal
import re
from unicodedata import normalize


_SCALE = {"": 1, "千": 1000, "万": 10_000, "百万": 1_000_000, "亿": 100_000_000}
_VALUE = r"\d+(?:,\d{3})*(?:\.\d+)?"
_LABEL = (r"(?:合并净利[润]?|净利润|归母(?:净利[润]?)?|少数(?:股东(?:损益|权益)?)?|"
          r"非控股(?:权益|股东)?(?:应占)?(?:损益|盈利)?|本公司权益持有人应占盈利)")
_TERM = (rf"(?:{_LABEL})?(?:人民币|美元|港元)?(\([+-]?{_VALUE}\)|[+-]?{_VALUE})"
         r"((?:百万|亿|万|千)?(?:元|美元|港元))?")
_EQUALITY = re.compile(rf"(?<![\d.+*/=\-])(?<!\d,){_TERM}([+=\-]){_TERM}([+=\-]){_TERM}(?![\d.+*/%=\-])")
_ATTRIBUTION = re.compile(r"少数(?:股东)?|非控股|合并净利润(?:与归属|勾稽)|利润归属")
_PREFIX = "利润归属等式未通过核验"


def _equations(line):
    if "=" not in line and "＝" not in line:
        return
    text = re.sub(r"\s+|\*\*", "", normalize("NFKC", line)).replace("−", "-")
    if not re.search(r"少[数數]|非控股|[净淨]利[润潤]|利[润潤][归歸]", text):
        return
    from simplified_chinese import simplify_text
    text = simplify_text(text).replace("合併", "合并")
    if not _ATTRIBUTION.search(text):
        return
    for match in _EQUALITY.finditer(text):
        a, ua, op1, b, ub, op2, c, uc = match.groups()
        if (op1, op2) not in (("+", "="), ("-", "="), ("=", "+"), ("=", "-")):
            continue
        if len(set(re.findall("人民币|美元|港元", match[0]))) > 1:
            yield "币种不一致"
            continue
        units = {u for u in (ua, ub, uc) if u}
        if len(units) > 1 and not all((ua, ub, uc)):
            yield "混合单位下有金额未标明单位"
            continue
        amounts = []
        resolution = Decimal(0)
        for value, unit in ((a, ua), (b, ub), (c, uc)):
            unit = unit or next(iter(units), "元")
            scale = _SCALE[re.sub("(?:美|港)?元$", "", unit)]
            amount = Decimal(value.strip("()").replace(",", ""))
            amounts.append((-abs(amount) if value.startswith("(") else amount) * scale)
            resolution += Decimal(1).scaleb(amount.as_tuple().exponent) * scale
        x, y, z = amounts
        if op1 == "=":
            left, right = x, y + z if op2 == "+" else y - z
        else:
            left, right = x + y if op1 == "+" else x - y, z
        gap = abs(left - right)
        rounding = re.search(r"舍入|尾差|四舍五入|取整", text)
        zero_claim = re.search(r"(?:差[额异]|尾差)(?:为|是|:)?(?:零|0(?:\.0+)?(?![.\d]))|无尾差|勾稽一致", text)
        if gap and not (rounding and not zero_claim and gap <= resolution / 2):
            yield f"同单位下左侧{left}，右侧{right}，相差{gap}"
        else:
            yield ""


def profit_attribution_issues(markdown):
    return [f"{_PREFIX}：{issue}" for line in markdown.splitlines() for issue in _equations(line) if issue]


def _figures(text):
    return {Decimal(v.replace(",", "")) for v in re.findall(_VALUE, text)}


def repair_profit_attribution(markdown, current_pages, prior_pages, complete):
    """One attempt per affected line, only with cited evidence. Never edit numbers by code."""
    lines = markdown.splitlines()
    budget = 2
    for index, line in enumerate(lines):
        if not budget:
            break
        checks = list(_equations(line))
        if not any(checks):
            continue
        refs = re.findall(r"(本期|上期)PDF第(\d+)页", line)
        source = "\n".join(f"【{period}PDF第{page.page}页】\n{page.text}" for period, pages in
                           (("本期", current_pages), ("上期", prior_pages)) for page in pages
                           if (period, str(page.page)) in refs)[:18000]
        if not source:
            continue
        prompt = (
            "仅重写下方有误的原稿一行。核对同一期、同币种、同单位的合并净利润、归母净利润和少数股东损益，"
            "按原文重读金额并重新加总。逐项给出原表数值及等式，不能倒算补数或改原数凑平。"
            "如有列示舍入，请披露实际差额及原因。保留原有列数、格式、页码引用和其他事实，"
            "不要写标题、解释或代码块，无法确认则原样返回。\n核验问题：" + "；".join(checks)
            + "\n原稿：" + line + "\n财报原文：\n" + source
        )
        budget -= 1
        try:
            corrected = complete(prompt, 900).strip()
        except Exception:
            continue
        # A repair cannot pass by dropping the equation or inventing a balancing figure.
        if (len(corrected.splitlines()) == 1 and corrected.count("|") == line.count("|")
                and re.findall(r"(本期|上期)PDF第(\d+)页", corrected) == refs
                and list(_equations(corrected)) == [""] * len(checks)
                and _figures(corrected) <= _figures(source) | _figures(line)):
            lines[index] = corrected
    return "\n".join(lines)
