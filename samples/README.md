# Sample reports / 样本报告

| Company / 公司 | Period / 报告期 | 中文报告 | English report | Official filing / 公告原文 |
| --- | --- | --- | --- | --- |
| 贵州茅台 · Kweichow Moutai (600519) | 2025 H1 | [中文](a-600519-2025h1-zh.md) | [English](a-600519-2025h1-en.md) | [巨潮资讯 PDF](https://static.cninfo.com.cn/finalpage/2025-08-13/1224462930.PDF) |
| 腾讯控股 · Tencent (00700.HK) | 2025 H1 | [中文](hk-00700-hk-2025h1-zh.md) | [English](hk-00700-hk-2025h1-en.md) | [港交所 PDF](https://www1.hkexnews.hk/listedco/listconews/sehk/2025/0826/2025082600677_c.pdf) |

[Source metadata and validation scope / 来源及验证范围](manifest.json)

## Verify a report / 校验报告文件

Each manifest entry includes the SHA-256 of the published Markdown file with LF line endings. If the app offers two downloads, use the original file for verification. The `-simplified.md` copy matches the Chinese preview.

如果页面提供两个下载选项，请选择“下载原版 MD（用于校验）”。文件名以 `-simplified.md` 结尾的简体版与预览一致。

从仓库根目录运行以下命令可校验全部报告，Windows 检出的 CRLF 换行会先转换为 LF。

```python
from pathlib import Path
import hashlib
import json

samples = Path("samples")
for report in json.loads((samples / "manifest.json").read_text(encoding="utf-8"))["samples"]:
    path = samples / report["path"]
    digest = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    if digest != report["provenance"]["artifact_sha256"]:
        raise SystemExit(f"Checksum mismatch: {path}")
    print(f"OK {path}")
```
