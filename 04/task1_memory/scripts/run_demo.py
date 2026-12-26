"""作业四第一题端到端验证：写入、跨会话查询读取、迁移后更新、删除。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT.parent
PI = ROOT / "pi"
WS = ROOT / "workspace"
INITIAL = ROOT / "initial_workspace"
MEMORY = ROOT / "memory"
OUT = HW / "artifacts" / "task1"
CFG = PI / "config" / "platform.yaml"
sys.path.insert(0, str(HW / "scripts"))
from render_terminal import render_terminal  # noqa: E402


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command: list[str], cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, env=env, text=True, capture_output=True, timeout=120)


def run_tool(mode: str, name: str, args: dict) -> dict:
    node = os.environ.get("NODE_BIN", "node")
    command = [
        node,
        "--import",
        "tsx",
        str(PI / "scripts" / "run_tool.ts"),
        str(CFG),
        str(WS),
        mode,
        name,
        json.dumps(args, ensure_ascii=False),
    ]
    proc = run(command, cwd=PI)
    if proc.returncode != 0:
        raise RuntimeError(f"{name} failed: {proc.stderr}\n{proc.stdout}")
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    result = json.loads(lines[-1])
    if not result["ok"]:
        raise RuntimeError(f"{name} not ok: {result}")
    result["_args"] = args
    return result


def run_pytest(relative_test: str) -> tuple[int, str]:
    command = f"source .venv/bin/activate && python -m pytest {relative_test} -q"
    proc = run(["bash", "-c", command], cwd=WS)
    return proc.returncode, proc.stdout + proc.stderr


def fact_args(test_rel: str, test_code: int, test_output: str, previous: str | None = None) -> dict:
    sources = [test_rel, "docs/testing-guide.md"]
    body_lines = [
        f"## 当前测试入口\n- 测试文件：`{test_rel}`",
        f"- 运行命令：`python -m pytest {test_rel} -q`",
        "- 适用项目：`login_demo`",
        "\n## 来源文件与 SHA-256",
    ]
    for source in sources:
        body_lines.append(f"- `{source}` sha256={sha(WS / source)}")
    if previous:
        body_lines += ["\n## 历史变更", f"- 原路径 `{previous}` 已迁移到 `{test_rel}`，旧路径不再作为当前入口。"]
    body_lines += [
        "\n## 实测结果",
        f"- 命令：`python -m pytest {test_rel} -q`（exit={test_code}）",
        "```text",
        test_output.strip(),
        "```",
    ]
    return {
        "id": "concepts/login-test-entry",
        "type": "Project Fact",
        "title": "login_demo 会话测试入口",
        "description": f"当前会话测试位于 {test_rel}，按 python -m pytest 运行",
        "tags": ["session", "pytest", "login_demo"],
        "project": "login_demo",
        "sources": sources,
        "body": "\n".join(body_lines),
        "status": "stable",
    }


def main() -> None:
    if WS.exists():
        shutil.rmtree(WS)
    shutil.copytree(INITIAL, WS)
    venv_root = Path(sys.prefix)
    assert (venv_root / "bin" / "activate").exists(), venv_root
    os.symlink(venv_root, WS / ".venv")
    for target in (MEMORY, OUT):
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
    for db_file in (PI / "data").glob("platform.db*"):
        db_file.unlink()

    initial_code, initial_out = run_pytest("tests/test_session.py")
    assert initial_code == 0, initial_out
    step1_saved = run_tool("auto-approve", "memory_remember", fact_args("tests/test_session.py", initial_code, initial_out))
    saved1 = json.loads(step1_saved["content"])
    concept_path = Path(saved1["path"])
    assert saved1["created"] is True and concept_path.exists()
    index_before = (MEMORY / "index.md").read_text(encoding="utf-8")
    assert "concepts/login-test-entry" in index_before

    render_terminal(
        OUT / "01_建库结果.png",
        "作业四 第一题 · 1. 写入持久化存储（建库结果）",
        "\n".join([
            "$ 读取测试文件与测试说明并计算 SHA-256",
            f"tests/test_session.py  sha256={sha(WS / 'tests/test_session.py')[:16]}…",
            f"docs/testing-guide.md sha256={sha(WS / 'docs/testing-guide.md')[:16]}…",
            "$ source .venv/bin/activate && python -m pytest tests/test_session.py -q",
            initial_out.strip(),
            "$ memory_remember（risk=write，经 ToolRuntime 审批）",
            f"approval_id = {step1_saved['approvalId']}",
            f"created = {saved1['created']} · id = {saved1['id']}",
            f"实际保存路径 = {concept_path}",
            f"index.md 已同步 = {'concepts/login-test-entry' in index_before} · log.md 已写入 Creation",
        ]),
    )

    # 新 Node 进程模拟关闭会话后的全新会话。
    search = run_tool("invoke", "memory_recall", {"query": "测试入口", "project": "login_demo"})
    found = json.loads(search["content"])
    other_project = run_tool("invoke", "memory_recall", {"query": "测试入口", "project": "pay_demo"})
    other_found = json.loads(other_project["content"])
    recalled = run_tool("invoke", "memory_recall", {"id": found["items"][0]["id"]})
    full1 = json.loads(recalled["content"])
    assert found["count"] == 1 and other_found["count"] == 0
    current_test = WS / "tests" / "test_session.py"
    initial_file_exists = current_test.exists()
    assert initial_file_exists and "tests/test_session.py" in full1["body"]
    assert sha(current_test) in full1["body"]

    run_tool("auto-approve", "memory_remember", {
        "id": "concepts/temp-debug-note",
        "type": "Debug Note",
        "project": "login_demo",
        "title": "临时调试便签",
        "body": "仅用于验证删除动作，可随时删除。",
        "status": "draft",
    })

    render_terminal(
        OUT / "02_查询对比与回答.png",
        "作业四 第一题 · 2. 全新会话查找、读取并核对",
        "\n".join([
            "$ 关闭会话后，在新 Node 进程调用 memory_recall",
            '$ memory_recall {"query":"测试入口","project":"login_demo"}',
            json.dumps(found, ensure_ascii=False, indent=2),
            '$ memory_recall {"query":"测试入口","project":"pay_demo"}（对比其他项目）',
            f"count = {other_found['count']}",
            "$ memory_recall {\"id\":\"concepts/login-test-entry\"}（读取全文）",
            f"记忆返回测试路径 = tests/test_session.py · 实际文件存在 = {current_test.exists()}",
            f"记忆哈希与当前文件一致 = {sha(current_test) in full1['body']} · 来源 = {full1['sources']}",
            "回答：会话测试入口是 tests/test_session.py，命令为 python -m pytest tests/test_session.py -q。",
        ]),
    )

    # 项目迁移：移动测试文件，同步测试说明与 FAQ，再跑新命令。
    new_test = WS / "tests" / "auth" / "test_session.py"
    new_test.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(current_test), str(new_test))
    for doc_name in ("docs/testing-guide.md", "docs/faq.md"):
        doc_path = WS / doc_name
        doc_path.write_text(doc_path.read_text(encoding="utf-8").replace("tests/test_session.py", "tests/auth/test_session.py"), encoding="utf-8")
    new_code, new_out = run_pytest("tests/auth/test_session.py")
    assert new_code == 0, new_out

    step3_update = run_tool("auto-approve", "memory_remember", fact_args("tests/auth/test_session.py", new_code, new_out, "tests/test_session.py"))
    saved3 = json.loads(step3_update["content"])
    assert saved3["created"] is False and saved3["path"] == saved1["path"]

    after = json.loads(run_tool("invoke", "memory_recall", {"id": "concepts/login-test-entry"})["content"])
    assert "tests/auth/test_session.py" in after["sources"] and "tests/test_session.py" not in after["sources"]
    assert sha(new_test) in after["body"] and not current_test.exists() and new_test.exists()

    del1 = run_tool("auto-approve", "memory_forget", {"id": "concepts/temp-debug-note"})
    del2 = run_tool("auto-approve", "memory_forget", {"id": "concepts/temp-debug-note"})
    del1_json, del2_json = json.loads(del1["content"]), json.loads(del2["content"])
    assert del1_json["deleted"] is True and del2_json["deleted"] is False
    assert not (MEMORY / "concepts" / "temp-debug-note.md").exists()
    assert (MEMORY / "concepts" / "login-test-entry.md").exists()
    log_text = (MEMORY / "log.md").read_text(encoding="utf-8")
    assert all(tag in log_text for tag in ("**Creation**", "**Update**", "**Deletion**"))

    render_terminal(
        OUT / "03_更新后的回答.png",
        "作业四 第一题 · 3. 迁移后更新旧记录与删除验证",
        "\n".join([
            "$ mv tests/test_session.py tests/auth/test_session.py && 同步 docs/testing-guide.md",
            "$ source .venv/bin/activate && python -m pytest tests/auth/test_session.py -q",
            new_out.strip(),
            "$ memory_remember id=concepts/login-test-entry（更新同一概念）",
            f"created = {saved3['created']}（false 表示更新） · 路径不变 = {saved3['path']}",
            "$ 新会话 memory_recall id=concepts/login-test-entry",
            f"回答：会话测试已迁移到 tests/auth/test_session.py，运行 python -m pytest tests/auth/test_session.py -q。",
            f"当前文件存在 = {new_test.exists()} · 旧路径已不存在 = {not current_test.exists()} · 新哈希已写入 = {sha(new_test) in after['body']}",
            "$ memory_forget id=concepts/temp-debug-note（验证第四个动作：删除）",
            f"第一次删除 deleted={del1_json['deleted']} · 重复删除 deleted={del2_json['deleted']} · 主记录仍在={ (MEMORY / 'concepts/login-test-entry.md').exists() }",
            f"log.md 同时包含 Creation / Update / Deletion 记录 = {all(tag in log_text for tag in ('**Creation**', '**Update**', '**Deletion**'))}",
        ]),
    )

    summary = {
        "initial_test": {"command": "python -m pytest tests/test_session.py -q", "exit_code": initial_code, "output": initial_out},
        "write": saved1,
        "new_session_query": {"login_demo_count": found["count"], "other_project_count": other_found["count"], "path": full1["path"], "file_exists": initial_file_exists},
        "migration": {
            "test_path": "tests/auth/test_session.py",
            "old_test_exists": current_test.exists(),
            "new_test_exists": new_test.exists(),
            "command": "python -m pytest tests/auth/test_session.py -q",
            "exit_code": new_code,
            "output": new_out,
        },
        "update": saved3,
        "after_update": {"sources": after["sources"], "path": after["path"]},
        "delete": {"first": del1_json, "second": del2_json, "main_record_exists": (MEMORY / "concepts/login-test-entry.md").exists()},
        "screenshots": [
            "artifacts/task1/01_建库结果.png",
            "artifacts/task1/02_查询对比与回答.png",
            "artifacts/task1/03_更新后的回答.png",
        ],
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("task1 demo OK")
    print(f"concept path: {saved1['path']}")


if __name__ == "__main__":
    main()
