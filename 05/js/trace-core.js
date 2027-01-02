/*
 * trace-core.js：对话轨迹纯计算核心（不依赖 DOM），浏览器 window.TraceCore 与 Node require 双端可用。
 */
(function (root, factory) {
    if (typeof module === "object" && module.exports) {
        module.exports = factory();
    } else {
        root.TraceCore = factory();
    }
}(typeof self !== "undefined" ? self : this, function () {
    "use strict";

    var CallType = Object.freeze({
        Model: "model",
        Tool: "tool",
        Subagent: "subagent",
        Approval: "approval",
        Other: "other"
    });

    var CallStatus = Object.freeze({
        Completed: "completed",
        Failed: "failed",
        Blocked: "blocked",
        Pending: "pending"
    });

    var ViewMode = Object.freeze({
        Duration: "duration",
        Turn: "turn",
        Call: "call"
    });

    var RowKind = Object.freeze({
        Call: "call",
        TurnHeader: "turn-header"
    });

    var CALL_TYPE_LABELS = Object.freeze({
        model: "模型请求",
        tool: "工具调用",
        subagent: "子代理",
        approval: "审批",
        other: "其它调用"
    });

    var CALL_STATUS_LABELS = Object.freeze({
        completed: "已完成",
        failed: "失败",
        blocked: "已拦截",
        pending: "待处理"
    });

    var STATUS_ALIAS = Object.freeze({
        completed: CallStatus.Completed,
        success: CallStatus.Completed,
        succeeded: CallStatus.Completed,
        ok: CallStatus.Completed,
        allow: CallStatus.Completed,
        failed: CallStatus.Failed,
        error: CallStatus.Failed,
        failure: CallStatus.Failed,
        blocked: CallStatus.Blocked,
        denied: CallStatus.Blocked,
        deny: CallStatus.Blocked,
        pending: CallStatus.Pending,
        waiting: CallStatus.Pending,
        require_approval: CallStatus.Pending
    });

    function isFiniteNumber(value) {
        return value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value));
    }

    function toNumber(value, fallback) {
        return isFiniteNumber(value) ? Number(value) : fallback;
    }

    function toInt(value, fallback) {
        return isFiniteNumber(value) ? Math.floor(Number(value)) : fallback;
    }

    function parseTimestampMs(value) {
        if (typeof value === "number" && Number.isFinite(value)) {
            return value < 1e12 ? value * 1000 : value;
        }
        if (typeof value === "string" && value.trim() !== "") {
            var numeric = Number(value);
            if (Number.isFinite(numeric)) {
                return numeric < 1e12 ? numeric * 1000 : numeric;
            }
            var parsed = Date.parse(value);
            if (!Number.isNaN(parsed)) {
                return parsed;
            }
        }
        return NaN;
    }

    function pad(num, width) {
        var s = String(Math.abs(Math.trunc(num)));
        while (s.length < width) {
            s = "0" + s;
        }
        return s;
    }

    function formatClockMs(epochMs) {
        var d = new Date(epochMs);
        if (Number.isNaN(d.getTime())) {
            return "—";
        }
        return d.getFullYear() + "-" + pad(d.getMonth() + 1, 2) + "-" + pad(d.getDate(), 2)
            + " " + pad(d.getHours(), 2) + ":" + pad(d.getMinutes(), 2) + ":" + pad(d.getSeconds(), 2)
            + "." + pad(d.getMilliseconds(), 3);
    }

    function formatDurationSec(ms) {
        var safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
        return (safe / 1000).toFixed(2) + " 秒";
    }

    function formatDurationCompact(ms) {
        var safe = Number.isFinite(ms) && ms > 0 ? ms : 0;
        if (safe < 1000) {
            if (safe > 0 && safe < 10) {
                return safe.toFixed(2) + " ms";
            }
            return Math.round(safe) + " ms";
        }
        return (safe / 1000).toFixed(2) + " s";
    }

    function formatAxisLabel(ms) {
        var seconds = Math.round((ms / 1000) * 1000) / 1000;
        return seconds + "s";
    }

    function compactArgsText(args, limit) {
        if (!args || typeof args !== "object" || Array.isArray(args) || Object.keys(args).length === 0) {
            return "";
        }
        var text;
        try {
            text = JSON.stringify(args);
        } catch (err) {
            text = String(args);
        }
        var maxLen = limit || 44;
        return text.length > maxLen ? text.slice(0, maxLen - 1) + "…" : text;
    }

    function normalizeStatus(raw) {
        var key = raw.status !== undefined && raw.status !== null ? String(raw.status).toLowerCase() : "";
        if (Object.prototype.hasOwnProperty.call(STATUS_ALIAS, key)) {
            return STATUS_ALIAS[key];
        }
        if (raw.ok === false || (raw.error !== undefined && raw.error !== null && raw.error !== "")) {
            return CallStatus.Failed;
        }
        return CallStatus.Completed;
    }

    function normalizeType(rawType) {
        var key = String(rawType || "").toLowerCase();
        var values = Object.keys(CallType).map(function (k) { return CallType[k]; });
        return values.indexOf(key) !== -1 ? key : CallType.Other;
    }

    function normalizeTokens(raw) {
        var t = raw.tokens;
        if (isFiniteNumber(t)) {
            var single = Number(t);
            return { input: 0, output: 0, total: single };
        }
        if (t && typeof t === "object") {
            var input = toNumber(t.input !== undefined ? t.input : t.input_tokens, 0);
            var output = toNumber(t.output !== undefined ? t.output : t.output_tokens, 0);
            var total = toNumber(t.total !== undefined ? t.total : t.total_tokens, input + output);
            return { input: input, output: output, total: total };
        }
        if (isFiniteNumber(raw.input_tokens) || isFiniteNumber(raw.output_tokens)) {
            var inTok = toNumber(raw.input_tokens, 0);
            var outTok = toNumber(raw.output_tokens, 0);
            return { input: inTok, output: outTok, total: inTok + outTok };
        }
        return null;
    }

    function asText(value) {
        if (value === undefined || value === null) {
            return "";
        }
        if (typeof value === "string") {
            return value;
        }
        try {
            return JSON.stringify(value, null, 2);
        } catch (err) {
            return String(value);
        }
    }

    function extractTurnEvents(raw) {
        if (Array.isArray(raw.events)) {
            return raw.events;
        }
        if (Array.isArray(raw.calls)) {
            return raw.calls;
        }
        var flattened = [];
        if (Array.isArray(raw.turns)) {
            raw.turns.forEach(function (t, index) {
                var list = Array.isArray(t.events) ? t.events : (Array.isArray(t.calls) ? t.calls : null);
                if (list) {
                    list.forEach(function (c) {
                        var copy = Object.assign({}, c);
                        if (copy.turn === undefined || copy.turn === null) {
                            copy.turn = t.turn || index + 1;
                        }
                        flattened.push(copy);
                    });
                }
            });
        }
        return flattened;
    }

    function computeMetrics(calls, turnsMeta, totalDurationMs) {
        var turnSet = {};
        var modelCalls = 0;
        var toolCalls = 0;
        var subagentCalls = 0;
        var approvalCalls = 0;
        var failedCount = 0;
        var blockedCount = 0;
        var totalTokens = 0;
        var inputTokens = 0;
        var outputTokens = 0;
        var modelDurationSum = 0;

        calls.forEach(function (c) {
            turnSet[c.turn] = true;
            if (c.type === CallType.Model) {
                modelCalls += 1;
                modelDurationSum += c.durationMs;
                if (c.tokens) {
                    totalTokens += c.tokens.total;
                    inputTokens += c.tokens.input;
                    outputTokens += c.tokens.output;
                }
            } else if (c.type === CallType.Tool) {
                toolCalls += 1;
            } else if (c.type === CallType.Subagent) {
                subagentCalls += 1;
            } else if (c.type === CallType.Approval) {
                approvalCalls += 1;
            }
            if (c.status === CallStatus.Failed) {
                failedCount += 1;
            } else if (c.status === CallStatus.Blocked) {
                blockedCount += 1;
            }
        });

        var turnCount = Math.max(Object.keys(turnSet).length, turnsMeta.length);
        return {
            totalDurationMs: totalDurationMs,
            turnCount: turnCount,
            callCount: calls.length,
            modelCalls: modelCalls,
            toolCalls: toolCalls,
            subagentCalls: subagentCalls,
            approvalCalls: approvalCalls,
            failedCount: failedCount,
            blockedCount: blockedCount,
            abnormalCount: failedCount + blockedCount,
            totalTokens: totalTokens,
            inputTokens: inputTokens,
            outputTokens: outputTokens,
            avgModelDurationMs: modelCalls > 0 ? modelDurationSum / modelCalls : 0
        };
    }

    function normalizeTrace(raw) {
        var input = raw && typeof raw === "object" ? raw : {};
        var rawCalls = extractTurnEvents(input);
        var parsedStarts = rawCalls.map(function (c) {
            return parseTimestampMs(c && (c.start_time !== undefined ? c.start_time : c.startTime));
        });
        var startMs = parseTimestampMs(input.started_at !== undefined ? input.started_at : input.startedAt);
        if (Number.isNaN(startMs)) {
            var validStarts = parsedStarts.filter(function (v) { return !Number.isNaN(v); });
            startMs = validStarts.length > 0 ? Math.min.apply(null, validStarts) : 0;
        }

        var seenIds = {};
        var calls = rawCalls.map(function (item, index) {
            var c = item && typeof item === "object" ? item : {};
            var baseId = c.id !== undefined && c.id !== null && String(c.id) !== "" ? String(c.id) : "call-" + (index + 1);
            var id = baseId;
            var suffix = 2;
            while (seenIds[id]) {
                id = baseId + "-" + suffix;
                suffix += 1;
            }
            seenIds[id] = true;

            var parentRaw = c.parent_id !== undefined ? c.parent_id : c.parentId;
            var parentId = parentRaw !== undefined && parentRaw !== null && String(parentRaw) !== "" ? String(parentRaw) : null;

            var type = normalizeType(c.type);
            var status = normalizeStatus(c);
            var startMsCall = parsedStarts[index];
            var explicitOffset = c.offset_ms !== undefined ? c.offset_ms : c.offsetMs;
            var offsetMs;
            if (isFiniteNumber(explicitOffset)) {
                offsetMs = Math.max(0, Number(explicitOffset));
            } else if (!Number.isNaN(startMsCall)) {
                offsetMs = Math.max(0, startMsCall - startMs);
            } else {
                offsetMs = 0;
            }
            var durationMs = Math.max(0, toNumber(c.duration_ms !== undefined ? c.duration_ms : c.durationMs, 0));
            var resolvedStartMs = startMs + offsetMs;
            var name = c.name !== undefined && String(c.name) !== "" ? String(c.name) : (c.tool_name || c.model || CALL_TYPE_LABELS[type]);
            var summary = asText(c.summary || "");
            var thinking = asText(c.thinking !== undefined ? c.thinking : (c.content && typeof c.content === "object" ? c.content.thinking : ""));
            var content = typeof c.content === "string" ? c.content : asText(c.content);
            var error = c.error !== undefined && c.error !== null ? asText(c.error) : "";
            var args = c.args !== undefined ? c.args : (c.arguments !== undefined ? c.arguments : null);
            var tokens = normalizeTokens(c);
            var ttftMs = isFiniteNumber(c.ttft_ms !== undefined ? c.ttft_ms : c.ttftMs) ? Number(c.ttft_ms !== undefined ? c.ttft_ms : c.ttftMs) : null;
            var meta = c.meta && typeof c.meta === "object" ? c.meta : {};
            var genMs = isFiniteNumber(meta.gen_ms) ? Number(meta.gen_ms) : (ttftMs !== null ? Math.max(0, durationMs - ttftMs) : null);

            var searchText = [
                name, summary, thinking, content, error, compactArgsText(args, 100000),
                type, CALL_TYPE_LABELS[type], status, CALL_STATUS_LABELS[status],
                c.model || "", c.tool_name || "", String(c.turn), String(c.step)
            ].join(" ").toLowerCase();

            return {
                id: id,
                parentId: parentId,
                type: type,
                typeLabel: CALL_TYPE_LABELS[type],
                name: String(name),
                model: asText(c.model || ""),
                toolName: asText(c.tool_name || (type === CallType.Tool ? name : "")),
                turn: Math.max(1, toInt(c.turn, 1)),
                step: Math.max(0, toInt(c.step, 0)),
                startMs: resolvedStartMs,
                startTime: formatClockMs(Math.round(resolvedStartMs)),
                startTimeIso: new Date(resolvedStartMs).toISOString(),
                offsetMs: offsetMs,
                durationMs: durationMs,
                endOffsetMs: offsetMs + durationMs,
                endMs: resolvedStartMs + durationMs,
                status: status,
                statusLabel: CALL_STATUS_LABELS[status],
                summary: summary,
                thinking: thinking,
                args: args,
                content: content,
                tokens: tokens,
                ttftMs: ttftMs,
                genMs: genMs,
                error: error || null,
                meta: meta,
                searchText: searchText,
                requestIndex: 0,
                children: [],
                raw: c
            };
        });

        var byId = {};
        calls.forEach(function (c) {
            byId[c.id] = c;
        });
        calls.forEach(function (c) {
            if (c.parentId && (c.parentId === c.id || !byId[c.parentId])) {
                c.parentId = null;
            }
            var cursor = c.parentId;
            while (cursor) {
                if (cursor === c.id) {
                    c.parentId = null;
                    cursor = null;
                } else {
                    cursor = byId[cursor] ? byId[cursor].parentId : null;
                }
            }
        });
        calls.forEach(function (c) {
            if (c.parentId) {
                byId[c.parentId].children.push(c);
            }
        });

        var modelCallsChrono = calls.filter(function (c) { return c.type === CallType.Model; }).slice();
        modelCallsChrono.sort(function (a, b) { return a.startMs - b.startMs || a.offsetMs - b.offsetMs; });
        modelCallsChrono.forEach(function (c, idx) {
            c.requestIndex = idx + 1;
        });

        var maxCallEndOffsetMs = 0;
        calls.forEach(function (c) {
            if (c.endOffsetMs > maxCallEndOffsetMs) {
                maxCallEndOffsetMs = c.endOffsetMs;
            }
        });
        var endedAtMs = parseTimestampMs(input.ended_at !== undefined ? input.ended_at : input.endedAt);
        var explicitTotalMs = toNumber(input.total_duration_ms !== undefined ? input.total_duration_ms : input.totalDurationMs, 0);
        var totalDurationMs;
        if (explicitTotalMs > 0) {
            totalDurationMs = Math.max(explicitTotalMs, maxCallEndOffsetMs);
        } else if (!Number.isNaN(endedAtMs)) {
            totalDurationMs = Math.max(endedAtMs - startMs, maxCallEndOffsetMs);
        } else {
            totalDurationMs = maxCallEndOffsetMs;
        }
        totalDurationMs = Math.round(Math.max(0, totalDurationMs) * 1000) / 1000;
        var endMs = startMs + totalDurationMs;

        var turnsMeta = [];
        if (Array.isArray(input.turns)) {
            input.turns.forEach(function (t, idx) {
                if (t && typeof t === "object" && !Array.isArray(t.events) && !Array.isArray(t.calls)) {
                    turnsMeta.push({
                        turn: toInt(t.turn, idx + 1),
                        userInput: asText(t.user_input || t.userInput || "")
                    });
                } else if (t && typeof t === "object" && (Array.isArray(t.events) || Array.isArray(t.calls))) {
                    turnsMeta.push({ turn: toInt(t.turn, idx + 1), userInput: asText(t.user_input || "") });
                }
            });
        }

        var metrics = computeMetrics(calls, turnsMeta, totalDurationMs);
        return {
            traceId: asText(input.trace_id || input.traceId || "trace"),
            title: asText(input.title || input.trace_id || "未命名对话轨迹"),
            agent: asText(input.agent || ""),
            source: input.source && typeof input.source === "object" ? input.source : {},
            turnsMeta: turnsMeta,
            startMs: startMs,
            endMs: endMs,
            totalDurationMs: totalDurationMs,
            calls: calls,
            byId: byId,
            metrics: metrics
        };
    }

    function matchesFilter(c, query, onlyErrors) {
        var qOk = !query || c.searchText.indexOf(query) !== -1;
        var errOk = !onlyErrors || c.status === CallStatus.Failed || c.status === CallStatus.Blocked;
        return qOk && errOk;
    }

    function buildRows(trace, options) {
        var opts = options || {};
        var viewMode = opts.viewMode || ViewMode.Duration;
        var query = (opts.query || "").trim().toLowerCase();
        var onlyErrors = Boolean(opts.onlyErrors);
        var filterActive = query !== "" || onlyErrors;
        var byId = trace.byId;

        var matchedIds = new Set();
        trace.calls.forEach(function (c) {
            if (matchesFilter(c, query, onlyErrors)) {
                matchedIds.add(c.id);
            }
        });

        var visibleIds = new Set(matchedIds);
        if (filterActive) {
            matchedIds.forEach(function (id) {
                var cur = byId[id];
                while (cur && cur.parentId && byId[cur.parentId]) {
                    visibleIds.add(cur.parentId);
                    cur = byId[cur.parentId];
                }
            });
        }

        function sortSiblings(list) {
            return list.slice().sort(function (a, b) {
                return a.offsetMs - b.offsetMs || a.startMs - b.startMs;
            });
        }

        var rows = [];
        if (viewMode === ViewMode.Call) {
            var flat = trace.calls.filter(function (c) { return visibleIds.has(c.id); });
            flat = sortSiblings(flat);
            flat.forEach(function (c, idx) {
                rows.push({
                    kind: RowKind.Call,
                    call: c,
                    depth: 0,
                    seq: idx + 1,
                    isContextOnly: filterActive && !matchedIds.has(c.id)
                });
            });
        } else if (viewMode === ViewMode.Turn) {
            var turnNumbers = {};
            trace.calls.forEach(function (c) {
                turnNumbers[c.turn] = true;
            });
            trace.turnsMeta.forEach(function (t) {
                turnNumbers[t.turn] = true;
            });
            var turns = Object.keys(turnNumbers).map(Number).sort(function (a, b) { return a - b; });
            turns.forEach(function (turnNo) {
                var allInTurn = trace.calls.filter(function (c) { return c.turn === turnNo; });
                var visibleInTurn = allInTurn.filter(function (c) { return visibleIds.has(c.id); });
                if (visibleInTurn.length === 0) {
                    return;
                }
                var visibleSet = new Set(visibleInTurn.map(function (c) { return c.id; }));
                var childrenMap = {};
                var roots = [];
                visibleInTurn.forEach(function (c) {
                    if (c.parentId && visibleSet.has(c.parentId) && byId[c.parentId].turn === turnNo) {
                        if (!childrenMap[c.parentId]) {
                            childrenMap[c.parentId] = [];
                        }
                        childrenMap[c.parentId].push(c);
                    } else {
                        roots.push(c);
                    }
                });
                var stats = {
                    callCount: allInTurn.length,
                    visibleCount: visibleInTurn.length,
                    modelCount: allInTurn.filter(function (c) { return c.type === CallType.Model; }).length,
                    toolCount: allInTurn.filter(function (c) { return c.type === CallType.Tool; }).length,
                    failedCount: allInTurn.filter(function (c) { return c.status === CallStatus.Failed || c.status === CallStatus.Blocked; }).length,
                    startOffsetMs: Math.min.apply(null, allInTurn.map(function (c) { return c.offsetMs; })),
                    endOffsetMs: Math.max.apply(null, allInTurn.map(function (c) { return c.endOffsetMs; }))
                };
                stats.durationMs = Math.max(0, stats.endOffsetMs - stats.startOffsetMs);
                var metaTurn = null;
                trace.turnsMeta.some(function (t) {
                    if (t.turn === turnNo) {
                        metaTurn = t;
                        return true;
                    }
                    return false;
                });
                rows.push({
                    kind: RowKind.TurnHeader,
                    turn: turnNo,
                    userInput: metaTurn ? metaTurn.userInput : "",
                    stats: stats,
                    isContextOnly: false
                });
                var visited = new Set();
                function walkTurn(nodes, depth) {
                    sortSiblings(nodes).forEach(function (c) {
                        if (visited.has(c.id)) {
                            return;
                        }
                        visited.add(c.id);
                        rows.push({
                            kind: RowKind.Call,
                            call: c,
                            depth: depth,
                            isContextOnly: filterActive && !matchedIds.has(c.id)
                        });
                        walkTurn(childrenMap[c.id] || [], depth + 1);
                    });
                }
                walkTurn(roots, 0);
            });
        } else {
            var childrenMapAll = {};
            var rootsAll = [];
            trace.calls.forEach(function (c) {
                if (!visibleIds.has(c.id)) {
                    return;
                }
                if (c.parentId && visibleIds.has(c.parentId)) {
                    if (!childrenMapAll[c.parentId]) {
                        childrenMapAll[c.parentId] = [];
                    }
                    childrenMapAll[c.parentId].push(c);
                } else {
                    rootsAll.push(c);
                }
            });
            var visitedAll = new Set();
            function walkAll(nodes, depth) {
                sortSiblings(nodes).forEach(function (c) {
                    if (visitedAll.has(c.id)) {
                        return;
                    }
                    visitedAll.add(c.id);
                    rows.push({
                        kind: RowKind.Call,
                        call: c,
                        depth: depth,
                        isContextOnly: filterActive && !matchedIds.has(c.id)
                    });
                    walkAll(childrenMapAll[c.id] || [], depth + 1);
                });
            }
            walkAll(rootsAll, 0);
        }

        return {
            rows: rows,
            matchCount: matchedIds.size,
            totalCount: trace.calls.length,
            matchedIds: matchedIds,
            visibleIds: visibleIds,
            filterActive: filterActive
        };
    }

    function computeBarGeometry(call, totalDurationMs, trackWidthPx) {
        var span = totalDurationMs > 0 ? totalDurationMs : 1;
        var leftPx = (call.offsetMs / span) * trackWidthPx;
        var exactWidthPx = (call.durationMs / span) * trackWidthPx;
        var widthPx = Math.max(2, exactWidthPx);
        var ttftRatio = null;
        if (call.ttftMs !== null && call.durationMs > 0) {
            ttftRatio = Math.min(1, Math.max(0, call.ttftMs / call.durationMs));
        }
        return {
            leftPx: leftPx,
            exactWidthPx: exactWidthPx,
            widthPx: widthPx,
            leftPct: (call.offsetMs / span) * 100,
            widthPct: (call.durationMs / span) * 100,
            endPct: Math.min(100, (call.endOffsetMs / span) * 100),
            ttftRatio: ttftRatio
        };
    }

    function niceTimeTicks(totalDurationMs, maxTicks) {
        var span = totalDurationMs > 0 ? totalDurationMs : 1000;
        var limit = maxTicks || 10;
        var candidates = [10, 20, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 15000, 30000, 60000, 120000, 300000];
        var step = candidates[candidates.length - 1];
        for (var i = 0; i < candidates.length; i++) {
            if (span / candidates[i] <= limit) {
                step = candidates[i];
                break;
            }
        }
        if (span / step > limit) {
            var power = Math.pow(10, Math.floor(Math.log10(span / limit)));
            step = Math.ceil((span / limit) / power) * power;
        }
        var ticks = [];
        for (var t = 0; t <= span + 1e-6; t += step) {
            ticks.push({ offsetMs: t, label: formatAxisLabel(t) });
        }
        if (ticks.length === 0) {
            ticks.push({ offsetMs: 0, label: "0s" });
        }
        return ticks;
    }

    function computeThroughput(call) {
        if (!call.tokens || !(call.tokens.output > 0)) {
            return null;
        }
        var basisMs = call.ttftMs !== null && call.genMs !== null ? call.genMs : call.durationMs;
        if (basisMs <= 0) {
            return null;
        }
        return {
            value: (call.tokens.output / (basisMs / 1000)).toFixed(1) + " tok/s",
            basis: call.ttftMs !== null ? "输出 Token ÷ 生成耗时" : "输出 Token ÷ 模型总时长（未单独记录首 token 延迟）"
        };
    }

    return {
        CallType: CallType,
        CallStatus: CallStatus,
        ViewMode: ViewMode,
        RowKind: RowKind,
        CALL_TYPE_LABELS: CALL_TYPE_LABELS,
        CALL_STATUS_LABELS: CALL_STATUS_LABELS,
        normalizeTrace: normalizeTrace,
        computeMetrics: computeMetrics,
        buildRows: buildRows,
        computeBarGeometry: computeBarGeometry,
        niceTimeTicks: niceTimeTicks,
        formatClockMs: formatClockMs,
        formatDurationSec: formatDurationSec,
        formatDurationCompact: formatDurationCompact,
        formatAxisLabel: formatAxisLabel,
        compactArgsText: compactArgsText,
        computeThroughput: computeThroughput
    };
}));
