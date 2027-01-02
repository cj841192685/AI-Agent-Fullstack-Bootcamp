#!/usr/bin/env python3
"""把 Guarded Harness（作业三）的 JSONL 审计日志转换为对话轨迹 JSON，保留真实毫秒级时间戳。"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any
from enum import Enum


class CallType(str, Enum):
    MODEL = "model"
    TOOL = "tool"
    SUBAGENT = "subagent"
    APPROVAL = "approval"
    OTHER = "other"


class CallStatus(str, Enum):
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    PENDING = "pending"


class AuditPhase(str, Enum):
    START = "start"
    GATE = "gate"
    INTENT = "intent"
    EXECUTE = "execute"
    MODEL = "model"
    APPROVAL = "approval"
    RECOVERY = "recovery"
    COMPLETE = "complete"
    STOP = "stop"


class AuditDecision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    ERROR = "error"
    PENDING = "pending"
    APPROVED = "approved"
    COMPLETED = "completed"


TOOL_GROUP_PHASES = {AuditPhase.GATE, AuditPhase.INTENT, AuditPhase.APPROVAL, AuditPhase.EXECUTE, AuditPhase.COMPLETE}


def iso_from_epoch(epoch_seconds: float) -> str:
    return dt.datetime.fromtimestamp(epoch_seconds, tz=dt.timezone.utc).astimezone().isoformat(timespec="milliseconds")


def short_json(value: Any, limit: int = 56) -> str:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def result_snippet(tool_name: str, text: str, limit: int = 64) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    chosen = ""
    if tool_name == "run_tests":
        for line in reversed(lines):
            if re.search(r"\d+\s+(passed|failed)|\bOK\b", line):
                chosen = line
                break
    if not chosen and lines:
        chosen = lines[0]
    return chosen if len(chosen) <= limit else chosen[: limit - 1] + "…"


def load_audit(path: Path, trace_id: str | None = None) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if trace_id is not None:
        rows = [r for r in rows if r.get("trace_id") == trace_id]
    rows.sort(key=lambda r: float(r["ts"]))
    if not rows:
        raise ValueError(f"审计日志为空：{path}")
    return rows


def load_json_optional(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def convert_audit(
    rows: list[dict[str, Any]],
    run_summary: dict[str, Any] | None = None,
    checkpoint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    run_summary = run_summary or {}
    state = (checkpoint or {}).get("state", checkpoint or {})
    t0 = float(next((r["ts"] for r in rows if r.get("phase") == AuditPhase.START.value), rows[0]["ts"]))

    model_rows = [(idx, r) for idx, r in enumerate(rows) if r.get("phase") == AuditPhase.MODEL.value]
    step_of_model_row: dict[int, int] = {}
    for order, (idx, r) in enumerate(model_rows, start=1):
        step_of_model_row[idx] = int(r.get("step_index") or order)

    groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    group_order: list[str] = []
    recoveries: dict[str, list[float]] = {}
    for idx, row in enumerate(rows):
        tid = row.get("tool_call_id") or ""
        if not tid:
            continue
        phase = row.get("phase")
        if phase in TOOL_GROUP_PHASES:
            if tid not in groups:
                groups[tid] = []
                group_order.append(tid)
            groups[tid].append((idx, row))
        elif phase == AuditPhase.RECOVERY.value:
            recoveries.setdefault(tid, []).append(float(row["ts"]))

    def next_row_ts(after_idx: int) -> float:
        for nxt in range(after_idx + 1, len(rows)):
            return float(rows[nxt]["ts"])
        return float(rows[after_idx]["ts"])

    step_for_tool: dict[str, int] = {}
    model_steps_sorted = [step_of_model_row[idx] for idx, _ in model_rows]
    for tid in group_order:
        first_idx = groups[tid][0][0]
        assigned = None
        for m_idx, _ in model_rows:
            if m_idx >= first_idx:
                assigned = step_of_model_row[m_idx]
                break
        if assigned is None:
            assigned = (max(model_steps_sorted) + 1) if model_steps_sorted else 1
        step_for_tool[tid] = assigned

    model_event_id = {step_of_model_row[idx]: f"model-step-{step_of_model_row[idx]}" for idx, _ in model_rows}
    tc_args_by_id: dict[str, Any] = {}
    model_output_by_step: dict[int, str] = {}
    for item in state.get("model_history", []):
        step_no = item.get("step_number")
        if isinstance(step_no, int):
            model_output_by_step[step_no] = item.get("model_output") or ""
        for tc in item.get("tool_calls", []):
            if tc.get("id"):
                tc_args_by_id[tc["id"]] = tc.get("arguments") or {}

    tests_by_id: dict[str, dict[str, Any]] = {}
    for tr in run_summary.get("test_runs", []):
        tid = tr.get("tool_call_id")
        if tid and tid not in tests_by_id:
            tests_by_id[tid] = tr
    steps_by_id = {s["tool_call_id"]: s for s in run_summary.get("steps", []) if s.get("tool_call_id")}

    tool_events: dict[str, dict[str, Any]] = {}
    tool_child_events: dict[str, list[dict[str, Any]]] = {}
    tool_bounds: dict[str, tuple[float, float]] = {}

    for tid in group_order:
        entries = groups[tid]
        last_idx = entries[-1][0]
        tool_name = entries[0][1].get("tool") or "tool"
        gate_rows = [r for _, r in entries if r.get("phase") == AuditPhase.GATE.value]
        exec_rows = [r for _, r in entries if r.get("phase") == AuditPhase.EXECUTE.value]
        complete_rows = [r for _, r in entries if r.get("phase") == AuditPhase.COMPLETE.value]
        pending_rows = [r for _, r in entries if r.get("phase") == AuditPhase.APPROVAL.value and r.get("decision") == AuditDecision.PENDING.value]
        approved_rows = [r for _, r in entries if r.get("phase") == AuditPhase.APPROVAL.value and r.get("decision") == AuditDecision.APPROVED.value]
        deny_rows = [r for _, r in entries if r.get("phase") == AuditPhase.GATE.value and r.get("decision") == AuditDecision.DENY.value]

        start_ts = float(gate_rows[0]["ts"] if gate_rows else entries[0][1]["ts"])
        args: dict[str, Any] = dict(tc_args_by_id.get(tid) or {})
        if tid in tests_by_id and tests_by_id[tid].get("scope") is not None:
            args.setdefault("scope", tests_by_id[tid]["scope"])
        elif exec_rows and exec_rows[-1].get("test_scope"):
            args.setdefault("scope", exec_rows[-1]["test_scope"])

        content = ""
        error = ""
        extra: dict[str, Any] = {
            "tool_call_id": tid,
            "gate_rule": gate_rows[0].get("rule") if gate_rows else "",
            "args_digest": entries[0][1].get("args_digest", ""),
        }
        if tid in steps_by_id:
            extra["harness_status"] = steps_by_id[tid].get("status")

        if exec_rows:
            last_exec = exec_rows[-1]
            end_ts = float(last_exec["ts"])
            failed = last_exec.get("decision") == AuditDecision.ERROR.value or last_exec.get("passed") is False
            status = CallStatus.FAILED if failed else CallStatus.COMPLETED
            content = last_exec.get("result", "")
            if failed:
                error = last_exec.get("reason", "tool execution failed")
            if last_exec.get("exit_code") is not None:
                extra["exit_code"] = last_exec["exit_code"]
            if last_exec.get("test_scope"):
                extra["test_scope"] = last_exec["test_scope"]
        elif complete_rows:
            last_c = complete_rows[-1]
            end_ts = float(last_c["ts"])
            status = CallStatus.COMPLETED if last_c.get("decision") == AuditDecision.ALLOW.value else CallStatus.FAILED
            step_out = steps_by_id.get(tid, {}).get("output", "")
            content = run_summary.get("final_answer") or step_out or last_c.get("reason", "")
            extra["completion_reason"] = last_c.get("reason", "")
        else:
            end_ts = max(start_ts, next_row_ts(last_idx))
            if deny_rows:
                status = CallStatus.BLOCKED
                error = deny_rows[-1].get("reason", "blocked by policy gate")
            elif pending_rows:
                status = CallStatus.PENDING
                error = ""
            else:
                status = CallStatus.BLOCKED
                error = gate_rows[-1].get("reason", "") if gate_rows else ""

        step_no = step_for_tool[tid]
        parent_model_id = model_event_id.get(step_no)
        event_id = f"tool-{tid}"
        snippet_source = content if (status == CallStatus.COMPLETED or tool_name == "run_tests") and content else (error or content)
        result_preview = result_snippet(tool_name, snippet_source, 64)
        if not result_preview:
            result_preview = entries[-1][1].get("reason", "")
        summary = result_preview or entries[-1][1].get("reason", "") or tool_name
        if tid in recoveries:
            extra["recovery_ts"] = recoveries[tid]

        tool_events[tid] = {
            "id": event_id,
            "parent_id": parent_model_id,
            "type": CallType.TOOL.value,
            "name": tool_name,
            "tool_name": tool_name,
            "turn": 1,
            "step": step_no,
            "start_time": iso_from_epoch(start_ts),
            "offset_ms": round((start_ts - t0) * 1000, 3),
            "duration_ms": round(max(0.0, end_ts - start_ts) * 1000, 3),
            "status": status.value,
            "summary": summary,
            "thinking": "",
            "args": args,
            "content": content,
            "tokens": None,
            "ttft_ms": None,
            "error": error or None,
            "meta": extra,
        }
        tool_bounds[tid] = (start_ts, end_ts)
        tool_child_events[tid] = []

        if pending_rows:
            ap_start = float(pending_rows[0]["ts"])
            ap_end = float(approved_rows[-1]["ts"]) if approved_rows else end_ts
            ap_end = min(max(ap_start, ap_end), max(start_ts, end_ts))
            ap_ok = bool(approved_rows)
            actor = approved_rows[-1].get("actor", "") if approved_rows else pending_rows[-1].get("actor", "system")
            tool_child_events[tid].append({
                "id": f"{event_id}-approval",
                "parent_id": event_id,
                "type": CallType.APPROVAL.value,
                "name": "human_approval",
                "turn": 1,
                "step": step_no,
                "start_time": iso_from_epoch(ap_start),
                "offset_ms": round((ap_start - t0) * 1000, 3),
                "duration_ms": round(max(0.0, ap_end - ap_start) * 1000, 3),
                "status": CallStatus.COMPLETED.value if ap_ok else CallStatus.PENDING.value,
                "summary": f"人工审批：{actor} {'批准' if ap_ok else '待处理'} · 审批与恢复窗口 {(ap_end - ap_start) * 1000:.1f} ms",
                "thinking": "",
                "args": {"tool": tool_name, "rule": pending_rows[0].get("rule", "")},
                "content": approved_rows[-1].get("reason", "") if approved_rows else pending_rows[-1].get("reason", ""),
                "tokens": None,
                "ttft_ms": None,
                "error": None,
                "meta": {"actor": actor, "decision": approved_rows[-1].get("decision") if approved_rows else AuditDecision.PENDING.value},

            })

    model_events: list[dict[str, Any]] = []
    prev_tools_end_ts: float | None = None
    for order, (m_idx, m_row) in enumerate(model_rows, start=1):
        step_no = step_of_model_row[m_idx]
        step_tids = [tid for tid in group_order if step_for_tool[tid] == step_no]
        step_tids.sort(key=lambda tid: groups[tid][0][0])
        first_tool_ts = min((tool_bounds[tid][0] for tid in step_tids), default=float(m_row["ts"]))
        if prev_tools_end_ts is not None:
            m_start_ts = min(prev_tools_end_ts, first_tool_ts)
        else:
            m_start_ts = t0
        m_end_ts = max(m_start_ts, first_tool_ts)
        usage = m_row.get("usage") or {}
        in_tok = int(usage.get("input_tokens") or 0)
        out_tok = int(usage.get("output_tokens") or 0)
        tokens = {"input": in_tok, "output": out_tok, "total": int(usage.get("total_tokens") or (in_tok + out_tok))}
        model_name = run_summary.get("model") or "harness-policy-model"
        tool_names = [tool_events[tid]["name"] for tid in step_tids]
        is_final_step = bool(step_tids) and all(n == "final_answer" for n in tool_names)
        text_out = model_output_by_step.get(step_no, "") or (run_summary.get("final_answer", "") if is_final_step else "")
        if is_final_step and run_summary.get("final_answer"):
            text_out = run_summary["final_answer"]
        elif not text_out and is_final_step and step_tids:
            text_out = tool_events[step_tids[0]]["content"] or f"模型第 {step_no} 步调用 final_answer 提交最终答案"
        if not text_out:
            text_out = f"发起 {len(step_tids)} 个工具调用：{', '.join(tool_names)}" if tool_names else f"第 {step_no} 步模型推理"
        summary = text_out if len(text_out) < 120 else text_out[:119] + "…"

        model_events.append({
            "id": model_event_id[step_no],
            "parent_id": None,
            "type": CallType.MODEL.value,
            "model": model_name,
            "name": model_name,
            "turn": 1,
            "step": step_no,
            "start_time": iso_from_epoch(m_start_ts),
            "offset_ms": round((m_start_ts - t0) * 1000, 3),
            "duration_ms": round((m_end_ts - m_start_ts) * 1000, 3),
            "status": CallStatus.COMPLETED.value if m_row.get("decision") == AuditDecision.ALLOW.value else CallStatus.FAILED.value,
            "summary": summary,
            "thinking": "",
            "args": {},
            "content": text_out,
            "tokens": tokens,
            "ttft_ms": None,
            "error": None if m_row.get("decision") == AuditDecision.ALLOW.value else m_row.get("reason", ""),
            "meta": {
                "request_index": order,
                "step_index": step_no,
                "audit_model_callback_ts": float(m_row["ts"]),
                "audit_model_callback_offset_ms": round((float(m_row["ts"]) - t0) * 1000, 3),
                "tool_call_ids": step_tids,
            },
        })
        prev_tools_end_ts = max((tool_bounds[tid][1] for tid in step_tids), default=m_end_ts)

    all_events = model_events[:]
    for tid in group_order:
        all_events.append(tool_events[tid])
        all_events.extend(tool_child_events[tid])
    all_events.sort(key=lambda e: (e["offset_ms"], 0 if e["type"] != CallType.APPROVAL.value else 1))

    end_ts = max(float(r["ts"]) for r in rows)
    total_duration_ms = round((end_ts - t0) * 1000, 3)
    task = run_summary.get("task") or next((r.get("reason", "") for r in rows if r.get("phase") == AuditPhase.START.value), "")
    trace_id = run_summary.get("trace_id") or rows[0].get("trace_id") or "audit-trace"
    model_name = run_summary.get("model") or "harness-policy-model"

    return {
        "schema_version": "1.0",
        "trace_id": trace_id,
        "title": f"Guarded Harness 真实审计轨迹（{model_name}）",
        "agent": run_summary.get("runner") or f"GuardedHarness · {model_name}",
        "started_at": iso_from_epoch(t0),
        "ended_at": iso_from_epoch(end_ts),
        "total_duration_ms": total_duration_ms,
        "source": {
            "kind": "guarded_harness_audit",
            "description": "由作业三 Guarded Harness 审计 JSONL 的真实 time.time() 时间戳转换；工具参数在提供 --checkpoint 时取自持久化 model_history，否则只填审计与运行摘要中明确记录的字段（如 test scope）。",
            "duration_rule": "总时长 = 最后一条审计记录 ts - start 记录 ts；模型推理区间 = 上一步最后工具完成时刻（首轮为任务 start）→ 本步首个工具 gate 时刻（on_step 回调时间戳另存 meta.audit_model_callback_ts）；工具区间 = 首次 gate → execute/complete（无执行记录的门禁拦截取到下一条审计记录 ts）。",
        },
        "turns": [
            {
                "turn": 1,
                "user_input": task,
                "started_at": iso_from_epoch(t0),
                "ended_at": iso_from_epoch(end_ts),
                "duration_ms": total_duration_ms,
            }
        ],
        "events": all_events,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="将作业三 Guarded Harness 审计 JSONL 转换为轨迹 JSON")
    parser.add_argument("--audit", type=Path, required=True, help="审计 JSONL 路径，如 03/artifacts/real_model_audit.jsonl")
    parser.add_argument("--run", type=Path, default=None, help="可选：运行摘要 JSON（如 03/artifacts/real_model_run.json）")
    parser.add_argument("--checkpoint", type=Path, default=None, help="可选：Harness 检查点 JSON（提供真实工具 arguments）")
    parser.add_argument("--trace-id", default=None, help="可选：只导出指定 trace_id 的记录")
    parser.add_argument("--output", "-o", type=Path, required=True)
    args = parser.parse_args()

    rows = load_audit(args.audit, args.trace_id)
    trace = convert_audit(rows, load_json_optional(args.run), load_json_optional(args.checkpoint))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写出 {args.output}：{len(trace['events'])} 个事件，总时长 {trace['total_duration_ms']:.3f} ms")


if __name__ == "__main__":
    main()
