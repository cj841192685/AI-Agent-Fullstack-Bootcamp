"""convert_audit.py 数据转换与口径单元测试（unittest 编写，pytest 与标准库 unittest 均可直接运行）。"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

HW5_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = HW5_DIR.parent
sys.path.insert(0, str(HW5_DIR / "scripts"))

import convert_audit as ca  # noqa: E402


class ConvertAuditRealTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = ca.load_audit(REPO_ROOT / "03" / "artifacts" / "real_model_audit.jsonl")
        cls.run_summary = json.loads((REPO_ROOT / "03" / "artifacts" / "real_model_run.json").read_text(encoding="utf-8"))
        cls.trace = ca.convert_audit(cls.rows, cls.run_summary, None)

    def test_total_duration_and_timestamps_from_real_audit(self) -> None:
        start_row = next(r for r in self.rows if r["phase"] == "start")
        end_ts = max(float(r["ts"]) for r in self.rows)
        expected_ms = (end_ts - float(start_row["ts"])) * 1000
        self.assertAlmostEqual(self.trace["total_duration_ms"], expected_ms, places=3)
        self.assertAlmostEqual(self.trace["total_duration_ms"], 9320.909, places=3)

    def test_turn_count_step_count_and_token_usage_match_model_audit(self) -> None:
        self.assertEqual(len(self.trace["turns"]), 1)
        self.assertTrue(all(e["turn"] == 1 for e in self.trace["events"]))
        models = [e for e in self.trace["events"] if e["type"] == "model"]
        self.assertEqual(len(models), 11)
        self.assertEqual([m["step"] for m in models], list(range(1, 12)))
        model_rows_by_step = {
            r["step_index"]: r for r in self.rows if r["phase"] == "model"
        }
        for m in models:
            raw_usage = model_rows_by_step[m["step"]]["usage"]
            self.assertEqual(m["tokens"]["input"], raw_usage["input_tokens"])
            self.assertEqual(m["tokens"]["output"], raw_usage["output_tokens"])
        total_tokens = sum(m["tokens"]["total"] for m in models)
        self.assertEqual(total_tokens, self.run_summary["usage"]["total_tokens"])

    def test_tool_offsets_and_durations_match_gate_and_execute_timestamps(self) -> None:
        tools = [e for e in self.trace["events"] if e["type"] == "tool"]
        self.assertEqual(len(tools), 12)
        t0 = next(r["ts"] for r in self.rows if r["phase"] == "start")
        for tool in tools:
            tid = tool["meta"]["tool_call_id"]
            group = [r for r in self.rows if r.get("tool_call_id") == tid and r["phase"] in ("gate", "intent", "approval", "execute", "complete")]
            gate_ts = next(r["ts"] for r in group if r["phase"] == "gate")
            exec_rows = [r for r in group if r["phase"] == "execute"]
            complete_rows = [r for r in group if r["phase"] == "complete"]
            if exec_rows:
                end_ts = exec_rows[-1]["ts"]
            elif complete_rows:
                end_ts = complete_rows[-1]["ts"]
            else:
                last_idx = max(i for i, r in enumerate(self.rows) if r.get("tool_call_id") == tid and r["phase"] in ("gate", "intent", "approval", "execute", "complete"))
                end_ts = self.rows[last_idx + 1]["ts"]
            self.assertAlmostEqual(tool["offset_ms"], (gate_ts - t0) * 1000, places=2)
            self.assertAlmostEqual(tool["duration_ms"], (end_ts - gate_ts) * 1000, places=2)
            self.assertEqual(tool["step"], tool["meta"]["step_index"] if "step_index" in tool["meta"] else tool["step"])

    def test_parent_child_links_and_approval_span(self) -> None:
        by_id = {e["id"]: e for e in self.trace["events"]}
        for e in self.trace["events"]:
            if e["type"] == "tool":
                self.assertIn(e["parent_id"], by_id)
                self.assertEqual(by_id[e["parent_id"]]["type"], "model")
                self.assertEqual(by_id[e["parent_id"]]["step"], e["step"])
        approvals = [e for e in self.trace["events"] if e["type"] == "approval"]
        self.assertEqual(len(approvals), 1)
        ap = approvals[0]
        parent_tool = by_id[ap["parent_id"]]
        self.assertEqual(parent_tool["name"], "apply_patch")
        self.assertAlmostEqual(ap["duration_ms"], 9.455, places=2)

    def test_failed_tests_have_failed_status_and_real_pytest_output(self) -> None:
        failed_tools = [e for e in self.trace["events"] if e["type"] == "tool" and e["status"] == "failed"]
        self.assertEqual(len(failed_tools), 2)
        for ft in failed_tools:
            self.assertEqual(ft["name"], "run_tests")
            self.assertIn("exit_code=1", ft["error"])
            self.assertIn("AssertionError", ft["content"])

    def test_no_fabricated_tool_args_without_checkpoint(self) -> None:
        read_tools = [e for e in self.trace["events"] if e["name"] == "read_file"]
        self.assertTrue(all(e["args"] == {} for e in read_tools), "无 checkpoint 时不得编造 read_file 的 path 参数")
        test_tools = [e for e in self.trace["events"] if e["name"] == "run_tests"]
        self.assertTrue(all("scope" in e["args"] for e in test_tools), "测试工具的 scope 来自真实 test_runs 记录")

    def test_optional_checkpoint_supplies_real_arguments(self) -> None:
        first_gate = next(r for r in self.rows if r["phase"] == "gate")
        ckpt = {
            "state": {
                "model_history": [
                    {
                        "step_number": 1,
                        "model_output": "先读取会话源码。",
                        "tool_calls": [
                            {"id": first_gate["tool_call_id"], "name": first_gate["tool"], "arguments": {"path": "src/session.py"}}
                        ],
                    }
                ]
            }
        }
        trace = ca.convert_audit(self.rows[:6], {}, ckpt)
        target = next(e for e in trace["events"] if e.get("meta", {}).get("tool_call_id") == first_gate["tool_call_id"])
        self.assertEqual(target["args"], {"path": "src/session.py"})


class ConvertDemoAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = ca.load_audit(REPO_ROOT / "03" / "artifacts" / "demo_audit.jsonl")
        cls.run_summary = json.loads((REPO_ROOT / "03" / "artifacts" / "demo_run.json").read_text(encoding="utf-8"))
        cls.trace = ca.convert_audit(cls.rows, cls.run_summary, None)

    def test_denied_sensitive_file_becomes_blocked_call(self) -> None:
        blocked = [e for e in self.trace["events"] if e["status"] == "blocked"]
        self.assertEqual(len(blocked), 1)
        self.assertIn(".env", blocked[0]["error"])
        deny_row = next(r for r in self.rows if r.get("tool_call_id") == blocked[0]["meta"]["tool_call_id"] and r["decision"] == "deny")
        idx = self.rows.index(deny_row)
        expected_ms = (self.rows[idx + 1]["ts"] - deny_row["ts"]) * 1000
        self.assertAlmostEqual(blocked[0]["duration_ms"], expected_ms, places=2)

    def test_human_approval_span_covers_pending_to_approved(self) -> None:
        pend = next(r for r in self.rows if r["phase"] == "approval" and r["decision"] == "pending")
        appr = next(r for r in self.rows if r["phase"] == "approval" and r["decision"] == "approved")
        ap = next(e for e in self.trace["events"] if e["type"] == "approval")
        self.assertAlmostEqual(ap["duration_ms"], (appr["ts"] - pend["ts"]) * 1000, places=2)
        self.assertAlmostEqual(ap["duration_ms"], 264.165, places=2)

    def test_load_audit_empty_file_raises_value_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.jsonl"
            empty.write_text("\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                ca.load_audit(empty)

    def test_load_audit_filter_by_trace_id(self) -> None:
        rows = self.rows + [dict(self.rows[0], trace_id="other-trace", ts=self.rows[0]["ts"] + 10)]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "mixed.jsonl"
            p.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            filtered = ca.load_audit(p, trace_id="demo-run")
        self.assertEqual(len(filtered), len(self.rows))


if __name__ == "__main__":
    unittest.main()
