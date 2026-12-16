"""Source availability is independent of generation and presentation language."""
from __future__ import annotations


def source_unavailable(item: dict) -> bool:
    canonical = item.get('canonical_result') or item
    return bool(canonical.get('source_unavailable') or (
        not canonical.get('matched_pdf') and not canonical.get('matched_pdf_path')
        and canonical.get('headline') in {'未匹配到全文', 'Report PDF not found'}))


def summary_eligible(item: dict) -> bool:
    """Apply the same rules to new cards, saved cards and queued jobs."""
    if not item or source_unavailable(item):
        return False
    for record in (item, item.get('canonical_result') or {}):
        if any(record.get(flag) for flag in ('retryable', 'translation_failed', 'model_skipped', 'test_mode', 'source_mismatch')):
            return False
        if record.get('status') in {'失败', 'failed', 'Failed'} or record.get('headline') == '提炼失败':
            return False
        if str(record.get('message') or '').startswith(('测试模式', '未填写 API Key', 'DEMO ONLY:', 'Test mode')):
            return False
    return True


def source_failure_message(item: dict, *, is_english: bool) -> str:
    canonical = item.get('canonical_result') or item
    if canonical.get('source_mismatch'):
        if is_english:
            return ("The PDF could not be verified against the selected issuer, reporting period and report type. "
                    "Analysis has not run. Check the selection or upload the matching full filing.")
        return f"PDF 未通过来源核验，尚未运行摘要分析。{canonical.get('message') or ''} 请核对公司和报告期，或上传匹配的正式全文。"
    if not is_english:
        reason = canonical.get('message') or canonical.get('summary') or '没有找到 PDF 文件'
        return f"未取得正式财报全文，尚未运行摘要分析。{reason} 请核对报告期年份/类型，或稍后重试、上传原版 PDF。"
    period = {'一季度报告': 'First Quarter Report', '半年度报告': 'Interim Report',
              '三季度报告': 'Third Quarter Report', '年度报告': 'Annual Report'}.get(canonical.get('report_type'), 'report')
    year = canonical.get('report_year')
    report = f"{year} {period}" if year else period
    stock_code = canonical.get('stock_code')
    issuer = f" for {stock_code}" if stock_code else ""
    return (f"The official {report} PDF is unavailable{issuer}. Summary analysis has not run. Check the reporting year/type, "
            "retry the source, or upload the original PDF. An older period is never substituted automatically.")


def localize_source_failure(item: dict) -> dict:
    """Source failures must remain actionable even when translation is offline."""
    result = dict(item)
    mismatch = (item.get('canonical_result') or item).get('source_mismatch')
    result.update(headline='Report PDF verification failed' if mismatch else 'Report PDF not found', driver='Summary analysis has not run',
                  business='', summary=source_failure_message(item, is_english=True),
                  substance='No analysis without a verified full filing.',
                  screening_note='Risk screening requires a verified full filing.',
                  message=source_failure_message(item, is_english=True), selected=False,
                  language='en', canonical_result=dict(item.get('canonical_result') or item))
    return result


def download_failure_for(records, stock_code: str) -> str:
    return '; '.join(str(record.message) for record in records
                     if str(record.stock_code) == str(stock_code) and not record.pdf_path)
