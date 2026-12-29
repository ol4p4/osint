#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归测试：看板 JSON 不能从 <script> 里逃逸。

外部 RSS 文本如果包含 "</script><script>..."，未转义的 json.dumps 会被浏览器
提前闭合脚本块，导致存储型 XSS。gen_dashboard.safe_json 必须把 "</" 转成 "<\\/"。

用法（项目自带 Python）：
    data/runtime/python/python.exe tools/test_dashboard_escape.py
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = "</script><script>alert(1)</script>"


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        data_dir = root / "data"
        (data_dir / "hypotheses").mkdir(parents=True)

        dashboard = {
            "generated_at": "2026-10-22T00:00:00+08:00",
            "intelligence": [
                {
                    "title": PAYLOAD,
                    "cn_title": PAYLOAD,
                    "cn_summary": PAYLOAD,
                    "source_name": "test-source",
                    "category_cn": "test",
                    "published_at": "2026-10-22T00:00:00Z",
                    "final_score": 0.9,
                }
            ],
            "intel_top": [],
        }
        (data_dir / "dashboard_data.json").write_text(
            json.dumps(dashboard, ensure_ascii=False), encoding="utf-8"
        )

        out = root / "dist" / "index.html"
        out.parent.mkdir(parents=True)
        env = os.environ.copy()
        env["OSINT_ROOT"] = str(root)
        env["OSINT_HTML_OUT"] = str(out)
        env.pop("OSINT_CLOUD", None)

        subprocess.run(
            [sys.executable, str(ROOT / "gen_dashboard.py")],
            cwd=str(ROOT),
            env=env,
            check=True,
        )

        html = out.read_text(encoding="utf-8")
        assert PAYLOAD not in html, "raw </script> payload leaked into HTML"
        assert "<\\/script>" in html, "payload was not escaped with <\\/"

        # 转义后的 JSON 仍必须能被解析，且原始字符串保持不变。
        marker = "var D="
        start = html.index(marker) + len(marker)
        end = html.index(";var DTOP=", start)
        parsed = json.loads(html[start:end])
        assert parsed[0]["title"] == PAYLOAD, "JSON round-trip changed the title"

        print("PASS: dashboard JSON escapes </script> and round-trips")
        return 0


if __name__ == "__main__":
    sys.exit(main())
