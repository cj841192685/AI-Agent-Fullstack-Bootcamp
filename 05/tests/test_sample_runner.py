"""run_demo_agent.py 离线真实计时示例的 schema、时间与真实性测试（unittest/pytest 双兼容）。"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest

HW5_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HW5_DIR / "scripts"))

from run_demo_agent import CallStatus, CallType, OfflinePricingAgent, TraceRecorder, Workspace  # noqa: E402


def parse_iso(s: str) -> float:
    return dt.datetime.fromisoformat(s).timestamp()


class SampleRunnerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory(prefix="hw5_test_runner_")
        cls.ws = Workspace(Path(cls.tmp.name))
        cls.rec = TraceRecorder("test-offline-trace", "测试轨迹", "OfflinePricingAgent")
        cls.trace = OfflinePricingAgent(cls.ws, cls.rec).run()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tmp.cleanup()

    def test_schema_fields_and_enums(self) -> None:
        self.assertIn("trace_id", self.trace)
        self.assertIn("started_at", self.trace)
        self.assertIn("ended_at", self.trace)
        self.assertIn("total_duration_ms", self.trace)
        valid_types = {t.value for t in CallType}
        valid_statuses = {s.value for s in CallStatus}
        for e in self.trace["events"]:
            for field in ("id", "parent_id", "type", "name", "turn", "step", "start_time", "offset_ms", "duration_ms", "status", "summary"):
                self.assertIn(field, e)
            self.assertIn(e["type"], valid_types)
            self.assertIn(e["status"], valid_statuses)

    def test_three_user_turns_and_real_positive_durations(self) -> None:
        self.assertEqual(len(self.trace["turns"]), 3)
        self.assertEqual({e["turn"] for e in self.trace["events"]}, {1, 2, 3})
        for e in self.trace["events"]:
            self.assertGreaterEqual(e["duration_ms"], 0)
            if e["type"] in ("model", "subagent", "tool") and e["name"] != "read_file":
                self.assertGreater(e["duration_ms"], 0)

    def test_offset_and_start_time_consistent_with_trace_start(self) -> None:
        t0 = parse_iso(self.trace["started_at"])
        for e in self.trace["events"]:
            offset_from_iso_ms = (parse_iso(e["start_time"]) - t0) * 1000
            self.assertAlmostEqual(offset_from_iso_ms, e["offset_ms"], delta=1.0)
            self.assertGreaterEqual(e["offset_ms"] + e["duration_ms"], e["offset_ms"])

    def test_model_ttft_and_generation_time_sum_to_duration(self) -> None:
        models = [e for e in self.trace["events"] if e["type"] == "model"]
        self.assertGreaterEqual(len(models), 10)
        for m in models:
            self.assertIsNotNone(m["ttft_ms"])
            self.assertIsNotNone(m["tokens"])
            self.assertGreater(m["tokens"]["input"], 0)
            self.assertGreater(m["tokens"]["output"], 0)
            self.assertGreater(m["ttft_ms"], 0)
            self.assertLess(m["ttft_ms"], m["duration_ms"])
            self.assertAlmostEqual(m["ttft_ms"] + m["meta"]["gen_ms"], m["duration_ms"], delta=0.05)

    def test_subagent_parent_child_hierarchy_and_span_containment(self) -> None:
        by_id = {e["id"]: e for e in self.trace["events"]}
        subs = [e for e in self.trace["events"] if e["type"] == "subagent"]
        self.assertEqual(len(subs), 1)
        sub = subs[0]
        self.assertEqual(by_id[sub["parent_id"]]["name"], "delegate_task")
        inner = [e for e in self.trace["events"] if e.get("parent_id") == sub["id"]]
        self.assertGreaterEqual(len(inner), 3)
        for child in inner:
            self.assertGreaterEqual(child["offset_ms"], sub["offset_ms"] - 0.01)
            self.assertLessEqual(child["offset_ms"] + child["duration_ms"], sub["offset_ms"] + sub["duration_ms"] + 0.5)

    def test_real_failures_followed_by_successful_retries(self) -> None:
        events = sorted(self.trace["events"], key=lambda e: e["offset_ms"])
        sql_calls = [e for e in events if e["name"] == "sqlite_query"]
        self.assertTrue(sql_calls[0]["status"] == "failed")
        self.assertIn("no such column", sql_calls[0]["error"])
        self.assertTrue(any(e["status"] == "completed" for e in sql_calls[1:]))

        test_runs = [e for e in events if e["name"] == "run_tests"]
        self.assertTrue(test_runs[0]["status"] == "failed")
        self.assertIn("exit_code=1", test_runs[0]["error"])
        self.assertEqual(test_runs[-1]["status"], "completed")
        self.assertIn("测试通过", test_runs[-1]["summary"])
        final_model = [e for e in events if e["type"] == "model"][-1]
        self.assertIn("修复完成并通过验收", final_model["content"])

    def test_committed_sample_and_embedded_data_are_wellformed(self) -> None:
        sample = json.loads((HW5_DIR / "examples" / "sample_trace.json").read_text(encoding="utf-8"))
        self.assertEqual(len(sample["turns"]), 3)
        turns = {e["turn"] for e in sample["events"]}
        self.assertEqual(turns, {1, 2, 3})
        self.assertTrue(any(e["status"] == "failed" for e in sample["events"]))
        self.assertTrue(any(e["type"] == "subagent" for e in sample["events"]))
        self.assertGreater(sample["total_duration_ms"], 500)


if __name__ == "__main__":
    unittest.main()
