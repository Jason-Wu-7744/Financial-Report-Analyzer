"""Simplified Chinese presentation copies, after the original filing checks."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


SUMMARY_FIELDS = ('headline', 'driver', 'business', 'summary', 'substance',
                  'screening_note', 'message', 'note')
_VERBATIM = {'evidence_quote', 'evidence_quotes', 'numerator_quote', 'denominator_quote',
             'source_url', 'url', 'source_ids', 'id', 'ticker'}
_LINK = re.compile(r'(\]\([^\n)]*\)|https?://[^\s<>\]）。，；！？]+)', re.I)


@lru_cache(maxsize=1)
def _converter():
    from opencc import OpenCC
    # hk2s can also replace simplified characters with variants, e.g. 抬 → 擡.
    return OpenCC('t2s')


def simplify_text(text: str) -> str:
    """Leave URL targets intact, including non-ASCII paths and query strings."""
    if not text or text.isascii():
        return text
    parts = _LINK.split(text)
    parts[::2] = map(_converter().convert, parts[::2])
    return ''.join(parts)


def simplify_summary(result: dict) -> dict:
    # Keep the issuer identity, PDF path and enum values for lookup and retries.
    return {key: simplify_text(value) if key in SUMMARY_FIELDS and isinstance(value, str) else value
            for key, value in result.items()}


def _simplify_json(value):
    if isinstance(value, dict):
        return {key: item if key in _VERBATIM else _simplify_json(item)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_simplify_json(item) for item in value]
    return simplify_text(value) if isinstance(value, str) else value


def _simplify_docx(raw: bytes) -> bytes:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    document = Document(BytesIO(raw))
    parts = [document.part] + [rel.target_part for rel in document.part.rels.values()
                              if not rel.is_external and rel.reltype in (RT.HEADER, RT.FOOTER)]
    # Edit text only, preserving individual runs, tables and hyperlink targets.
    for part in parts:
        for node in part.element.iter(qn('w:t')):
            if node.text:
                node.text = simplify_text(node.text)
    for field in ('title', 'subject', 'comments', 'keywords'):
        value = getattr(document.core_properties, field)
        if value:
            setattr(document.core_properties, field, simplify_text(value))
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def simplified_artifact(path: Path) -> Path:
    """Cache display copies beside each user's report, never overwrite a source."""
    suffix = path.suffix.lower()
    if suffix not in {'.md', '.txt', '.json', '.docx'} or path.parent.parent.name == '.simplified':
        return path
    raw = path.read_bytes()
    digest = sha256(b't2s-1\0' + raw).hexdigest()[:20]
    # Use the same physical volume for both sides of an atomic replace,
    # including Windows workspaces mounted through a directory junction.
    target = path.parent.resolve() / '.simplified' / digest / simplify_text(path.name)
    if target.is_file():
        return target
    if suffix == '.docx':
        converted = _simplify_docx(raw)
    elif suffix == '.json':
        data = _simplify_json(json.loads(raw))
        converted = json.dumps(data, ensure_ascii=False, indent=2).encode('utf-8')
    else:
        converted = simplify_text(raw.decode('utf-8-sig')).encode('utf-8')
    if converted == raw and target.name == path.name:
        return path
    target.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        stream.write(converted)
    temporary = Path(stream.name)
    try:
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target
