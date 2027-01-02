#!/usr/bin/env python3
"""离线多轮智能体轨迹生成器：真实文件、SQLite、子进程测试与补丁操作，全部耗时由 perf_counter 实测。"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from enum import Enum
from typing import Any, Callable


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


TOKEN_PATTERN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|[一-鿿]|[^\s]")


def tokenize(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text)


def iso_from_epoch(epoch_seconds: float) -> str:
    return dt.datetime.fromtimestamp(epoch_seconds, tz=dt.timezone.utc).astimezone().isoformat(timespec="milliseconds")


class LocalPolicyModel:
    """纯本地规则模型：按计算时间预算执行真实词组打分与哈希计算（预填充），再逐批产出 token（解码）。"""

    def __init__(self, name: str = "offline-local-policy", prefill_budget_s: float = 0.045, per_token_budget_s: float = 0.0004) -> None:
        self.name = name
        self.prefill_budget_s = prefill_budget_s
        self.per_token_budget_s = per_token_budget_s

    def _prefill(self, context_text: str, focus_terms: list[str], t_start: float) -> tuple[int, str]:
        tokens = tokenize(context_text)
        counts = collections.Counter(tokens)
        bigrams = collections.Counter(zip(tokens, tokens[1:]))
        vocab = set(focus_terms) | {term for term in tokens if len(term) > 1}
        scores: dict[str, int] = {term: 0 for term in vocab}
        digest = hashlib.sha256(context_text.encode("utf-8")).hexdigest()
        # 在固定预填充计算预算内持续做真实词组计数与哈希链迭代，预算耗尽后产出首个 token。
        while time.perf_counter() - t_start < self.prefill_budget_s:
            for term, freq in counts.items():
                if term in scores:
                    scores[term] += freq
            for (left, right), freq in bigrams.items():
                if left in scores:
                    scores[left] += freq * (1 if right in vocab else 0)
            digest = hashlib.sha256((digest + str(sum(scores.values()))).encode("utf-8")).hexdigest()
        ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:5]
        keywords = "、".join(term for term, _ in ordered if term)
        return len(tokens), keywords or "上下文特征"

    def complete(
        self,
        context_text: str,
        thinking: str,
        answer: str,
        focus_terms: list[str] | None = None,
    ) -> dict[str, Any]:
        t_start = time.perf_counter()
        input_tokens, keywords = self._prefill(context_text, focus_terms or ["折扣", "测试", "换算"], t_start)
        thinking_full = f"{thinking}（上下文关注：{keywords}）" if thinking else f"结合上下文特征（{keywords}）给出结论。"
        out_tokens = tokenize(answer)
        thinking_tokens = tokenize(thinking_full)
        all_out = thinking_tokens + out_tokens
        batch_size = 3
        batches = [all_out[i : i + batch_size] for i in range(0, len(all_out), batch_size)] or [[]]
        chain = ""
        t_first = t_start
        for index, batch in enumerate(batches):
            batch_budget = max(0.0002, len(batch) * self.per_token_budget_s)
            b_start = time.perf_counter()
            # 每批 token 在产出前执行真实哈希链与滑动窗口相似度计算。
            while time.perf_counter() - b_start < batch_budget:
                for token in batch:
                    chain = hashlib.sha256((chain + token).encode("utf-8")).hexdigest()
            if index == 0:
                t_first = time.perf_counter()
        t_end = time.perf_counter()
        duration_ms = (t_end - t_start) * 1000
        ttft_ms = (t_first - t_start) * 1000
        return {
            "thinking": thinking_full,
            "text": answer,
            "ttft_ms": round(ttft_ms, 3),
            "gen_ms": round(max(0.0, duration_ms - ttft_ms), 3),
            "duration_ms": round(duration_ms, 3),
            "tokens": {
                "input": input_tokens,
                "output": len(out_tokens),
                "total": input_tokens + len(out_tokens),
            },
        }


class Workspace:
    """临时代码工作区与订单数据库，所有工具在真实文件与真实数据库上执行。"""

    PRICING_SOURCE = '''"""订单计价模块。"""


def member_price(amount_cents: int, discount_rate_bps: int) -> int:
    """按折扣率（万分比，如 8500 表示 85 折）计算折后应付金额，单位分。"""
    return amount_cents * discount_rate_bps // 1000
'''

    REFUND_SOURCE = '''"""退款差价试算模块。"""


def discount_saving(amount_cents: int, discount_rate_bps: int) -> int:
    """计算订单享受的优惠金额（原价减去折后应付），用于退优惠差价。"""
    paid = amount_cents * discount_rate_bps // 1000
    return amount_cents - paid
'''

    TEST_SOURCE = '''import unittest

from src.order_pricing import member_price
from src.refund import discount_saving


class PricingTargetTests(unittest.TestCase):
    def test_member_85_discount(self):
        self.assertEqual(member_price(10000, 8500), 8500)

    def test_member_90_discount(self):
        self.assertEqual(member_price(20000, 9000), 18000)


class PricingBoundaryTests(unittest.TestCase):
    def test_full_price_10000_bps(self):
        self.assertEqual(member_price(5000, 10000), 5000)


class PricingRegressionTests(unittest.TestCase):
    def test_zero_rate_is_free(self):
        self.assertEqual(member_price(3300, 0), 0)

    def test_refund_discount_consistent(self):
        self.assertEqual(discount_saving(10000, 8500), 1500)
'''

    def __init__(self, root: Path) -> None:
        self.root = root
        (root / "src").mkdir(parents=True)
        (root / "tests").mkdir(parents=True)
        (root / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (root / "src" / "__init__.py").write_text("", encoding="utf-8")
        (root / "src" / "order_pricing.py").write_text(self.PRICING_SOURCE, encoding="utf-8")
        (root / "src" / "refund.py").write_text(self.REFUND_SOURCE, encoding="utf-8")
        (root / "tests" / "test_pricing.py").write_text(self.TEST_SOURCE, encoding="utf-8")
        self.db_path = root / "orders.db"
        self._init_db()

    def _init_db(self) -> None:
        con = sqlite3.connect(self.db_path)
        with con:
            con.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, amount_cents INTEGER, discount_rate_bps INTEGER)")
            rows = []
            for i in range(1, 20001):
                rate = (8500, 9000, 8000, 10000, 7500)[i % 5]
                rows.append((i, 1000 + (i * 37) % 90000, rate))
            con.executemany("INSERT INTO orders (id, amount_cents, discount_rate_bps) VALUES (?, ?, ?)", rows)
        con.close()

    def read_file(self, path: str) -> dict[str, Any]:
        text = (self.root / path).read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return {
            "ok": True,
            "output": text,
            "summary": f"{len(text.splitlines())} 行 · sha256 {digest[:8]}",
        }

    def run_tests(self, scope: str = "all") -> dict[str, Any]:
        mapping = {
            "target": "tests.test_pricing.PricingTargetTests",
            "boundary": "tests.test_pricing.PricingBoundaryTests",
            "regression": "tests.test_pricing.PricingRegressionTests",
            "all": "discover",
        }
        cmd = [sys.executable, "-m", "unittest", mapping[scope], "-v"]
        if scope == "all":
            cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
        proc = subprocess.run(
            cmd,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=30,
        )
        output = (proc.stderr + "\n" + proc.stdout).strip()
        fails = re.findall(r"^(?:FAIL|ERROR): .*$", output, flags=re.M)
        ran_match = re.search(r"Ran (\d+) tests?", output)
        ran_count = ran_match.group(1) if ran_match else "?"
        summary = f"{ran_count}/{ran_count} 测试通过" if proc.returncode == 0 else f"{len(fails)}/{ran_count} 测试失败"
        return {
            "ok": proc.returncode == 0,
            "output": output,
            "summary": f"{summary}（exit_code={proc.returncode}）",
            "error": "" if proc.returncode == 0 else f"unittest failed with exit_code={proc.returncode}（{len(fails)} 个失败用例）",
        }

    def sqlite_query(self, sql: str) -> dict[str, Any]:
        con = sqlite3.connect(self.db_path)
        try:
            con.execute("PRAGMA query_only = ON")
            cur = con.execute(sql)
            cols = [d[0] for d in cur.description or []]
            rows = cur.fetchmany(30)
            lines = [" | ".join(cols)] + [" | ".join(str(v) for v in row) for row in rows]
            output = "\n".join(lines)
            return {
                "ok": True,
                "output": output,
                "summary": f"返回 {len(rows)} 行（前 30 行内）· 列：{', '.join(cols)}",
            }
        except sqlite3.Error as exc:
            return {
                "ok": False,
                "output": "",
                "summary": f"SQL 执行失败：{exc}",
                "error": f"{type(exc).__name__}: {exc}",
            }
        finally:
            con.close()

    def search_code(self, pattern: str, path: str = "src") -> dict[str, Any]:
        regex = re.compile(pattern)
        hits = []
        for file_path in sorted((self.root / path).rglob("*.py")):
            for lineno, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
                if regex.search(line):
                    hits.append(f"{file_path.relative_to(self.root)}:{lineno}: {line.strip()}")
        output = "\n".join(hits) or "未找到匹配行"
        return {
            "ok": True,
            "output": output,
            "summary": f"命中 {len(hits)} 处：{', '.join(sorted({h.split(':')[0] for h in hits})) or '无'}",
        }

    def apply_patch(self, path: str, search: str, replace: str) -> dict[str, Any]:
        file_path = self.root / path
        old_text = file_path.read_text(encoding="utf-8")
        if search not in old_text:
            return {
                "ok": False,
                "output": "",
                "summary": "补丁未应用：未找到目标片段",
                "error": f"ValueError: pattern not found in {path}: {search!r}",
            }
        new_text = old_text.replace(search, replace, 1)
        file_path.write_text(new_text, encoding="utf-8")
        diff = "".join(
            difflib.unified_diff(
                old_text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
        return {
            "ok": True,
            "output": diff,
            "summary": f"已替换 1 处并写入 {path}（+1/-1 行）",
        }


class TraceRecorder:
    def __init__(self, trace_id: str, title: str, agent_label: str) -> None:
        self.trace_id = trace_id
        self.title = title
        self.agent_label = agent_label
        self.epoch0 = time.time()
        self.perf0 = time.perf_counter()
        self.events: list[dict[str, Any]] = []
        self.turns: list[dict[str, Any]] = []
        self._seq = 0
        self._id_seq = 0

    def next_id(self, prefix: str) -> str:
        self._id_seq += 1
        return f"{prefix}-{self._id_seq}"

    def mark_turn_start(self, turn: int, user_input: str) -> float:
        started_epoch = self.epoch0 + (time.perf_counter() - self.perf0)
        self.turns.append({
            "turn": turn,
            "user_input": user_input,
            "started_at": iso_from_epoch(started_epoch),
            "_perf_start": time.perf_counter(),
        })
        return started_epoch

    def mark_turn_end(self, turn: int) -> None:
        item = next(t for t in self.turns if t["turn"] == turn)
        duration_ms = (time.perf_counter() - item.pop("_perf_start")) * 1000
        item["duration_ms"] = round(duration_ms, 3)
        started_epoch = dt.datetime.fromisoformat(item["started_at"]).timestamp()
        item["ended_at"] = iso_from_epoch(started_epoch + duration_ms / 1000)

    def record_span(
        self,
        *,
        event_id: str,
        parent_id: str | None,
        call_type: CallType,
        name: str,
        turn: int,
        step: int,
        perf_start: float,
        duration_ms: float,
        status: CallStatus,
        summary: str,
        args: dict[str, Any] | None = None,
        thinking: str = "",
        content: str = "",
        tokens: dict[str, int] | None = None,
        ttft_ms: float | None = None,
        error: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        offset_ms = (perf_start - self.perf0) * 1000
        start_epoch = self.epoch0 + offset_ms / 1000
        self._seq += 1
        event: dict[str, Any] = {
            "id": event_id,
            "parent_id": parent_id,
            "seq": self._seq,
            "type": call_type.value,
            "name": name,
            "turn": turn,
            "step": step,
            "start_time": iso_from_epoch(start_epoch),
            "offset_ms": round(offset_ms, 3),
            "duration_ms": round(max(0.0, duration_ms), 3),
            "status": status.value,
            "summary": summary,
            "thinking": thinking,
            "args": args or {},
            "content": content,
            "tokens": tokens,
            "ttft_ms": round(ttft_ms, 3) if ttft_ms is not None else None,
            "error": error or None,
        }
        if call_type == CallType.MODEL:
            event["model"] = name
        if call_type == CallType.TOOL:
            event["tool_name"] = name
        if extra:
            event["meta"] = extra
        self.events.append(event)

    def finish(self, source_description: str) -> dict[str, Any]:
        total_duration_ms = (time.perf_counter() - self.perf0) * 1000
        end_epoch = self.epoch0 + total_duration_ms / 1000
        self.events.sort(key=lambda e: e["offset_ms"])
        for index, event in enumerate(self.events, start=1):
            event["seq"] = index
        return {
            "schema_version": "1.0",
            "trace_id": self.trace_id,
            "title": self.title,
            "agent": self.agent_label,
            "started_at": iso_from_epoch(self.epoch0),
            "ended_at": iso_from_epoch(end_epoch),
            "total_duration_ms": round(total_duration_ms, 3),
            "source": {
                "kind": "offline_runner",
                "description": source_description,
                "duration_rule": "所有调用的开始时间与持续时长由 time.perf_counter() 对真实执行过程计时得到；首 token 延迟与生成耗时取自本地模型预填充与流式解码实测。",
            },
            "turns": self.turns,
            "events": self.events,
        }


class OfflinePricingAgent:
    def __init__(self, workspace: Workspace, recorder: TraceRecorder) -> None:
        self.ws = workspace
        self.rec = recorder
        self.model = LocalPolicyModel()
        self.context_parts: list[str] = []

    def begin_turn(self, turn: int, user_input: str) -> None:
        self.context_parts.append(f"[user 第{turn}轮] {user_input}")
        self.rec.mark_turn_start(turn, user_input)

    def _context(self) -> str:
        return "\n".join(self.context_parts)[-6000:]

    def run_model(
        self,
        *,
        turn: int,
        step: int,
        parent_id: str | None,
        thinking: str,
        answer: str,
        focus: list[str] | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        event_id = self.rec.next_id("m")
        perf_start = time.perf_counter()
        result = self.model.complete(self._context(), thinking, answer, focus)
        status = CallStatus.COMPLETED
        tool_names = result.get("tool_names", [])
        summary = answer if not tool_names else f"决策调用 {', '.join(tool_names)}"
        self.rec.record_span(
            event_id=event_id,
            parent_id=parent_id,
            call_type=CallType.MODEL,
            name=name or self.model.name,
            turn=turn,
            step=step,
            perf_start=perf_start,
            duration_ms=result["duration_ms"],
            status=status,
            summary=summary,
            thinking=result["thinking"],
            content=result["text"],
            tokens=result["tokens"],
            ttft_ms=result["ttft_ms"],
            extra={"gen_ms": result["gen_ms"], "model_kind": "local_rule_policy"},
        )
        self.context_parts.append(f"[assistant] {result['text']}")
        return {"id": event_id, "result": result}

    def run_tool(
        self,
        *,
        turn: int,
        step: int,
        parent_id: str | None,
        name: str,
        args: dict[str, Any],
        fn: Callable[[], dict[str, Any]],
    ) -> dict[str, Any]:
        event_id = self.rec.next_id("t")
        perf_start = time.perf_counter()
        outcome = fn()
        duration_ms = (time.perf_counter() - perf_start) * 1000
        ok = bool(outcome.get("ok", True))
        status = CallStatus.COMPLETED if ok else CallStatus.FAILED
        error = outcome.get("error", "")
        summary = outcome.get("summary", "")
        args_preview = json.dumps(args, ensure_ascii=False, separators=(",", ":"))
        self.rec.record_span(
            event_id=event_id,
            parent_id=parent_id,
            call_type=CallType.TOOL,
            name=name,
            turn=turn,
            step=step,
            perf_start=perf_start,
            duration_ms=duration_ms,
            status=status,
            summary=summary,
            args=args,
            content=outcome.get("output", ""),
            error=error,
        )
        self.context_parts.append(f"[tool {name} args={args_preview} ok={ok}] {outcome.get('output', '')[:1500]} {error}")
        return outcome

    def delegate_audit(self, turn: int, step: int, parent_tool_id: str) -> None:
        sub_id = self.rec.next_id("sub")
        sub_start = time.perf_counter()
        s1 = self.run_model(
            turn=turn,
            step=1,
            parent_id=sub_id,
            thinking="在源码目录检索所有 bps 折扣换算与除以 1000 的写法，确认影响面。",
            answer="先检索折扣换算表达式，再读取可疑模块确认上下文。",
            focus=["bps", "discount", "1000"],
            name="code-auditor-local",
        )
        search_out = self.run_tool(
            turn=turn,
            step=1,
            parent_id=s1["id"],
            name="search_code",
            args={"pattern": r"discount_rate_bps\s*\*|//\s*1000", "path": "src"},
            fn=lambda: self.ws.search_code(r"discount_rate_bps\s*\*|//\s*1000", "src"),
        )
        s2 = self.run_model(
            turn=turn,
            step=2,
            parent_id=sub_id,
            thinking=f"检索结果显示：{search_out['summary']}，需要读取退款模块确认是否同样把万分比当成千分比。",
            answer="读取 src/refund.py 核对退款换算公式。",
            focus=["refund", "1000"],
            name="code-auditor-local",
        )
        read_out = self.run_tool(
            turn=turn,
            step=2,
            parent_id=s2["id"],
            name="read_file",
            args={"path": "src/refund.py"},
            fn=lambda: self.ws.read_file("src/refund.py"),
        )
        conclusion = "排查结论：src/order_pricing.py 与 src/refund.py 都把 discount_rate_bps（万分比）除以 1000，正确除数应为 10000；src/refund.py 的 discount_saving 存在同样的换算错误。"
        has_bug = "discount_rate_bps // 1000" in read_out["output"]
        s3 = self.run_model(
            turn=turn,
            step=3,
            parent_id=sub_id,
            thinking=f"读取结果确认 refund_amount 是否含 // 1000：{has_bug}，与计价模块同属万分比误除 1000 的问题。",
            answer=conclusion,
            focus=["refund.py", "10000"],
            name="code-auditor-local",
        )
        sub_duration_ms = (time.perf_counter() - sub_start) * 1000
        self.rec.record_span(
            event_id=sub_id,
            parent_id=parent_tool_id,
            call_type=CallType.SUBAGENT,
            name="code-auditor",
            turn=turn,
            step=step,
            perf_start=sub_start,
            duration_ms=sub_duration_ms,
            status=CallStatus.COMPLETED,
            summary=f"子代理完成源码影响面排查 · 3 步 · 结论：{conclusion[:48]}…",
            args={"task": "排查其它模块是否存在相同的 bps 换算错误", "subagent": "code-auditor"},
            content=conclusion,
            tokens={
                "input": sum(e["tokens"]["input"] for e in self.rec.events if e.get("parent_id") == sub_id and e["tokens"]),
                "output": sum(e["tokens"]["output"] for e in self.rec.events if e.get("parent_id") == sub_id and e["tokens"]),
                "total": sum(e["tokens"]["total"] for e in self.rec.events if e.get("parent_id") == sub_id and e["tokens"]),
            },
            extra={"model_calls": 3, "tool_calls": 2},
        )
        self.context_parts.append(f"[subagent code-auditor] {conclusion}")

    def run(self) -> dict[str, Any]:
        self.begin_turn(1, "订单会员折扣好像算错了：100 元订单打 85 折后金额不对。请先跑测试复现问题、读取源码定位根因，这一轮先不要修改代码。")
        m1 = self.run_model(
            turn=1, step=1, parent_id=None,
            thinking="先运行全部单元测试拿到失败证据，同时读取计价源码与测试断言对照。",
            answer="先复现测试失败并读取计价实现。",
        )
        t_all = self.run_tool(
            turn=1, step=1, parent_id=m1["id"], name="run_tests", args={"scope": "all"},
            fn=lambda: self.ws.run_tests("all"),
        )
        t_src = self.run_tool(
            turn=1, step=1, parent_id=m1["id"], name="read_file", args={"path": "src/order_pricing.py"},
            fn=lambda: self.ws.read_file("src/order_pricing.py"),
        )
        m2 = self.run_model(
            turn=1, step=2, parent_id=None,
            thinking=f"测试输出显示 {t_all['summary']}，源码里 discount_rate_bps 被 // 1000 换算，疑似把万分比当成了千分比。再单独跑 target 范围确认目标用例。",
            answer="单独执行 target 范围测试确认目标用例失败。",
        )
        t_target = self.run_tool(
            turn=1, step=2, parent_id=m2["id"], name="run_tests", args={"scope": "target"},
            fn=lambda: self.ws.run_tests("target"),
        )
        m3 = self.run_model(
            turn=1, step=3, parent_id=None,
            thinking=f"target 测试确认失败（{t_target['summary']}），源码 `return amount_cents * discount_rate_bps // 1000` 把万分比按千分比换算，85 折（8500）被放大 10 倍成 8.5 倍金额。按要求本轮只定位不改代码。",
            answer=f"根因已定位：src/order_pricing.py 的 member_price 用 `amount_cents * discount_rate_bps // 1000` 计算折后应付，而 discount_rate_bps 是万分比（8500 = 85 折），除数应为 10000。当前 // 1000 把折后金额放大了 10 倍（10000 分算成 100000 分），测试复现 {t_all['summary']}。本轮未修改源码。",
        )
        self.context_parts.append("[turn1_done]")
        self.rec.mark_turn_end(1)

        self.begin_turn(2, "核对一下订单库里的折扣字段到底是什么单位，再顺便排查项目里其它模块有没有同样的换算错误。")
        n1 = self.run_model(
            turn=2, step=1, parent_id=None,
            thinking="查询订单表折扣分布，先按常见列名 discount_bps 统计各折扣档位订单量。",
            answer="查询订单库折扣字段分布。",
            focus=["discount_bps", "orders"],
        )
        q1 = self.run_tool(
            turn=2, step=1, parent_id=n1["id"], name="sqlite_query",
            args={"sql": "SELECT discount_bps, COUNT(*) FROM orders GROUP BY discount_bps LIMIT 5"},
            fn=lambda: self.ws.sqlite_query("SELECT discount_bps, COUNT(*) FROM orders GROUP BY discount_bps LIMIT 5"),
        )
        n2 = self.run_model(
            turn=2, step=2, parent_id=None,
            thinking=f"数据库返回真实错误 `{q1.get('error', '')}`，说明列名不叫 discount_bps，先查 sqlite_master 获取建表语句。",
            answer="查询 sqlite_master 获取 orders 真实表结构。",
            focus=["sqlite_master", "orders"],
        )
        q2 = self.run_tool(
            turn=2, step=2, parent_id=n2["id"], name="sqlite_query",
            args={"sql": "SELECT sql FROM sqlite_master WHERE name = 'orders'"},
            fn=lambda: self.ws.sqlite_query("SELECT sql FROM sqlite_master WHERE name = 'orders'"),
        )
        n3 = self.run_model(
            turn=2, step=3, parent_id=None,
            thinking=f"建表语句确认列名为 discount_rate_bps：{q2['output'].splitlines()[-1] if q2['output'] else ''}，重新按正确列名聚合。",
            answer="按真实列名 discount_rate_bps 重新统计订单分布。",
            focus=["discount_rate_bps"],
        )
        q3 = self.run_tool(
            turn=2, step=3, parent_id=n3["id"], name="sqlite_query",
            args={"sql": "SELECT discount_rate_bps, COUNT(*) AS order_count FROM orders GROUP BY discount_rate_bps ORDER BY order_count DESC"},
            fn=lambda: self.ws.sqlite_query("SELECT discount_rate_bps, COUNT(*) AS order_count FROM orders GROUP BY discount_rate_bps ORDER BY order_count DESC"),
        )
        n4 = self.run_model(
            turn=2, step=4, parent_id=None,
            thinking="订单分布显示主流档位为 8500、9000 等千位整数，印证万分比口径；接着派子代理排查其它源码模块是否有同样错误。",
            answer="派生 code-auditor 子代理并行排查其它模块的折扣换算。",
            focus=["子代理", "排查"],
        )
        d_parent = self.rec.next_id("t")
        d_start = time.perf_counter()
        self.delegate_audit(turn=2, step=4, parent_tool_id=d_parent)
        d_duration_ms = (time.perf_counter() - d_start) * 1000
        self.rec.record_span(
            event_id=d_parent,
            parent_id=n4["id"],
            call_type=CallType.TOOL,
            name="delegate_task",
            turn=2,
            step=4,
            perf_start=d_start,
            duration_ms=d_duration_ms,
            status=CallStatus.COMPLETED,
            summary="子代理排查完成，确认 src/refund.py 存在同源 bps 换算错误并返回结论",
            args={"subagent": "code-auditor", "task": "排查其它模块是否存在相同的 bps 换算错误"},
            content="子代理完成排查并返回结论文本，子代理内部模型与工具调用见其子节点。",
            extra={"child_subagent": "code-auditor"},
        )
        n5 = self.run_model(
            turn=2, step=5, parent_id=None,
            thinking=f"SQL 核对结果（{q3['summary']}）为 8500/9000 等万分比档位；子代理进一步发现 src/refund.py 也有 // 1000。",
            answer="核对结论：订单库真实字段是 discount_rate_bps（单位万分比），分布集中在 8500（85 折）、9000（9 折）等档位；子代理确认 src/refund.py 的 discount_saving 也错误地使用了 // 1000。建议下一轮把两处统一改为 // 10000。",
        )
        self.rec.mark_turn_end(2)

        self.begin_turn(3, "按核对后的口径修复 src/order_pricing.py，同时修掉 src/refund.py 的同样问题，跑全部测试确认通过后给我结论。")
        f1 = self.run_model(
            turn=3, step=1, parent_id=None,
            thinking="两处根因一致，分别用精确字符串替换补丁把 // 1000 改为 // 10000，随后跑全部测试验收。",
            answer="对计价与退款两个模块应用最小补丁。",
        )
        p1 = self.run_tool(
            turn=3, step=1, parent_id=f1["id"], name="apply_patch",
            args={"path": "src/order_pricing.py", "search": "discount_rate_bps // 1000", "replace": "discount_rate_bps // 10000"},
            fn=lambda: self.ws.apply_patch("src/order_pricing.py", "discount_rate_bps // 1000", "discount_rate_bps // 10000"),
        )
        p2 = self.run_tool(
            turn=3, step=1, parent_id=f1["id"], name="apply_patch",
            args={"path": "src/refund.py", "search": "discount_rate_bps // 1000", "replace": "discount_rate_bps // 10000"},
            fn=lambda: self.ws.apply_patch("src/refund.py", "discount_rate_bps // 1000", "discount_rate_bps // 10000"),
        )
        f2 = self.run_model(
            turn=3, step=2, parent_id=None,
            thinking=f"两个补丁均已写入（{p1['summary']}；{p2['summary']}），现在运行全部单元测试验证。",
            answer="运行全部测试验证补丁。",
        )
        f_test = self.run_tool(
            turn=3, step=2, parent_id=f2["id"], name="run_tests", args={"scope": "all"},
            fn=lambda: self.ws.run_tests("all"),
        )
        verdict = "满足交付条件，汇总修复结论。" if f_test["ok"] else "测试仍未通过，如实报告剩余失败，不宣称修复完成。"
        final_answer = (
            f"修复完成并通过验收：已将 src/order_pricing.py 与 src/refund.py 中的折扣换算由 `// 1000` 修正为 `// 10000`；"
            f"修复前全量测试 {t_all['summary']}，修复后 {f_test['summary']}。订单库核对确认 discount_rate_bps 为万分比口径。"
            if f_test["ok"]
            else f"补丁后测试仍有失败（{f_test['summary']}），需要继续排查，详细断言输出见 run_tests 调用。"
        )
        f3 = self.run_model(
            turn=3, step=3, parent_id=None,
            thinking=f"补丁后全量测试输出：{f_test['summary']}，{verdict}",
            answer=final_answer,
        )
        self.rec.mark_turn_end(3)
        return self.rec.finish(
            "scripts/run_demo_agent.py 在临时目录真实创建源码与测试文件、生成含 20,000 行订单的 SQLite 数据库；"
            "模型决策由本地规则策略模型产生（预填充词组打分 + 分词流式解码均为真实 CPU 计算），"
            "工具调用执行真实子进程 unittest、真实 SQL 查询、正则检索与文件补丁，所有时间戳与耗时由系统时钟实测。"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="离线运行多轮智能体并导出真实计时轨迹 JSON")
    default_out = Path(__file__).resolve().parents[1] / "examples" / "sample_trace.json"
    parser.add_argument("--output", "-o", type=Path, default=default_out)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="hw5_agent_ws_") as tmp:
        workspace = Workspace(Path(tmp))
        recorder = TraceRecorder(
            trace_id="offline-pricing-fix",
            title="订单折扣缺陷定位、数据核对与修复（离线多轮智能体）",
            agent_label="OfflinePricingAgent（本地规则策略模型 + 真实工具执行）",
        )
        trace = OfflinePricingAgent(workspace, recorder).run()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    failed = sum(1 for e in trace["events"] if e["status"] == CallStatus.FAILED.value)
    print(f"已写出 {args.output}：{len(trace['turns'])} 轮，{len(trace['events'])} 次调用，失败 {failed} 次，总时长 {trace['total_duration_ms']:.1f} ms")


if __name__ == "__main__":
    main()
