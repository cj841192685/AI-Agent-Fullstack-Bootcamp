"""用真实 DeepSeek 模型完成一次源码修复，生成可复核证据。

API Key 只从环境变量读取，不写入项目文件。
流程：模型触发源码写入 → harness 暂停审批 → 人工批准并执行 → 新 agent 完成报告与测试。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from smolagents import OpenAIServerModel

from guarded_harness.completion import CompletionContract
from guarded_harness.harness import ApprovalRequired, GuardedHarness
from guarded_harness.smolagents_adapter import build_guarded_agent
from support import build_workspace, step_report

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts"
REAL = ROOT / "demo_real"

PHASE1_TASK = (
    "你在受治理的代码工作区中工作。\n"
    "1. 读取 src/app.py 和 tests/test_sample.py；\n"
    "2. 把 src/app.py 中的 value = 1 改为 value = 2；\n"
    "3. 源码修改会触发人工审批，停在审批即可，不要写报告，也不要运行测试。"
)

PHASE2_TASK = (
    "人工已批准并执行了对 src/app.py 的修改。\n"
    "1. 读取 src/app.py 确认 value 的值；\n"
    "2. 把改动说明写入 artifacts/report.md；\n"
    "3. 依次调用 run_tests，scope 分别为 target、boundary、regression；\n"
    "4. 给出最终答案。不要再次修改 src 下的文件。"
)


def main() -> None:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("DEEPSEEK_API_KEY is required")

    OUT.mkdir(exist_ok=True)
    workspace = build_workspace(REAL)
    contract = CompletionContract(
        required_artifacts=("artifacts/report.md",),
        required_test_scopes=("target", "boundary", "regression"),
    )
    harness = GuardedHarness(workspace, completion=contract, max_steps=16, max_tool_calls=24)
    harness.start("修复 value 并验证", trace_id="real-model")
    model = OpenAIServerModel(
        model_id="deepseek-chat",
        api_base="https://api.deepseek.com/v1",
        api_key=api_key,
    )

    phase1_agent = build_guarded_agent(harness, model, max_steps=16)
    try:
        phase1_agent.run(PHASE1_TASK)
        raise SystemExit("model finished phase 1 without requesting approval")
    except ApprovalRequired as exc:
        pending = harness.state.pending_tool_call
        approval_observation = harness.decide(exc.token, approved=True, actor="alice")

    phase1 = {
        "pending_tool_call": pending.to_dict() if pending else None,
        "approval": "approved by alice",
        "executed": approval_observation.ok if approval_observation else None,
        "error": approval_observation.error if approval_observation else "",
        "status_after": harness.state.status.value,
    }

    repairs = 0
    phase2_agent = build_guarded_agent(harness, model, max_steps=16)
    answer = str(phase2_agent.run(PHASE2_TASK))
    while True:
        check = harness.completion.evaluate(harness.state, workspace)
        if check.ok or repairs >= 1:
            break
        repairs += 1
        repair_agent = build_guarded_agent(harness, model, max_steps=16)
        answer = str(repair_agent.run(f"完成判定还缺：{'; '.join(check.missing + check.stale_evidence)}。请补齐后给出最终答案。"))

    result = harness.finish(answer)
    audit_entries = harness.audit.read(result.state.trace_id)
    assert harness.audit.verify_chain()
    record = {
        "trace_id": result.state.trace_id,
        "task": result.state.task,
        "model": "deepseek-chat",
        "phase1": phase1,
        "phase2": {"agent_answer": answer, "repair_rounds": repairs},
        "status": result.state.status.value,
        "stop_reason": result.stop_reason.value if result.stop_reason else None,
        "completion": {
            "ok": result.completion.ok if result.completion else None,
            "missing": result.completion.missing if result.completion else [],
            "stale_evidence": result.completion.stale_evidence if result.completion else [],
            "reason": result.completion.reason if result.completion else "",
        },
        "steps": step_report(harness),
        "diff": workspace.diff(),
        "audit_entries": len(audit_entries),
        "test_evidence": {
            scope: {
                "passed": evidence.passed,
                "exit_code": evidence.exit_code,
                "source_digest": evidence.source_digest,
            }
            for scope, evidence in result.state.evidence.items()
        },
    }
    (OUT / "real_model_run.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUT / "real_model_audit.jsonl").write_text(
        "\n".join(json.dumps(entry, ensure_ascii=False) for entry in audit_entries) + "\n",
        encoding="utf-8",
    )

    print(f"approval={phase1['approval']} executed={phase1['executed']} repairs={repairs}")
    print(f"status={record['status']} stop={record['stop_reason']} audit={record['audit_entries']}")
    print(f"completion={record['completion']['reason']}")
    if not result.completion.ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
