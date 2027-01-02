/*
 * app.js：页面渲染与交互（泳道密度概览、甘特瀑布、三种视图、搜索高亮、右侧详情抽屉、对话视图、导入 JSON）。
 */
(function () {
    "use strict";

    var Core = window.TraceCore;
    var CallType = Core.CallType;
    var CallStatus = Core.CallStatus;
    var ViewMode = Core.ViewMode;
    var RowKind = Core.RowKind;

    var DetailAction = Object.freeze({ ShowRaw: "show-raw", CopyRaw: "copy-raw" });

    var TopTab = Object.freeze({ Chat: "chat", Trace: "trace" });
    var DetailTab = Object.freeze({ Overview: "overview", Preview: "preview", Raw: "raw" });

    var embedded = Array.isArray(window.EMBEDDED_TRACES) ? window.EMBEDDED_TRACES : [];

    var state = {
        rawTrace: null,
        trace: null,
        topTab: TopTab.Trace,
        viewMode: ViewMode.Duration,
        detailTab: DetailTab.Overview,
        selectedId: null,
        detailOpen: true,
        query: "",
        onlyErrors: false,
        sourceLabel: "内嵌示例",
        lastBuild: null,
        collapsedTurns: new Set(),
        lastRawJson: ""
    };

    function $(id) {
        return document.getElementById(id);
    }

    function escapeHtml(text) {
        return String(text === undefined || text === null ? "" : text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function escapeRegExp(text) {
        return String(text).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    }

    function highlightText(text, query) {
        var raw = String(text === undefined || text === null ? "" : text);
        var q = (query || "").trim();
        if (!q) {
            return escapeHtml(raw);
        }
        var parts = raw.split(new RegExp("(" + escapeRegExp(q) + ")", "ig"));
        return parts.map(function (part, index) {
            if (index % 2 === 1) {
                return "<mark>" + escapeHtml(part) + "</mark>";
            }
            return escapeHtml(part);
        }).join("");
    }

    function highlightJson(jsonText) {
        var escaped = String(jsonText).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        var tokenRe = /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
        return escaped.replace(tokenRe, function (match, strToken, colon, boolToken) {
            if (strToken !== undefined) {
                if (colon) {
                    return '<span class="j-key">' + strToken + "</span>" + colon;
                }
                return '<span class="j-str">' + strToken + "</span>";
            }
            if (boolToken !== undefined) {
                return '<span class="j-bool">' + boolToken + "</span>";
            }
            return '<span class="j-num">' + match + "</span>";
        });
    }

    function showBanner(message, isInfo) {
        var el = $("banner");
        if (!message) {
            el.classList.add("hidden");
            el.textContent = "";
            return;
        }
        el.textContent = message;
        el.classList.toggle("info", Boolean(isInfo));
        el.classList.remove("hidden");
    }

    function iconSvg(type, status) {
        var isErr = status === CallStatus.Failed || status === CallStatus.Blocked;
        if (type === CallType.Model) {
            var fill = isErr ? "#ef4444" : "#8b5cf6";
            return '<svg viewBox="0 0 24 24" width="14" height="14" fill="' + fill + '"><path d="M12 2.5l2.4 7.1 7.1 2.4-7.1 2.4L12 21.5l-2.4-7.1-7.1-2.4 7.1-2.4z"/></svg>';
        }
        if (type === CallType.Tool) {
            var stroke = isErr ? "#ef4444" : "#ea580c";
            return '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="' + stroke + '" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>';
        }
        if (type === CallType.Subagent) {
            return '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="#0d9488" stroke-width="2"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><path d="M10 6.5h4.5A2.5 2.5 0 0 1 17 9v5"/></svg>';
        }
        if (type === CallType.Approval) {
            return '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="#d97706" stroke-width="2"><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="m9 12 2 2 4-4"/></svg>';
        }
        return '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="#64748b" stroke-width="2"><circle cx="12" cy="12" r="8"/></svg>';
    }

    function rowTooltip(c) {
        var lines = [
            "类型：" + c.typeLabel,
            "名称：" + c.name,
            "对话位置：第 " + c.turn + " 轮 · 第 " + c.step + " 步",
            "开始时间：" + c.startTime,
            "相对起点：+" + c.offsetMs.toFixed(2) + " ms",
            "持续时长：" + c.durationMs.toFixed(2) + " ms",
            "状态：" + c.statusLabel
        ];
        var argsText = Core.compactArgsText(c.args, 600);
        if (argsText) {
            lines.push("参数：" + argsText);
        }
        if (c.summary) {
            lines.push("摘要：" + c.summary.slice(0, 300));
        }
        if (c.error) {
            lines.push("错误：" + c.error.slice(0, 300));
        }
        return lines.join("\n");
    }

    function buildGridBackground(ticks, totalMs) {
        var span = totalMs > 0 ? totalMs : 1;
        var layers = [];
        ticks.forEach(function (t) {
            if (t.offsetMs > 0) {
                var pct = (t.offsetMs / span) * 100;
                layers.push("linear-gradient(to right, rgba(148,163,184,0) " + pct + "%, rgba(148,163,184,0.2) " + pct + "%, rgba(148,163,184,0.2) calc(" + pct + "% + 1px), rgba(148,163,184,0) calc(" + pct + "% + 1px))");
            }
        });
        return layers.join(", ");
    }

    function renderMetrics() {
        var m = state.trace.metrics;
        $("mTotalDuration").textContent = Core.formatDurationSec(m.totalDurationMs);
        $("mTotalDuration").title = m.totalDurationMs.toFixed(3) + " ms";
        $("mTotalDurationSub").textContent = m.totalDurationMs.toFixed(1) + " ms · 墙钟总跨度";
        $("mTurns").textContent = m.turnCount + " 轮";
        $("mTurnsSub").textContent = "用户发起 " + m.turnCount + " 轮请求";
        $("mModelCalls").textContent = m.modelCalls + " 次";
        $("mModelSub").textContent = "平均 " + m.avgModelDurationMs.toFixed(1) + " ms / 次";
        $("mToolCalls").textContent = m.toolCalls + " 次";
        var toolSubParts = [];
        if (m.subagentCalls > 0) {
            toolSubParts.push("子代理 " + m.subagentCalls);
        }
        if (m.approvalCalls > 0) {
            toolSubParts.push("审批 " + m.approvalCalls);
        }
        $("mToolSub").textContent = toolSubParts.length > 0 ? toolSubParts.join(" · ") : "工具执行总次数";
        $("mTokens").textContent = m.totalTokens.toLocaleString("en-US");
        $("mTokensSub").textContent = "入 " + m.inputTokens.toLocaleString("en-US") + " · 出 " + m.outputTokens.toLocaleString("en-US");
        $("mAbnormal").textContent = m.abnormalCount + " 次";
        $("mAbnormalSub").textContent = state.onlyErrors ? "正在筛选异常 · 点击恢复" : (m.failedCount + " 失败 · " + m.blockedCount + " 拦截");
        $("cardAbnormal").classList.toggle("filtering", state.onlyErrors);
        $("sourceBadge").textContent = state.sourceLabel;
        $("sourceBadge").title = state.trace.title + "（" + state.trace.traceId + "）\n" + (state.trace.source.description || "");
    }

    function renderOverview(ticks, gridBg) {
        var trace = state.trace;
        var span = trace.totalDurationMs > 0 ? trace.totalDurationMs : 1;
        var build = state.lastBuild;
        var isTurnView = state.viewMode === ViewMode.Turn;
        var lanesHtml = [];

        function blockHtml(c, extraClass) {
            var geom = Core.computeBarGeometry(c, trace.totalDurationMs, 1000);
            var dimmed = build.filterActive && !build.matchedIds.has(c.id);
            var cls = "ov-block bg-" + c.type + (c.status === CallStatus.Failed || c.status === CallStatus.Blocked ? " is-error" : "");
            if (dimmed) {
                cls += " is-dimmed";
            } else if (build.filterActive && state.query.trim()) {
                cls += " is-match";
            }
            if (state.selectedId === c.id) {
                cls += " is-selected";
            }
            if (extraClass) {
                cls += " " + extraClass;
            }
            return '<div class="' + cls + '" data-ov-id="' + escapeHtml(c.id) + '" style="left:' + geom.leftPct.toFixed(4) + '%;width:max(2px,' + geom.widthPct.toFixed(4) + '%)" title="' + escapeHtml(rowTooltip(c)) + '"></div>';
        }

        var turnNums = {};
        trace.calls.forEach(function (c) { turnNums[c.turn] = true; });
        trace.turnsMeta.forEach(function (t) { turnNums[t.turn] = true; });
        var turnsSorted = Object.keys(turnNums).map(Number).sort(function (a, b) { return a - b; });

        if (isTurnView) {
            turnsSorted.forEach(function (tn) {
                var inTurn = trace.calls.filter(function (c) { return c.turn === tn; });
                var inner = inTurn.map(function (c) {
                    return blockHtml(c, "");
                }).join("");
                lanesHtml.push(
                    '<div class="ov-row ov-turn-lane"><div class="ov-label" title="第 ' + tn + ' 轮泳道（上半条：模型请求；下半条：工具/子代理/审批；红色=失败或拦截）">'
                    + '<i class="dot dot-model"></i>第 ' + tn + ' 轮<span class="ov-count">' + inTurn.length + '</span></div>'
                    + '<div class="ov-track">' + inner + "</div></div>"
                );
            });
        } else {
            var inputMarkers = "";
            turnsSorted.forEach(function (tn) {
                var inTurn = trace.calls.filter(function (c) { return c.turn === tn; });
                if (inTurn.length > 0) {
                    var first = inTurn.slice().sort(function (a, b) { return a.offsetMs - b.offsetMs; })[0];
                    var pct = (first.offsetMs / span) * 100;
                    inputMarkers += '<div class="ov-input-marker" data-ov-id="' + escapeHtml(first.id) + '" style="left:' + pct.toFixed(4) + '%" title="第 ' + tn + ' 轮输入触发首次调用 · 偏移 +' + first.offsetMs.toFixed(1) + ' ms"></div>';
                }
            });
            lanesHtml.push(
                '<div class="ov-row"><div class="ov-label" title="用户各轮输入触发时刻（蓝色竖标，点击定位该轮首次调用）">输入<span class="ov-count">' + turnsSorted.length + '</span></div>'
                + '<div class="ov-track">' + inputMarkers + "</div></div>"
            );
            var modelCalls = trace.calls.filter(function (c) { return c.type === CallType.Model; });
            lanesHtml.push(
                '<div class="ov-row"><div class="ov-label" title="模型推理调用分布（蓝紫色块，位置与宽度按真实起止时间）">'
                + '<i class="dot dot-model"></i>模型<span class="ov-count">' + modelCalls.length + '</span></div>'
                + '<div class="ov-track">' + modelCalls.map(function (c) { return blockHtml(c, ""); }).join("") + "</div></div>"
            );
            var toolCalls = trace.calls.filter(function (c) { return c.type === CallType.Tool; });
            lanesHtml.push(
                '<div class="ov-row"><div class="ov-label" title="工具调用分布（橙色块，失败/拦截为红色块）">'
                + '<i class="dot dot-tool"></i>工具<span class="ov-count">' + toolCalls.length + '</span></div>'
                + '<div class="ov-track">' + toolCalls.map(function (c) { return blockHtml(c, ""); }).join("") + "</div></div>"
            );
            if (trace.metrics.subagentCalls > 0) {
                var subCalls = trace.calls.filter(function (c) { return c.type === CallType.Subagent; });
                lanesHtml.push(
                    '<div class="ov-row"><div class="ov-label" title="子代理运行跨度（青色块）">'
                    + '<i class="dot dot-sub"></i>子代理<span class="ov-count">' + subCalls.length + '</span></div>'
                    + '<div class="ov-track">' + subCalls.map(function (c) { return blockHtml(c, ""); }).join("") + "</div></div>"
                );
            }
            if (trace.metrics.approvalCalls > 0) {
                var apCalls = trace.calls.filter(function (c) { return c.type === CallType.Approval; });
                lanesHtml.push(
                    '<div class="ov-row"><div class="ov-label" title="人工审批等待跨度（琥珀色块）">'
                    + '<i class="dot" style="background:#d97706"></i>审批<span class="ov-count">' + apCalls.length + '</span></div>'
                    + '<div class="ov-track">' + apCalls.map(function (c) { return blockHtml(c, ""); }).join("") + "</div></div>"
                );
            }
        }

        $("overviewLanes").innerHTML = lanesHtml.join("");
        $("rulerTotal").textContent = "共 " + (trace.totalDurationMs / 1000).toFixed(2) + "s";
        var rulerHtml = ticks.map(function (t) {
            var pct = (t.offsetMs / span) * 100;
            var style = "left:" + pct.toFixed(4) + "%";
            if (pct > 92) {
                style += ";transform:translateX(-100%);padding-left:0;padding-right:4px;border-left-color:transparent";
            }
            return '<div class="ruler-tick" style="' + style + '">' + escapeHtml(t.label) + "</div>";
        }).join("");
        $("rulerTrack").innerHTML = rulerHtml;
        $("rulerTrack").setAttribute("data-grid", gridBg ? "1" : "0");
    }

    function matchExtraSnippet(c, query) {
        var q = (query || "").trim().toLowerCase();
        if (!q) {
            return "";
        }
        var sources = [c.summary || "", c.error || "", c.content || "", c.thinking || "", Core.compactArgsText(c.args, 100000)];
        for (var i = 0; i < sources.length; i++) {
            var s = sources[i];
            var pos = s.toLowerCase().indexOf(q);
            if (pos !== -1) {
                var start = Math.max(0, pos - 3);
                var end = Math.min(s.length, pos + q.length + 12);
                return (start > 0 ? "…" : "") + s.slice(start, end) + (end < s.length ? "…" : "");
            }
        }
        return "";
    }

    function labelInnerHtml(c, row, query) {
        var isErr = c.status === CallStatus.Failed || c.status === CallStatus.Blocked;
        var seqPrefix = state.viewMode === ViewMode.Call ? '<span class="seq-chip">#' + row.seq + "</span>" : "";
        var inner = "";
        var plain = "";
        if (c.type === CallType.Model) {
            var mt = c.summary || c.content.slice(0, 80) || c.name;
            inner = '<span class="model-text">' + highlightText(mt, query) + "</span>";
            plain = mt;
        } else if (c.type === CallType.Tool) {
            var argsText = Core.compactArgsText(c.args, 26);
            inner = '<span class="txt-name">' + highlightText(c.name, query) + "</span>"
                + (argsText ? '<code class="txt-args">' + highlightText(argsText, query) + "</code>" : "")
                + '<span class="txt-arrow">→</span>'
                + '<span class="txt-brief">' + highlightText(c.summary || "", query) + "</span>";
            plain = c.name + " " + argsText + " " + (c.summary || "");
        } else {
            var title = c.type === CallType.Subagent ? "子代理 · " + c.name : c.name;
            inner = '<span class="txt-name">' + highlightText(title, query) + "</span>"
                + '<span class="txt-arrow">→</span>'
                + '<span class="txt-brief">' + highlightText(c.summary || "", query) + "</span>";
            plain = title + " " + (c.summary || "");
        }
        var ctx = row.isContextOnly ? '<span class="context-tag">父级</span>' : "";
        return '<div class="label-text' + (c.type === CallType.Model ? " model-text" : "") + (isErr ? " is-error-text" : "") + '">'
            + seqPrefix + inner + ctx + "</div>";
    }

    function ensureVisibleHighlights() {
        var q = state.query.trim();
        if (!q) {
            return;
        }
        var rows = $("rowsContainer").querySelectorAll(".wf-row[data-id]:not(.is-context-only)");
        Array.prototype.forEach.call(rows, function (row) {
            var lt = row.querySelector(".label-text");
            if (!lt) {
                return;
            }
            var ltRect = lt.getBoundingClientRect();
            var marks = lt.querySelectorAll("mark");
            var hasVisible = false;
            Array.prototype.forEach.call(marks, function (m) {
                var r = m.getBoundingClientRect();
                if (r.width > 0 && r.left >= ltRect.left - 1 && r.right <= ltRect.right + 1) {
                    hasVisible = true;
                }
            });
            if (hasVisible) {
                return;
            }
            var c = state.trace.byId[row.getAttribute("data-id")];
            if (!c) {
                return;
            }
            var extra = matchExtraSnippet(c, q);
            if (extra) {
                var span = document.createElement("span");
                span.className = "label-match-extra";
                span.title = "匹配片段：" + extra;
                span.innerHTML = highlightText(extra, q);
                row.querySelector(".label-cell").insertBefore(span, row.querySelector(".offset-tag"));
            }
        });
    }

    function renderWaterfall(ticks, gridBg) {
        var trace = state.trace;
        var build = state.lastBuild;
        var span = trace.totalDurationMs > 0 ? trace.totalDurationMs : 1;
        var html = [];
        var currentTurnCollapsed = false;

        build.rows.forEach(function (row) {
            if (row.kind === RowKind.TurnHeader) {
                currentTurnCollapsed = state.collapsedTurns.has(row.turn);
                var st = row.stats;
                var userBrief = row.userInput ? row.userInput.split("\n")[0] : "（无用户输入记录）";
                var failHtml = st.failedCount > 0 ? ' · <span style="color:#dc2626;font-weight:600">失败/拦截 ' + st.failedCount + '</span>' : "";
                html.push(
                    '<div class="wf-row is-turn-header" data-turn-header="' + row.turn + '" title="点击折叠/展开第 ' + row.turn + ' 轮调用">'
                    + '<span class="turn-header-badge">第 ' + row.turn + " 轮 " + (currentTurnCollapsed ? "▸" : "▾") + "</span>"
                    + '<span class="turn-header-input">' + escapeHtml(userBrief) + "</span>"
                    + '<span class="turn-header-stats">本轮跨度 ' + Core.formatDurationCompact(st.durationMs) + " · 模型 " + st.modelCount + " · 工具 " + st.toolCount + failHtml + "</span>"
                    + "</div>"
                );
                return;
            }
            if (state.viewMode === ViewMode.Turn && currentTurnCollapsed) {
                return;
            }
            var c = row.call;
            var geom = Core.computeBarGeometry(c, trace.totalDurationMs, 1000);
            var indentHtml = "";
            if (row.depth <= 0) {
                indentHtml = '<span class="tree-node-dot"></span>';
            } else {
                indentHtml = '<span class="indent-wrap">';
                for (var k = 1; k < row.depth; k++) {
                    indentHtml += '<span class="indent-unit"></span>';
                }
                indentHtml += '</span><span class="tree-elbow"></span>';
            }
            var isSel = state.selectedId === c.id;
            var rowCls = "wf-row" + (isSel ? " is-selected" : "") + (row.isContextOnly ? " is-context-only" : "");
            var trackCls = "gantt-track";
            if (state.viewMode === ViewMode.Turn && c.turn % 2 === 0) {
                trackCls += " has-turn-band-even";
            }
            var durText = Core.formatDurationCompact(c.durationMs);
            var barCls = "g-bar type-" + c.type + " status-" + c.status + (isSel ? " is-selected" : "") + (build.filterActive && row.isContextOnly ? " is-dimmed" : "");
            var ttftHtml = geom.ttftRatio !== null
                ? '<div class="ttft-marker" style="left:' + (geom.ttftRatio * 100).toFixed(2) + '%" title="首个 token 产出位置"></div>'
                : "";

            html.push(
                '<div class="' + rowCls + '" data-id="' + escapeHtml(c.id) + '" data-offset-ms="' + c.offsetMs + '" data-duration-ms="' + c.durationMs + '" data-depth="' + row.depth + '" data-type="' + c.type + '" data-status="' + c.status + '">'
                + '<div class="label-cell" title="' + escapeHtml(rowTooltip(c)) + '">'
                + indentHtml
                + '<span class="type-icon">' + iconSvg(c.type, c.status) + "</span>"
                + labelInnerHtml(c, row, state.query)
                + '<span class="offset-tag">+' + (c.offsetMs / 1000).toFixed(2) + "s</span>"
                + "</div>"
                + '<div class="' + trackCls + '" style="background-image:' + gridBg + '">'
                + '<div class="' + barCls + '" data-bar-id="' + escapeHtml(c.id) + '" style="left:' + geom.leftPct.toFixed(4) + '%;width:max(2px,' + geom.widthPct.toFixed(4) + '%)">' + ttftHtml + "</div>"
                + '<span class="bar-duration' + (c.status === CallStatus.Failed || c.status === CallStatus.Blocked ? " is-error" : "") + '" data-dur-for="' + escapeHtml(c.id) + '">' + escapeHtml(durText) + "</span>"
                + "</div></div>"
            );
        });

        $("rowsContainer").innerHTML = html.join("");
        $("emptyState").classList.toggle("hidden", build.rows.length > 0);

        var matchEl = $("matchCount");
        if (build.filterActive) {
            matchEl.classList.remove("hidden");
            matchEl.textContent = "命中 " + build.matchCount + " / " + build.totalCount;
            matchEl.title = "命中关键词/异常条件的调用数（同时保留其父级上下文行）";
        } else {
            matchEl.classList.add("hidden");
        }
        $("btnClearSearch").classList.toggle("hidden", !state.query);
        $("btnOnlyError").classList.toggle("active-filter", state.onlyErrors);

        var m = trace.metrics;
        var startClock = Core.formatClockMs(trace.startMs);
        $("footerInfo").textContent = "显示 " + build.rows.filter(function (r) { return r.kind === RowKind.Call; }).length + " / " + trace.calls.length
            + " 次调用 · 总时长 " + Core.formatDurationCompact(m.totalDurationMs)
            + " · " + m.turnCount + " 个对话轮次 · 开始时刻 " + startClock;
    }

    function positionDurationLabels() {
        var bars = $("rowsContainer").querySelectorAll(".g-bar");
        Array.prototype.forEach.call(bars, function (bar) {
            var id = bar.getAttribute("data-bar-id");
            var label = $("rowsContainer").querySelector('.bar-duration[data-dur-for="' + cssEscape(id) + '"]');
            if (!label) {
                return;
            }
            var trackWidth = bar.parentElement.clientWidth;
            var barLeft = bar.offsetLeft;
            var barWidth = bar.offsetWidth;
            var labelWidth = label.textContent.length * 6.2 + 6;
            label.classList.remove("inside-bar");
            var proposed = barLeft + barWidth + 5;
            if (proposed + labelWidth > trackWidth - 4) {
                if (barWidth >= labelWidth + 4) {
                    label.classList.add("inside-bar");
                    label.style.left = (barLeft + barWidth - labelWidth - 3) + "px";
                    label.style.right = "auto";
                } else if (barLeft - labelWidth - 5 >= 0) {
                    label.style.left = (barLeft - labelWidth - 5) + "px";
                    label.style.right = "auto";
                } else {
                    label.style.left = Math.max(2, trackWidth - labelWidth - 4) + "px";
                    label.style.right = "auto";
                }
            } else {
                label.style.left = proposed + "px";
                label.style.right = "auto";
            }
        });
    }

    function cssEscape(value) {
        if (window.CSS && typeof window.CSS.escape === "function") {
            return window.CSS.escape(value);
        }
        return String(value).replace(/"/g, '\\"');
    }

    function kvRow(key, valueHtml, mono) {
        return '<div class="kv-row"><div class="kv-key">' + escapeHtml(key) + '</div><div class="kv-val' + (mono ? " mono" : "") + '">' + valueHtml + "</div></div>";
    }

    function breadcrumbHtml(c) {
        var chain = [];
        var cur = c.parentId ? state.trace.byId[c.parentId] : null;
        var guard = 0;
        while (cur && guard < 20) {
            chain.unshift(cur);
            cur = cur.parentId ? state.trace.byId[cur.parentId] : null;
            guard += 1;
        }
        if (chain.length === 0) {
            return "";
        }
        var parts = chain.map(function (p) {
            return '<button type="button" data-select-id="' + escapeHtml(p.id) + '">' + escapeHtml(p.name) + "</button>";
        });
        return '<div class="breadcrumb">父子路径：' + parts.join(" › ") + " › <strong>" + escapeHtml(c.name) + "</strong></div>";
    }

    function childChipsHtml(c) {
        if (!c.children || c.children.length === 0) {
            return "";
        }
        var sorted = c.children.slice().sort(function (a, b) { return a.offsetMs - b.offsetMs; });
        var items = sorted.slice(0, 10).map(function (child) {
            var argsText = Core.compactArgsText(child.args, 40);
            var cls = "tool-chip" + (child.status === CallStatus.Failed || child.status === CallStatus.Blocked ? " is-failed" : "");
            return '<button type="button" class="' + cls + '" data-select-id="' + escapeHtml(child.id) + '" title="' + escapeHtml(rowTooltip(child)) + '">'
                + escapeHtml(child.typeLabel + " · " + child.name + (argsText ? " " + argsText : " · " + Core.formatDurationCompact(child.durationMs)))
                + "</button>";
        });
        return '<div class="tool-chip-list">' + items.join("") + "</div>";
    }

    function statusHtml(c) {
        return '<span class="status-dot ' + c.status + '"></span>' + escapeHtml(c.statusLabel);
    }

    function renderOverviewTab(c) {
        var sourceHtml = "";
        if (c.type === CallType.Model) {
            sourceHtml = '<button type="button" class="kv-link" data-action="show-raw">请求 #' + c.requestIndex + " ›</button>";
        } else if (c.parentId && state.trace.byId[c.parentId]) {
            var parent = state.trace.byId[c.parentId];
            sourceHtml = '<button type="button" class="kv-link" data-select-id="' + escapeHtml(parent.id) + '">' + escapeHtml(parent.name) + (parent.requestIndex ? "（请求 #" + parent.requestIndex + "）" : "") + " ›</button>";
        } else {
            sourceHtml = '<span>' + escapeHtml(c.typeLabel) + "</span>";
        }

        var html = breadcrumbHtml(c) + '<div class="kv-table">';
        html += kvRow("来源", sourceHtml, false);
        html += kvRow("类型", escapeHtml(c.typeLabel) + ' <span class="muted-note">(' + escapeHtml(c.name) + ")</span>", false);
        html += kvRow("状态", statusHtml(c), false);
        if (c.tokens) {
            html += kvRow("Token", "<strong>" + c.tokens.total + " tok</strong>" + '<span class="ms-note">输入 ' + c.tokens.input + " · 输出 " + c.tokens.output + "</span>", false);
        }
        html += "</div>";

        if (c.error) {
            html += '<div class="error-box"><div class="error-box-title">错误信息</div><pre>' + escapeHtml(c.error) + "</pre></div>";
        }

        html += '<details class="detail-section" open><summary>预览 <i class="chev">›</i></summary><div class="section-content">'
            + (c.content ? '<p class="text-block">' + escapeHtml(c.content.slice(0, 130)) + (c.content.length > 130 ? "…" : "") + "</p>" : '<div class="muted-note">（无文本输出）</div>')
            + "</div></details>";

        if (c.type === CallType.Model) {
            html += '<details class="detail-section" open><summary>思考 <i class="chev">›</i></summary><div class="section-content">'
                + (c.thinking ? '<p class="text-block">' + escapeHtml(c.thinking) + "</p>" : '<div class="muted-note">该数据源未单独记录思考文本。</div>')
                + childChipsHtml(c)
                + "</div></details>";
        } else {
            html += '<details class="detail-section"><summary>参数与返回 <i class="chev">›</i></summary><div class="section-content">'
                + '<pre class="mono-block">' + escapeHtml(JSON.stringify(c.args || {}, null, 2)) + "</pre>"
                + (c.content ? '<p class="text-block" style="margin-top:6px">' + escapeHtml(c.content.slice(0, 1200)) + (c.content.length > 1200 ? "…" : "") + "</p>" : "")
                + "</div></details>";
        }

        var throughput = Core.computeThroughput(c);
        html += '<details class="detail-section" open><summary>请求计时 <i class="chev">›</i></summary><div class="section-content"><div class="kv-table" id="requestTimingTable">';
        html += kvRow("开始时间", '<span id="timingStartValue">' + escapeHtml(c.startTime) + "</span>", true);
        html += kvRow("总时长", '<strong id="timingDurationValue">' + Core.formatDurationSec(c.durationMs) + '</strong> <span class="ms-note">' + c.durationMs.toFixed(1) + " ms</span>", true);
        if (c.ttftMs !== null) {
            html += kvRow("首 token 延迟", Core.formatDurationSec(c.ttftMs) + '<span class="ms-note">' + c.ttftMs.toFixed(1) + " ms</span>", true);
        }
        if (c.ttftMs !== null && c.genMs !== null) {
            html += kvRow("生成", Core.formatDurationSec(c.genMs) + '<span class="ms-note">' + c.genMs.toFixed(1) + " ms</span>", true);
        }
        if (throughput) {
            html += '<div class="kv-row" title="' + escapeHtml(throughput.basis) + '"><div class="kv-key">吞吐量</div><div class="kv-val mono">' + escapeHtml(throughput.value) + "</div></div>";
        }
        html += "</div></div></details>";
        return html;
    }

    function renderPreviewTab(c) {
        var html = breadcrumbHtml(c);
        if (c.error) {
            html += '<div class="error-box"><div class="error-box-title">错误信息</div><pre>' + escapeHtml(c.error) + "</pre></div>";
        }
        html += '<details class="detail-section" open><summary>调用参数 / 输入 <i class="chev">›</i></summary><div class="section-content">'
            + '<pre class="mono-block">' + escapeHtml(JSON.stringify(c.args || {}, null, 2)) + "</pre></div></details>";
        if (c.thinking) {
            html += '<details class="detail-section" open><summary>思考过程 <i class="chev">›</i></summary><div class="section-content"><p class="text-block">'
                + escapeHtml(c.thinking) + "</p></div></details>";
        }
        html += '<details class="detail-section" open><summary>内容 / 返回结果 <i class="chev">›</i></summary><div class="section-content">'
            + (c.content ? '<pre class="mono-block">' + escapeHtml(c.content) + "</pre>" : '<div class="muted-note">（无内容记录）</div>')
            + childChipsHtml(c) + "</div></details>";
        return html;
    }

    function renderRawTab(c) {
        var rawJson = JSON.stringify(c.raw, null, 2);
        state.lastRawJson = rawJson;
        return '<div class="raw-toolbar"><span>事件原始 JSON（' + (c.raw ? Object.keys(c.raw).length : 0) + " 个字段）</span>"
            + '<button type="button" class="btn btn-sm" data-action="copy-raw" id="btnCopyRaw">复制 JSON</button></div>'
            + '<pre class="json-pre" id="rawJsonPre">' + highlightJson(rawJson) + "</pre>";
    }

    function renderDetail() {
        var panel = $("detailPanel");
        var collapsedBar = $("detailCollapsedBar");
        panel.classList.toggle("hidden", !state.detailOpen);
        collapsedBar.classList.toggle("hidden", state.detailOpen);
        if (!state.detailOpen) {
            return;
        }
        var c = state.trace.byId[state.selectedId];
        if (!c) {
            $("dRoleBadge").textContent = "提示";
            $("dRoundStep").textContent = "未选择调用";
            $("detailBody").innerHTML = '<div class="empty-state">点击左侧瀑布图任意条形或顶部泳道色块，即可查看开始时间、持续时长、Token、请求计时与原始 JSON。</div>';
            return;
        }

        var roleMap = {
            model: ["助手", ""],
            tool: ["工具", "role-tool"],
            subagent: ["子代理", "role-subagent"],
            approval: ["审批", "role-approval"],
            other: ["调用", "role-other"]
        };
        var role = roleMap[c.type] || roleMap.other;
        $("dRoleBadge").textContent = role[0];
        $("dRoleBadge").className = "role-badge" + (role[1] ? " " + role[1] : "");
        $("dRoundStep").textContent = "第 " + c.turn + " 轮 · 第 " + c.step + " 步";
        $("dRoundStep").title = "轮次 = 用户第 " + c.turn + " 次请求开启的对话轮次；步 = 模型推理决策步号（该工具/子节点继承所属模型步号）；本次调用全局开始时间序号可在列表查看。";

        var tabs = document.querySelectorAll(".detail-tab");
        Array.prototype.forEach.call(tabs, function (t) {
            t.classList.toggle("active", t.getAttribute("data-dtab") === state.detailTab);
        });

        var body = $("detailBody");
        if (state.detailTab === DetailTab.Overview) {
            body.innerHTML = renderOverviewTab(c);
        } else if (state.detailTab === DetailTab.Preview) {
            body.innerHTML = renderPreviewTab(c);
        } else {
            body.innerHTML = renderRawTab(c);
        }
    }

    function renderChat() {
        var trace = state.trace;
        $("chatTitle").textContent = trace.title || "对话内容";
        var html = [];
        var turnNums = {};
        trace.calls.forEach(function (c) { turnNums[c.turn] = true; });
        trace.turnsMeta.forEach(function (t) { turnNums[t.turn] = true; });
        var turns = Object.keys(turnNums).map(Number).sort(function (a, b) { return a - b; });

        turns.forEach(function (tn) {
            var meta = null;
            trace.turnsMeta.forEach(function (t) { if (t.turn === tn) { meta = t; } });
            var userText = meta && meta.userInput ? meta.userInput : "（该轨迹未记录用户输入原文）";
            html.push('<div class="chat-turn-label">第 ' + tn + " 轮对话</div>");
            html.push('<div class="chat-msg user"><div class="msg-meta">用户 · 第 ' + tn + ' 轮</div><div class="msg-text">' + escapeHtml(userText) + "</div></div>");

            var models = trace.calls.filter(function (c) { return c.type === CallType.Model && c.turn === tn; })
                .sort(function (a, b) { return a.step - b.step || a.offsetMs - b.offsetMs; });
            models.forEach(function (m) {
                var directTools = trace.calls.filter(function (c) { return c.parentId === m.id && c.type !== CallType.Approval; });
                html.push('<div class="chat-msg assistant">');
                html.push('<div class="msg-meta">助手 · 第 ' + tn + " 轮 第 " + m.step + " 步 · " + escapeHtml(m.name) + "（耗时 " + Core.formatDurationCompact(m.durationMs) + "）</div>");
                if (m.thinking) {
                    html.push('<div class="chat-thinking">思考：' + escapeHtml(m.thinking) + "</div>");
                }
                html.push('<div class="msg-text">' + escapeHtml(m.content || m.summary) + "</div>");
                if (directTools.length > 0) {
                    html.push('<div class="chat-tools">');
                    directTools.sort(function (a, b) { return a.offsetMs - b.offsetMs; }).forEach(function (t) {
                        var failed = t.status === CallStatus.Failed || t.status === CallStatus.Blocked;
                        var stColor = failed ? "#dc2626" : "#16a34a";
                        html.push('<button type="button" class="chat-tool-card' + (failed ? " is-failed" : "") + '" data-jump-id="' + escapeHtml(t.id) + '">'
                            + '<div class="ctc-head"><span>' + escapeHtml(t.typeLabel + " · " + t.name) + '</span><span class="ctc-status" style="color:' + stColor + '">' + escapeHtml(t.statusLabel) + " · " + Core.formatDurationCompact(t.durationMs) + '</span></div>'
                            + '<div class="ctc-args">' + escapeHtml(Core.compactArgsText(t.args, 140) || t.summary) + "</div>"
                            + "</button>");
                    });
                    html.push("</div>");
                }
                html.push("</div>");
            });
        });
        $("chatScroll").innerHTML = html.join("");
    }

    function renderChrome() {
        var isTrace = state.topTab === TopTab.Trace;
        $("tabTrace").classList.toggle("active", isTrace);
        $("tabChat").classList.toggle("active", !isTrace);
        $("tracePage").classList.toggle("hidden", !isTrace);
        $("chatPage").classList.toggle("hidden", isTrace);

        var viewBtns = document.querySelectorAll(".view-btn");
        Array.prototype.forEach.call(viewBtns, function (b) {
            b.classList.toggle("active", b.getAttribute("data-view") === state.viewMode);
        });
    }

    function renderTraceParts() {
        state.lastBuild = Core.buildRows(state.trace, {
            viewMode: state.viewMode,
            query: state.query,
            onlyErrors: state.onlyErrors
        });
        var span = state.trace.totalDurationMs;
        var ticks = Core.niceTimeTicks(span, 9);
        var gridBg = buildGridBackground(ticks, span);
        renderOverview(ticks, gridBg);
        renderWaterfall(ticks, gridBg);
        positionDurationLabels();
        ensureVisibleHighlights();
    }

    function renderAll() {
        renderMetrics();
        renderChrome();
        renderTraceParts();
        renderDetail();
        renderChat();
    }

    function selectCall(id, options) {
        var opts = options || {};
        if (!state.trace || !state.trace.byId[id]) {
            return;
        }
        state.selectedId = id;
        if (opts.openDetail !== false) {
            state.detailOpen = true;
        }
        if (opts.detailTab) {
            state.detailTab = opts.detailTab;
        }
        renderTraceParts();
        renderDetail();
        if (opts.scrollToRow) {
            var rowEl = $("rowsContainer").querySelector('.wf-row[data-id="' + cssEscape(id) + '"]');
            if (rowEl && rowEl.scrollIntoView) {
                rowEl.scrollIntoView({ block: "nearest" });
            }
        }
    }

    function loadTraceObject(rawObj, label) {
        var normalized = Core.normalizeTrace(rawObj);
        state.rawTrace = rawObj;
        state.trace = normalized;
        state.query = "";
        $("searchInput").value = "";
        state.onlyErrors = false;
        state.collapsedTurns = new Set();
        state.detailTab = DetailTab.Overview;
        state.sourceLabel = label || "导入数据";
        var firstModel = normalized.calls.filter(function (c) { return c.type === CallType.Model; })
            .sort(function (a, b) { return a.offsetMs - b.offsetMs; })[0];
        state.selectedId = firstModel ? firstModel.id : (normalized.calls[0] ? normalized.calls[0].id : null);
        state.detailOpen = true;
        $("waterfallScroll").scrollTop = 0;
        $("waterfallScroll").scrollLeft = 0;
        renderAll();
    }

    function setViewMode(mode) {
        state.viewMode = mode;
        renderChrome();
        renderTraceParts();
    }

    function bindEvents() {
        $("tabTrace").addEventListener("click", function () {
            state.topTab = TopTab.Trace;
            renderChrome();
        });
        $("tabChat").addEventListener("click", function () {
            state.topTab = TopTab.Chat;
            renderChat();
            renderChrome();
        });

        var select = $("exampleSelect");
        embedded.forEach(function (item, index) {
            var opt = document.createElement("option");
            opt.value = String(index);
            opt.textContent = item.label;
            select.appendChild(opt);
        });

        $("btnLoadSample").addEventListener("click", function () {
            var idx = Number(select.value) || 0;
            var item = embedded[idx] || embedded[0];
            if (item) {
                loadTraceObject(item.trace, "内嵌示例");
                showBanner("已加载示例数据：" + item.label + "（来源：" + item.file + "）", true);
                state.topTab = TopTab.Trace;
                renderChrome();
            }
        });

        $("btnImport").addEventListener("click", function () {
            $("fileInput").click();
        });

        $("fileInput").addEventListener("change", function (evt) {
            var file = evt.target.files && evt.target.files[0];
            if (!file) {
                return;
            }
            var reader = new FileReader();
            reader.onload = function () {
                try {
                    var parsed = JSON.parse(String(reader.result));
                    var normalized = Core.normalizeTrace(parsed);
                    if (normalized.calls.length === 0) {
                        showBanner("导入的 JSON 未包含调用事件：请使用顶层 events 数组（或含 events/calls 的 turns 分组）。已保留当前轨迹。", false);
                        return;
                    }
                    loadTraceObject(parsed, "本地导入 · " + file.name);
                    showBanner("成功导入文件「" + file.name + "」：" + normalized.calls.length + " 次调用，" + normalized.metrics.turnCount + " 个对话轮次。", true);
                } catch (err) {
                    showBanner("导入失败：JSON 解析错误（" + err.message + "）。已保留当前轨迹。", false);
                }
                $("fileInput").value = "";
            };
            reader.readAsText(file, "utf-8");
        });

        document.querySelector(".view-switch").addEventListener("click", function (evt) {
            var btn = evt.target.closest("[data-view]");
            if (btn) {
                setViewMode(btn.getAttribute("data-view"));
            }
        });

        $("searchInput").addEventListener("input", function (evt) {
            state.query = evt.target.value;
            renderMetrics();
            renderTraceParts();
        });
        $("btnClearSearch").addEventListener("click", function () {
            state.query = "";
            $("searchInput").value = "";
            renderMetrics();
            renderTraceParts();
        });

        function toggleOnlyErrors() {
            state.onlyErrors = !state.onlyErrors;
            renderMetrics();
            renderTraceParts();
        }
        $("btnOnlyError").addEventListener("click", toggleOnlyErrors);
        $("cardAbnormal").addEventListener("click", toggleOnlyErrors);

        $("waterfallScroll").addEventListener("click", function (evt) {
            var ov = evt.target.closest("[data-ov-id]");
            if (ov) {
                selectCall(ov.getAttribute("data-ov-id"), { scrollToRow: true });
                return;
            }
            var header = evt.target.closest("[data-turn-header]");
            if (header) {
                var tn = Number(header.getAttribute("data-turn-header"));
                if (state.collapsedTurns.has(tn)) {
                    state.collapsedTurns.delete(tn);
                } else {
                    state.collapsedTurns.add(tn);
                }
                renderTraceParts();
                return;
            }
            var row = evt.target.closest(".wf-row[data-id]");
            if (row) {
                selectCall(row.getAttribute("data-id"));
            }
        });

        $("overviewLanes").addEventListener("click", function (evt) {
            var block = evt.target.closest("[data-ov-id]");
            if (block) {
                selectCall(block.getAttribute("data-ov-id"), { scrollToRow: true });
            }
        });

        $("btnCloseDetail").addEventListener("click", function () {
            state.detailOpen = false;
            renderDetail();
        });
        $("btnOpenDetail").addEventListener("click", function () {
            state.detailOpen = true;
            renderDetail();
            renderTraceParts();
        });

        document.querySelector(".detail-tabs").addEventListener("click", function (evt) {
            var tab = evt.target.closest("[data-dtab]");
            if (tab) {
                state.detailTab = tab.getAttribute("data-dtab");
                renderDetail();
            }
        });

        $("detailBody").addEventListener("click", function (evt) {
            var sel = evt.target.closest("[data-select-id]");
            if (sel) {
                selectCall(sel.getAttribute("data-select-id"), { scrollToRow: true });
                return;
            }
            var action = evt.target.closest("[data-action]");
            if (action) {
                var act = action.getAttribute("data-action");
                if (act === DetailAction.ShowRaw) {
                    state.detailTab = DetailTab.Raw;
                    renderDetail();
                } else if (act === DetailAction.CopyRaw) {
                    copyText(state.lastRawJson, function () {
                        action.textContent = "已复制";
                        setTimeout(function () {
                            if (action.isConnected) {
                                action.textContent = "复制 JSON";
                            }
                        }, 1200);
                    });
                }
            }
        });

        $("chatScroll").addEventListener("click", function (evt) {
            var card = evt.target.closest("[data-jump-id]");
            if (card) {
                state.topTab = TopTab.Trace;
                renderChrome();
                selectCall(card.getAttribute("data-jump-id"), { scrollToRow: true });
            }
        });

        window.addEventListener("resize", function () {
            positionDurationLabels();
        });
    }

    function copyText(text, done) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(done, function () {
                fallbackCopy(text, done);
            });
        } else {
            fallbackCopy(text, done);
        }
    }

    function fallbackCopy(text, done) {
        var ta = document.createElement("textarea");
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        try {
            document.execCommand("copy");
        } catch (e) {
            // 忽略剪贴板权限异常，界面仍保留原始 JSON 可手动复制。
        }
        document.body.removeChild(ta);
        done();
    }

    function init() {
        bindEvents();
        if (embedded.length > 0) {
            loadTraceObject(embedded[0].trace, "内嵌示例");
        } else {
            loadTraceObject({ trace_id: "empty", events: [], turns: [] }, "空轨迹");
        }
        window.__appReady = true;
    }

    window.__traceApp = {
        loadTraceObject: loadTraceObject,
        selectCall: selectCall,
        setViewMode: setViewMode,
        setTopTab: function (tab) { state.topTab = tab; renderChrome(); },
        setDetailTab: function (tab) { state.detailTab = tab; renderDetail(); },
        setSearch: function (q) { state.query = q || ""; $("searchInput").value = state.query; renderMetrics(); renderTraceParts(); },
        setOnlyErrors: function (flag) { state.onlyErrors = Boolean(flag); renderMetrics(); renderTraceParts(); },
        getState: function () {
            return {
                viewMode: state.viewMode,
                selectedId: state.selectedId,
                selectedCall: state.trace && state.selectedId ? state.trace.byId[state.selectedId] : null,
                metrics: state.trace ? state.trace.metrics : null,
                build: state.lastBuild,
                totalDurationMs: state.trace ? state.trace.totalDurationMs : 0
            };
        }
    };

    init();
}());
