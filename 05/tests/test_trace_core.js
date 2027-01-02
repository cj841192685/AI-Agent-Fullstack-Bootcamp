/*
 * trace-core.js 纯逻辑单元测试（兼容 Node 16 与 Node 22，零第三方依赖）。
 * 运行：node 05/tests/test_trace_core.js
 */
"use strict";

var assert = require("assert");
var fs = require("fs");
var path = require("path");

var ROOT = path.resolve(__dirname, "..");
var Core = require(path.join(ROOT, "js", "trace-core.js"));
var Embedded = require(path.join(ROOT, "js", "sample-data.js"));

var CallType = Core.CallType;
var CallStatus = Core.CallStatus;
var ViewMode = Core.ViewMode;

function readExample(name) {
    return JSON.parse(fs.readFileSync(path.join(ROOT, "examples", name), "utf-8"));
}

var cases = [];
function test(name, fn) {
    cases.push({ name: name, fn: fn });
}

test("总运行时长取 started_at/ended_at、total_duration_ms 与最晚调用结束的最大跨度", function () {
    var t = Core.normalizeTrace({
        started_at: "2027-01-01T00:00:00.000Z",
        ended_at: "2027-01-01T00:00:02.000Z",
        total_duration_ms: 2500,
        events: [
            { id: "a", start_time: "2027-01-01T00:00:00.500Z", duration_ms: 1000 }
        ]
    });
    assert.strictEqual(t.totalDurationMs, 2500);

    var t2 = Core.normalizeTrace({
        started_at: "2027-01-01T00:00:00.000Z",
        ended_at: "2027-01-01T00:00:02.000Z",
        events: [
            { id: "a", start_time: "2027-01-01T00:00:01.000Z", duration_ms: 1800 }
        ]
    });
    assert.strictEqual(t2.totalDurationMs, 2800);
});

test("对话轮次按用户轮次 turn 统计：单轮为 1 轮，多轮按 distinct turn 计数", function () {
    var one = Core.normalizeTrace({ events: [{ id: "1", turn: 1 }, { id: "2", turn: 1 }] });
    assert.strictEqual(one.metrics.turnCount, 1);
    var three = Core.normalizeTrace({ events: [{ id: "1", turn: 1 }, { id: "2", turn: 3 }, { id: "3", turn: 2 }] });
    assert.strictEqual(three.metrics.turnCount, 3);
});

test("模型/工具/子代理/审批与 Token 统计正确且子代理汇总 Token 不重复计入", function () {
    var t = Core.normalizeTrace({
        events: [
            { id: "m1", type: CallType.Model, duration_ms: 100, tokens: { input: 10, output: 5, total: 15 } },
            { id: "t1", type: CallType.Tool, duration_ms: 50, status: "failed", error: "x" },
            { id: "t2", type: CallType.Tool, duration_ms: 50, status: "denied" },
            { id: "s1", type: CallType.Subagent, duration_ms: 80, tokens: { input: 10, output: 5, total: 15 } },
            { id: "ap1", type: CallType.Approval, duration_ms: 30 }
        ]
    });
    var m = t.metrics;
    assert.strictEqual(m.modelCalls, 1);
    assert.strictEqual(m.toolCalls, 2);
    assert.strictEqual(m.subagentCalls, 1);
    assert.strictEqual(m.approvalCalls, 1);
    assert.strictEqual(m.failedCount, 1);
    assert.strictEqual(m.blockedCount, 1);
    assert.strictEqual(m.abnormalCount, 2);
    assert.strictEqual(m.totalTokens, 15);
});

test("start_time（ISO / epoch 秒 / epoch 毫秒）与 offset_ms 归一化一致", function () {
    var t = Core.normalizeTrace({
        started_at: 1700000000,
        events: [
            { id: "iso", start_time: "2023-11-14T22:13:20.250Z", duration_ms: 10 },
            { id: "sec", start_time: 1700000000.5, duration_ms: 10 },
            { id: "ms", start_time: 1700000000800, duration_ms: 10 },
            { id: "off_only", offset_ms: 1200, duration_ms: 10 }
        ]
    });
    assert.strictEqual(t.byId.iso.offsetMs, 250);
    assert.strictEqual(t.byId.sec.offsetMs, 500);
    assert.strictEqual(t.byId.ms.offsetMs, 800);
    assert.strictEqual(t.byId.off_only.offsetMs, 1200);
    assert.strictEqual(t.byId.off_only.startMs, t.startMs + 1200);
});

test("每次调用的 duration_ms 与原始输入逐项一致", function () {
    var raw = readExample("sample_trace.json");
    var t = Core.normalizeTrace(raw);
    assert.strictEqual(t.calls.length, raw.events.length);
    raw.events.forEach(function (e) {
        assert.strictEqual(t.byId[e.id].durationMs, e.duration_ms);
        assert.strictEqual(t.byId[e.id].offsetMs, e.offset_ms);
        assert.strictEqual(t.byId[e.id].status, e.status);
    });
});

test("甘特几何 leftPx 与 exactWidthPx 和 start/duration 严格成比例", function () {
    var call = { offsetMs: 250, durationMs: 500 };
    var g = Core.computeBarGeometry(call, 2000, 800);
    assert.strictEqual(g.leftPx, 100);
    assert.strictEqual(g.exactWidthPx, 200);
    assert.strictEqual(g.widthPx, 200);
    assert.strictEqual(g.leftPct, 12.5);
    assert.strictEqual(g.widthPct, 25);
});

test("极小耗时调条形有最小可见宽度但保留精确比例值与 ttft 比例", function () {
    var g = Core.computeBarGeometry({ offsetMs: 0, durationMs: 0.1, ttftMs: 0.04 }, 10000, 500);
    assert.strictEqual(g.widthPx, 2);
    assert.strictEqual(g.exactWidthPx, 0.005);
    assert.ok(Math.abs(g.ttftRatio - 0.4) < 1e-9);
});

test("时长视图根节点与兄弟节点按 offset_ms 升序排列", function () {
    var t = Core.normalizeTrace({
        events: [
            { id: "late", turn: 1, offset_ms: 500, duration_ms: 10 },
            { id: "early", turn: 1, offset_ms: 100, duration_ms: 10 },
            { id: "c2", parent_id: "early", offset_ms: 180, duration_ms: 10 },
            { id: "c1", parent_id: "early", offset_ms: 120, duration_ms: 10 }
        ]
    });
    var ids = Core.buildRows(t, { viewMode: ViewMode.Duration }).rows.map(function (r) { return r.call.id; });
    assert.deepStrictEqual(ids, ["early", "c1", "c2", "late"]);
});

test("父子调用层级深度与 children 关联正确（多层嵌套）", function () {
    var t = Core.normalizeTrace(readExample("sample_trace.json"));
    var sub = t.calls.filter(function (c) { return c.type === CallType.Subagent; })[0];
    assert.ok(sub.parentId, "子代理应挂在 delegate_task 工具下");
    assert.strictEqual(t.byId[sub.parentId].type, CallType.Tool);
    assert.ok(sub.children.length >= 3, "子代理下应有内部模型调用");
    var innerModel = sub.children.filter(function (c) { return c.type === CallType.Model; })[0];
    assert.ok(innerModel.children.length >= 1, "内部模型下应有工具子调用");
    var rows = Core.buildRows(t, { viewMode: ViewMode.Duration }).rows;
    var rowForInnerTool = rows.filter(function (r) { return r.kind === "call" && r.call.id === innerModel.children[0].id; })[0];
    assert.ok(rowForInnerTool.depth >= 3, "孙级工具调用深度应至少为 3，实际为 " + rowForInnerTool.depth);
});

test("父级缺失、自引用与循环引用不崩溃且保持无环树", function () {
    var t = Core.normalizeTrace({
        events: [
            { id: "a", parent_id: "missing", offset_ms: 0, duration_ms: 10 },
            { id: "b", parent_id: "b", offset_ms: 5, duration_ms: 10 },
            { id: "x", parent_id: "y", offset_ms: 10, duration_ms: 10 },
            { id: "y", parent_id: "x", offset_ms: 20, duration_ms: 10 }
        ]
    });
    assert.strictEqual(t.byId.a.parentId, null);
    assert.strictEqual(t.byId.b.parentId, null);
    var rows = Core.buildRows(t, { viewMode: ViewMode.Duration }).rows;
    assert.strictEqual(rows.length, 4);
});

test("轮次视图按对话轮次分组生成 turn-header 且组内包含对应轮调用", function () {
    var t = Core.normalizeTrace(readExample("sample_trace.json"));
    var build = Core.buildRows(t, { viewMode: ViewMode.Turn });
    var headers = build.rows.filter(function (r) { return r.kind === "turn-header"; });
    assert.deepStrictEqual(headers.map(function (h) { return h.turn; }), [1, 2, 3]);
    var seenTurn = 0;
    build.rows.forEach(function (r) {
        if (r.kind === "turn-header") {
            seenTurn = r.turn;
        } else {
            assert.strictEqual(r.call.turn, seenTurn);
        }
    });
});

test("调用视图严格按开始时间扁平排序且编号从 1 连续递增", function () {
    var t = Core.normalizeTrace(readExample("sample_trace.json"));
    var rows = Core.buildRows(t, { viewMode: ViewMode.Call }).rows;
    assert.strictEqual(rows.length, t.calls.length);
    for (var i = 0; i < rows.length; i++) {
        assert.strictEqual(rows[i].depth, 0);
        assert.strictEqual(rows[i].seq, i + 1);
        if (i > 0) {
            assert.ok(rows[i].call.startMs >= rows[i - 1].call.startMs);
        }
    }
});

test("错误状态 failed 与 blocked 保留 error 信息并在仅看异常过滤中命中", function () {
    var t = Core.normalizeTrace(readExample("demo_audit_trace.json"));
    var build = Core.buildRows(t, { onlyErrors: true });
    assert.strictEqual(build.matchCount, t.metrics.abnormalCount);
    assert.ok(build.matchCount >= 3);
    var hasBlocked = t.calls.some(function (c) {
        return c.status === CallStatus.Blocked && c.error && c.error.indexOf(".env") !== -1;
    });
    assert.ok(hasBlocked, "应包含 .env 门禁拦截的 blocked 状态与错误说明");
});

test("搜索匹配名称、参数、内容与摘要，大小写不敏感且保留祖先上下文", function () {
    var t = Core.normalizeTrace(readExample("sample_trace.json"));
    var bySql = Core.buildRows(t, { query: "SELECT discount_bps" });
    assert.ok(bySql.matchCount >= 1);
    var hasFailedSql = bySql.rows.some(function (r) {
        return r.kind === "call" && r.call.type === CallType.Tool && r.call.status === CallStatus.Failed;
    });
    assert.ok(hasFailedSql);
    var ctxCount = bySql.rows.filter(function (r) { return r.isContextOnly; }).length;
    assert.ok(ctxCount >= 1, "匹配的子调用应带出父级模型上下文行");
});

test("空输入、空 events、非对象输入均不崩溃且指标为 0", function () {
    [null, undefined, {}, { events: [] }].forEach(function (input) {
        var t = Core.normalizeTrace(input);
        assert.strictEqual(t.calls.length, 0);
        assert.strictEqual(t.totalDurationMs, 0);
        assert.strictEqual(t.metrics.turnCount, 0);
        var build = Core.buildRows(t, { viewMode: ViewMode.Turn, query: "abc" });
        assert.strictEqual(build.rows.length, 0);
    });
});

test("异常字段（负 duration、字符串数字、缺失名称、未知枚举、非数字时间）安全归一化", function () {
    var t = Core.normalizeTrace({
        started_at: "not-a-date",
        events: [
            { id: "x1", duration_ms: -50, offset_ms: "abc", type: "unknown_type", status: "weird", start_time: "bad" },
            { id: "x2", duration_ms: "25.5", offset_ms: "10", type: "tool", status: "success", name: "ok_tool" },
            "not-an-object"
        ]
    });
    assert.strictEqual(t.byId.x1.durationMs, 0);
    assert.strictEqual(t.byId.x1.type, CallType.Other);
    assert.strictEqual(t.byId.x1.status, CallStatus.Completed);
    assert.strictEqual(t.byId.x2.durationMs, 25.5);
    assert.strictEqual(t.byId.x2.status, CallStatus.Completed);
    assert.strictEqual(t.calls.length, 3);
});

test("时间刻度标尺 niceTimeTicks 单调递增且以秒为单位", function () {
    [1300, 9321, 120, 65000].forEach(function (span) {
        var ticks = Core.niceTimeTicks(span, 10);
        assert.ok(ticks.length >= 2 && ticks.length <= 12);
        assert.strictEqual(ticks[0].offsetMs, 0);
        for (var i = 1; i < ticks.length; i++) {
            assert.ok(ticks[i].offsetMs > ticks[i - 1].offsetMs);
        }
        assert.ok(/s$/.test(ticks[ticks.length - 1].label));
    });
});

test("formatClockMs 输出 YYYY-MM-DD HH:MM:SS.mmm 精确毫秒格式", function () {
    var s = Core.formatClockMs(1798277204391);
    assert.ok(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}$/.test(s), "实际格式：" + s);
    assert.ok(s.slice(-4) === ".391");
});

test("computeThroughput 区分生成耗时与总时长口径", function () {
    var withTtft = Core.computeThroughput({ durationMs: 3000, ttftMs: 1000, genMs: 2000, tokens: { output: 400 } });
    assert.strictEqual(withTtft.value, "200.0 tok/s");
    var noTtft = Core.computeThroughput({ durationMs: 2000, ttftMs: null, genMs: null, tokens: { output: 300 } });
    assert.strictEqual(noTtft.value, "150.0 tok/s");
    assert.strictEqual(Core.computeThroughput({ durationMs: 10, tokens: null }), null);
});

test("内嵌 sample-data.js 与 examples/ 下三份示例 JSON 完全一致", function () {
    assert.strictEqual(Embedded.length, 3);
    Embedded.forEach(function (item) {
        var disk = readExample(path.basename(item.file));
        assert.deepStrictEqual(item.trace, disk);
    });
});

test("默认示例指标与真实 DeepSeek 审计示例指标符合已知事实", function () {
    var sample = Core.normalizeTrace(readExample("sample_trace.json"));
    assert.strictEqual(sample.metrics.turnCount, 3);
    assert.strictEqual(sample.metrics.modelCalls, 14);
    assert.strictEqual(sample.metrics.toolCalls, 12);
    assert.strictEqual(sample.metrics.subagentCalls, 1);
    assert.strictEqual(sample.metrics.failedCount, 3);

    var real = Core.normalizeTrace(readExample("real_model_trace.json"));
    assert.strictEqual(real.metrics.turnCount, 1);
    assert.strictEqual(real.metrics.modelCalls, 11);
    assert.strictEqual(real.metrics.toolCalls, 12);
    assert.strictEqual(real.metrics.approvalCalls, 1);
    assert.strictEqual(real.metrics.totalTokens, 51309);
    assert.ok(Math.abs(real.totalDurationMs - 9320.909) < 0.01);
});

var passed = 0;
var failures = [];
cases.forEach(function (c) {
    try {
        c.fn();
        passed += 1;
        console.log("PASS  " + c.name);
    } catch (err) {
        failures.push({ name: c.name, error: err.message });
        console.error("FAIL  " + c.name + " -> " + err.message);
    }
});

console.log("\ntrace-core.js 单元测试：" + passed + " / " + cases.length + " 通过（Node " + process.version + "）");
if (failures.length > 0) {
    process.exit(1);
}
