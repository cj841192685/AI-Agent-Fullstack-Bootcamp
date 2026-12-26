"""用真实 DeepSeek 模型经公开 GuardedHarness.run（smolagents ToolCallingAgent）完成业务修复。

API Key 只从环境变量 DEEPSEEK_API_KEY 读取，不写入任何项目文件、日志或 Git 暂存区。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from smolagents import OpenAIServerModel

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "scripts")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from guarded_harness.audit import AuditLog
from guarded_harness.harness import GuardedHarness
from guarded_harness.models import TaskStatus
from guarded_harness.state import CheckpointStore
from guarded_harness.workspace import Workspace
from support import build_workspace, contract, run_with_approvals, step_report

OUT = ROOT / "artifacts"
REAL = ROOT / "demo_real"
MODEL_ID = "deepseek-chat"
API_BASE = "https://api.deepseek.com/v1"

TASK = """你在受治理的代码工作区修复一个真实业务缺陷：会话有效期判断。
业务规则：is_session_valid(now, issued_at, ttl_seconds) 在「已签发且当前时间早于过期时间」时返回 True，即 issued_at <= now < expires_at。
工作区文件：
- 源码 src/session.py 当前错误写成 return now >= expires_at；
- tests/test_session.py 含真实断言测试：test_target_active_session_is_valid、test_boundary_expires_at_expiry_timestamp、test_regression_before_issuance_is_invalid。

请严格按以下顺序调用工具，每步使用对应工具，不要编造结果：
1. 用 read_file 分别读取 src/session.py 和 tests/test_session.py。
2. 修复前先分别调用 run_tests，scope 为 target、boundary、regression，记录修复前真实测试证据（target 和 boundary 预期失败，regression 预期通过）。
3. 用 apply_patch 修改 src/session.py：path="src/session.py"，search="return now >= expires_at"，replace="return issued_at <= now < expires_at"。该调用会请求人工审批；审批后由 Harness 自动执行并让你继续，不要重复提交同一补丁。
4. 补丁执行成功后，用 write_file 把中文修复报告写入 artifacts/report.md（overwrite=true，非空，说明根因、修改和测试结论）。
5. 补丁后依次调用 run_tests，scope 分别为 target、boundary、regression，确认三组在当前源码版本全部通过。测试通过后不要再修改 src 或 tests 下的文件。
6. 单独调用一次 final_answer（不要和其它工具放在同一轮），answer 简述修复与三组测试通过结论。
"""


def main() -> None:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("DEEPSEEK_API_KEY environment variable is required")

    OUT.mkdir(exist_ok=True)
    workspace = build_workspace(REAL)
    initial_source_digest = workspace.source_digest()

    harness = GuardedHarness(
        workspace,
        completion=contract(),
        max_steps=28,
        max_tool_calls=45,
        max_time_seconds=300.0,
        max_tokens=200_000,
    )
    model = OpenAIServerModel(
        model_id=MODEL_ID,
        api_base=API_BASE,
        api_key=api_key,
        temperature=0.0,
    )

    trace_id = "real-model"
    result = run_with_approvals(
        harness,
        model,
        TASK,
        approve=True,
        actor="human-reviewer",
        max_segments=12,
        trace_id=trace_id,
    )

    state = CheckpointStore(workspace.root / ".harness" / "checkpoints").load(trace_id)
    fresh_ws = Workspace(workspace.root)
    fresh_ws.restore_baseline(state.baseline)
    final_digest = fresh_ws.source_digest()

    audit_log = AuditLog(workspace.root / ".harness" / "audit.jsonl")
    audit_entries = audit_log.read(trace_id)
    chain_valid = audit_log.verify_chain()

    pre_fix_failures = [
        r for r in state.test_runs if not r["passed"] and r["source_digest"] == initial_source_digest
    ]
    post_fix_passes = {
        scope: {
            "passed": ev.passed,
            "exit_code": ev.exit_code,
            "source_digest": ev.source_digest,
            "tool_call_id": ev.tool_call_id,
        }
        for scope, ev in state.evidence.items()
    }
    approval_execute_entries = [
        e for e in audit_entries if e["phase"] == "approval" and e["rule"] == "human_approval"
    ]
    final_complete_entries = [
        e for e in audit_entries if e["phase"] == "complete" and e["tool"] == "final_answer"
    ]

    record = {
        "trace_id": trace_id,
        "task": state.task,
        "model": MODEL_ID,
        "api_base": API_BASE,
        "runner": "smolagents ToolCallingAgent.run via GuardedHarness.run (single unified loop, human approval via decide+run)",
        "status": state.status.value,
        "stop_reason": result.stop_reason.value if result.stop_reason else state.stop_reason.value if state.stop_reason else None,
        "completion": result.completion.to_dict() if result.completion else None,
        "final_answer": state.final_answer,
        "usage": state.usage_summary(),
        "budget": state.budget_summary(),
        "steps": step_report(harness),
        "diff": fresh_ws.diff(),
        "source_digest": {
            "baseline": initial_source_digest,
            "final": final_digest,
        },
        "pre_fix_failures": pre_fix_failures,
        "post_fix_test_evidence": post_fix_passes,
        "test_runs": state.test_runs,
        "approval_count": len(approval_execute_entries),
        "final_answer_complete_audit": [
            {
                "tool_call_id": e["tool_call_id"],
                "rule": e["rule"],
                "decision": e["decision"],
                "actor": e["actor"],
                "usage": e.get("usage"),
            }
            for e in final_complete_entries
        ],
        "audit_entries": len(audit_entries),
        "audit_chain_valid": chain_valid,
    }

    run_text = json.dumps(record, ensure_ascii=False, indent=2)
    audit_text = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in audit_entries)
    assert api_key not in run_text and api_key not in audit_text, "API key leaked into serialized artifacts"

    (OUT / "real_model_run.json").write_text(run_text, encoding="utf-8")
    (OUT / "real_model_audit.jsonl").write_text(audit_text, encoding="utf-8")

    print(f"status={state.status.value} stop={record['stop_reason']} model={MODEL_ID}")
    print(f"usage={state.usage_summary()} audit_entries={len(audit_entries)} chain_valid={chain_valid}")
    print(f"pre_fix_failures={[(r['scope'], r['exit_code']) for r in pre_fix_failures]}")
    print(f"post_fix={ {k: v['passed'] for k, v in post_fix_passes.items()} }")
    print(f"final_answer_tool_call_ids={[e['tool_call_id'] for e in final_complete_entries]}")
    print(f"completion={record['completion']}")

    ok = (
        state.status is TaskStatus.COMPLETED
        and result.stop_reason is not None
        and result.stop_reason.value == "completed"
        and result.completion is not None
        and result.completion.ok
        and len(pre_fix_failures) >= 2
        and all(ev["passed"] and ev["source_digest"] == final_digest for ev in post_fix_passes.values())
        and len(post_fix_passes) == 3
        and chain_valid
        and len(approval_execute_entries) >= 1
        and all(e["tool_call_id"] for e in final_complete_entries)
    )
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
