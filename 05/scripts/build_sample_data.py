#!/usr/bin/env python3
"""把 examples/ 下的示例轨迹打包为 js/sample-data.js，保证 file:// 直接双击打开无需 fetch。"""

from __future__ import annotations

import json
from pathlib import Path


EXAMPLE_FILES = [
    ("sample", "离线多轮智能体（3 轮 · 子代理 · 失败重试）", "sample_trace.json"),
    ("real_model", "真实 DeepSeek 代码修复（1 轮 · 11 步 · 审批与失败测试）", "real_model_trace.json"),
    ("demo_audit", "门禁审计演示（1 轮 · 越权拦截 · 跨进程审批恢复）", "demo_audit_trace.json"),
]


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    payload = []
    for key, label, filename in EXAMPLE_FILES:
        data = json.loads((root / "examples" / filename).read_text(encoding="utf-8"))
        payload.append({"key": key, "label": label, "file": f"examples/{filename}", "trace": data})
    out = root / "js" / "sample-data.js"
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    content = (
        "/* 本文件由 scripts/build_sample_data.py 自动生成，内嵌示例数据与 examples/*.json 一致。 */\n"
        "(function (root) {\n"
        "    var traces = " + body + ";\n"
        "    root.EMBEDDED_TRACES = traces;\n"
        "    if (typeof module === \"object\" && module.exports) {\n"
        "        module.exports = traces;\n"
        "    }\n"
        "}(typeof self !== \"undefined\" ? self : this));\n"
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    print(f"已生成 {out}（{len(payload)} 份内嵌示例）")


if __name__ == "__main__":
    main()
