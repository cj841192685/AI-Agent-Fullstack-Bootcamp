/*
 * 端到端浏览器冒烟测试与截图脚本（零 npm 依赖，需 Node 22+ 的全局 WebSocket/fetch 与本机 Chrome/Chromium）。
 * 用法：
 *   node 05/scripts/smoke_browser.mjs           # 运行界面断言并写出 artifacts/ui_smoke_report.json
 *   node 05/scripts/smoke_browser.mjs --shots   # 同时重新生成 artifacts/screenshots/ 下 5 张运行截图
 * 环境变量 CHROME_BIN 可指定 Chrome/Chromium 可执行文件路径。
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const WANT_SHOTS = process.argv.includes("--shots");

const MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png"
};

function findChrome() {
    if (process.env.CHROME_BIN) {
        return process.env.CHROME_BIN;
    }
    const candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium"
    ];
    for (const candidate of candidates) {
        if (fs.existsSync(candidate)) {
            return candidate;
        }
    }
    throw new Error("未找到 Chrome/Chromium，请通过 CHROME_BIN 指定可执行文件路径");
}

function startStaticServer() {
    const server = http.createServer((req, res) => {
        const urlPath = decodeURIComponent((req.url || "/").split("?")[0]);
        const rel = urlPath === "/" ? "index.html" : urlPath.replace(/^\/+/, "");
        const filePath = path.resolve(ROOT, rel);
        if (!filePath.startsWith(ROOT) || !fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
            res.writeHead(404);
            res.end("not found");
            return;
        }
        res.writeHead(200, { "Content-Type": MIME[path.extname(filePath)] || "application/octet-stream" });
        fs.createReadStream(filePath).pipe(res);
    });
    return new Promise((resolve) => {
        server.listen(0, "127.0.0.1", () => {
            resolve({ server, port: server.address().port });
        });
    });
}

async function main() {
    const chromeBin = findChrome();
    const { server, port } = await startStaticServer();
    const profileDir = fs.mkdtempSync(path.join(os.tmpdir(), "hw5-smoke-profile-"));
    const chrome = spawn(chromeBin, [
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-dev-shm-usage",
        `--user-data-dir=${profileDir}`,
        "--remote-debugging-port=0",
        "--window-size=1440,900",
        "about:blank"
    ], { stdio: ["ignore", "pipe", "pipe"], detached: true });

    let stderrBuf = "";
    const browserWsUrl = await new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error("等待 Chrome DevTools 超时：" + stderrBuf)), 20000);
        chrome.stderr.on("data", (chunk) => {
            stderrBuf += chunk.toString();
            const m = stderrBuf.match(/DevTools listening on (ws:\/\/[^\s]+)/);
            if (m) {
                clearTimeout(timer);
                resolve(m[1]);
            }
        });
        chrome.on("exit", (code) => {
            clearTimeout(timer);
            reject(new Error("Chrome 提前退出：" + code));
        });
    });

    const debugPort = new URL(browserWsUrl).port;
    let pageTarget = null;
    for (let i = 0; i < 50; i++) {
        const targets = await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json();
        pageTarget = targets.find((t) => t.type === "page");
        if (pageTarget && pageTarget.webSocketDebuggerUrl) {
            break;
        }
        await new Promise((r) => setTimeout(r, 100));
    }

    const ws = new WebSocket(pageTarget.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
        ws.addEventListener("open", resolve, { once: true });
        ws.addEventListener("error", reject, { once: true });
    });

    let nextId = 1;
    const pending = new Map();
    const exceptions = [];
    ws.addEventListener("message", (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.id && pending.has(msg.id)) {
            const item = pending.get(msg.id);
            pending.delete(msg.id);
            if (msg.error) {
                item.reject(new Error(JSON.stringify(msg.error)));
            } else {
                item.resolve(msg.result);
            }
        } else if (msg.method === "Runtime.exceptionThrown") {
            exceptions.push(msg.params.exceptionDetails.text || "unknown exception");
        }
    });

    function send(method, params = {}) {
        const id = nextId++;
        return new Promise((resolve, reject) => {
            pending.set(id, { resolve, reject });
            ws.send(JSON.stringify({ id, method, params }));
        });
    }

    async function evaluate(expression) {
        const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
        if (r.exceptionDetails) {
            throw new Error("页面脚本执行异常：" + JSON.stringify(r.exceptionDetails));
        }
        return r.result.value;
    }

    const results = [];
    function check(name, condition, detail) {
        results.push({ name, passed: Boolean(condition), detail: detail === undefined ? null : detail });
        if (!condition) {
            console.error("FAIL:", name, detail);
        }
    }

    const shotsDir = path.join(ROOT, "artifacts", "screenshots");
    async function capture(filename) {
        await new Promise((r) => setTimeout(r, 160));
        const res = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
        fs.mkdirSync(shotsDir, { recursive: true });
        fs.writeFileSync(path.join(shotsDir, filename), Buffer.from(res.data, "base64"));
    }

    try {
        await send("Page.enable");
        await send("Runtime.enable");
        await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 2, mobile: false });
        await send("Page.navigate", { url: `http://127.0.0.1:${port}/index.html` });
        for (let i = 0; i < 60; i++) {
            if (await evaluate("Boolean(window.__appReady)")) {
                break;
            }
            await new Promise((r) => setTimeout(r, 100));
        }

        const m0 = await evaluate("({ texts: ['mTotalDuration','mTurns','mModelCalls','mToolCalls'].map(id => document.getElementById(id).textContent), state: window.__traceApp.getState().metrics })");
        check("默认加载内嵌示例的总时长/轮次/模型/工具指标卡", m0.texts[1] === "3 轮" && m0.texts[2] === "14 次" && m0.texts[3] === "12 次" && m0.state.totalDurationMs > 1000, m0.texts);

        await capture("01_overview.png");

        const geomCheck = await evaluate(`(() => {
            const rows = Array.from(document.querySelectorAll('.wf-row[data-id]'));
            const trackW = rows[0].querySelector('.gantt-track').clientWidth;
            const totalMs = window.__traceApp.getState().totalDurationMs;
            let maxLeftErrMs = 0;
            for (const r of rows) {
                const off = Number(r.getAttribute('data-offset-ms'));
                const bar = r.querySelector('.g-bar');
                const trackEl = bar.parentElement;
                const barLeftPx = bar.getBoundingClientRect().left - (trackEl.getBoundingClientRect().left + trackEl.clientLeft);
                const actualMs = barLeftPx / trackW * totalMs;
                maxLeftErrMs = Math.max(maxLeftErrMs, Math.abs(actualMs - off));
            }
            return { rowCount: rows.length, maxLeftErrMs: Math.round(maxLeftErrMs * 1000) / 1000, trackW };
        })()`);
        check("甘特条横向位置与真实开始偏移成比例（亚像素误差换算 < 0.2 ms）", geomCheck.rowCount === 27 && geomCheck.maxLeftErrMs < 0.2, geomCheck);

        // 点击「轮次」视图按钮
        await evaluate(`document.querySelector('.view-btn[data-view="turn"]').click()`);
        const turnView = await evaluate(`({
            active: document.querySelector('.view-btn.active').getAttribute('data-view'),
            headers: document.querySelectorAll('.wf-row.is-turn-header').length,
            callRows: document.querySelectorAll('.wf-row[data-id]').length,
            ovTurnLanes: document.querySelectorAll('.ov-turn-lane').length
        })`);
        check("轮次视图按对话轮次分组且顶部按轮次分泳道", turnView.active === "turn" && turnView.headers === 3 && turnView.callRows === 27 && turnView.ovTurnLanes === 3, turnView);
        await evaluate(`window.__traceApp.selectCall(window.EMBEDDED_TRACES[0].trace.events.find(e => e.type === 'model' && e.turn === 1 && e.step === 3).id)`);
        await capture("03_turns_view.png");

        // 点击「调用」视图按钮
        await evaluate(`document.querySelector('.view-btn[data-view="call"]').click()`);
        const callView = await evaluate(`(() => {
            const rows = Array.from(document.querySelectorAll('.wf-row[data-id]'));
            const offsets = rows.map(r => Number(r.getAttribute('data-offset-ms')));
            const sorted = offsets.every((v, i) => i === 0 || v >= offsets[i - 1]);
            return { active: document.querySelector('.view-btn.active').getAttribute('data-view'), rows: rows.length, sorted, firstSeq: rows[0].querySelector('.seq-chip').textContent };
        })()`);
        check("调用视图按开始时间先后扁平排序并标注序号", callView.active === "call" && callView.rows === 27 && callView.sorted && callView.firstSeq === "#1", callView);
        await evaluate(`document.querySelector('.view-btn[data-view="duration"]').click()`);

        // 详情面板三个标签
        await evaluate(`window.__traceApp.selectCall(window.EMBEDDED_TRACES[0].trace.events.find(e => e.type === 'model' && e.turn === 1 && e.step === 3).id)`);
        const ovDetail = await evaluate(`({
            header: document.getElementById('dRoundStep').textContent,
            start: document.getElementById('timingStartValue').textContent,
            dur: document.getElementById('timingDurationValue').textContent,
            bodyText: document.getElementById('detailBody').innerText,
            fits: document.getElementById('detailBody').scrollHeight <= document.getElementById('detailBody').clientHeight + 1
        })`);
        check("详情概览包含轮步标题、毫秒级开始时间、总时长与 Token", /第 1 轮 · 第 3 步/.test(ovDetail.header)
            && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}$/.test(ovDetail.start)
            && ovDetail.dur.includes("秒") && ovDetail.bodyText.includes("Token") && ovDetail.fits, ovDetail);
        await capture("02_detail_overview.png");

        await evaluate(`document.querySelector('.detail-tab[data-dtab="raw"]').click()`);
        const rawOk = await evaluate(`JSON.parse(document.getElementById('rawJsonPre').textContent).type === 'model'`);
        check("原始内容标签展示可解析的原始事件 JSON", rawOk === true);
        await evaluate(`document.querySelector('.detail-tab[data-dtab="preview"]').click()`);
        check("预览标签展示参数与内容文本", await evaluate(`document.getElementById('detailBody').innerText.includes('调用参数')`));
        await evaluate(`document.querySelector('.detail-tab[data-dtab="overview"]').click()`);

        // 搜索过滤与高亮
        await evaluate(`(() => {
            const input = document.getElementById('searchInput');
            input.value = '失败';
            input.dispatchEvent(new Event('input', { bubbles: true }));
        })()`);
        const searchRes = await evaluate(`(() => {
            const nonCtx = Array.from(document.querySelectorAll('.wf-row[data-id]:not(.is-context-only)'));
            const everyVisibleMark = nonCtx.every(r => Array.from(r.querySelectorAll('mark')).some(m => {
                const b = m.getBoundingClientRect();
                const box = m.closest('.label-match-extra') || m.closest('.label-text');
                const br = box.getBoundingClientRect();
                return b.width > 0 && b.left >= br.left - 1 && b.right <= br.right + 1;
            }));
            return {
                badge: document.getElementById('matchCount').textContent,
                rows: document.querySelectorAll('.wf-row[data-id]').length,
                everyVisibleMark,
                contextRows: document.querySelectorAll('.wf-row.is-context-only').length
            };
        })()`);
        check("搜索「失败」过滤行、保留父级上下文并逐行可见高亮", searchRes.badge === "命中 7 / 27" && searchRes.rows === 8 && searchRes.everyVisibleMark && searchRes.contextRows >= 1, searchRes);
        await evaluate(`(() => {
            const raw = window.EMBEDDED_TRACES[0].trace;
            window.__traceApp.selectCall(raw.events.find(e => e.type === 'tool' && e.status === 'failed').id);
            document.getElementById('waterfallScroll').scrollTop = 0;
        })()`);
        await capture("04_search_error.png");
        await evaluate(`document.getElementById('btnClearSearch').click()`);

        // 仅看异常按钮
        await evaluate(`document.getElementById('btnOnlyError').click()`);
        const onlyErrCount = await evaluate(`document.querySelectorAll('.wf-row[data-id]').length`);
        check("「仅看异常」按钮过滤失败与拦截调用", onlyErrCount >= 3, onlyErrCount);
        await evaluate(`document.getElementById('btnOnlyError').click()`);

        // 对话标签切换与跳转回轨迹
        await evaluate(`document.getElementById('tabChat').click()`);
        const chatVisible = await evaluate(`!document.getElementById('chatPage').classList.contains('hidden') && document.querySelectorAll('.chat-msg.user').length === 3`);
        check("顶部「对话」标签展示多轮对话内容", chatVisible === true);
        await evaluate(`document.querySelector('#chatScroll [data-jump-id]').click()`);
        const jumped = await evaluate(`({
            traceVisible: !document.getElementById('tracePage').classList.contains('hidden'),
            selectedType: window.__traceApp.getState().selectedCall.type
        })`);
        check("点击对话中的工具卡片跳回轨迹并定位该调用", jumped.traceVisible && jumped.selectedType === "tool", jumped);

        // 通过文件输入框导入自定义 JSON 与非法 JSON
        const importCustom = await evaluate(`(async () => {
            const custom = {
                trace_id: "custom-import-test",
                started_at: "2027-01-01T10:00:00.000+08:00",
                events: [
                    { id: "u1", type: "model", name: "demo-llm", turn: 1, step: 1, start_time: "2027-01-01T10:00:00.100+08:00", duration_ms: 200, status: "completed", summary: "首轮模型" },
                    { id: "u2", type: "tool", name: "bash", turn: 1, step: 1, parent_id: "u1", start_time: "2027-01-01T10:00:00.300+08:00", duration_ms: 50, status: "failed", error: "boom" },
                    { id: "u3", type: "model", name: "demo-llm", turn: 2, step: 1, start_time: "2027-01-01T10:00:01.000+08:00", duration_ms: 150, status: "completed", summary: "次轮模型" }
                ]
            };
            const dt = new DataTransfer();
            dt.items.add(new File([JSON.stringify(custom)], "custom.json", { type: "application/json" }));
            const input = document.getElementById('fileInput');
            input.files = dt.files;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            await new Promise(r => setTimeout(r, 150));
            return {
                turns: document.getElementById('mTurns').textContent,
                dur: document.getElementById('mTotalDuration').textContent,
                banner: document.getElementById('banner').textContent
            };
        })()`);
        check("导入本地 JSON 文件后按新数据计算轮次与总时长", importCustom.turns === "2 轮" && importCustom.dur.includes("1.15"), importCustom);

        const importBad = await evaluate(`(async () => {
            const dt = new DataTransfer();
            dt.items.add(new File(["{broken json"], "bad.json", { type: "application/json" }));
            const input = document.getElementById('fileInput');
            input.files = dt.files;
            input.dispatchEvent(new Event('change', { bubbles: true }));
            await new Promise(r => setTimeout(r, 150));
            return {
                banner: document.getElementById('banner').textContent,
                turns: document.getElementById('mTurns').textContent
            };
        })()`);
        check("导入非法 JSON 给出错误提示且不破坏当前轨迹", importBad.banner.includes("导入失败") && importBad.turns === "2 轮", importBad);

        // 加载示例数据按钮恢复默认示例并截取真实审计示例
        await evaluate(`(() => {
            const sel = document.getElementById('exampleSelect');
            sel.value = String(window.EMBEDDED_TRACES.findIndex(x => x.key === 'real_model'));
            document.getElementById('btnLoadSample').click();
        })()`);
        await evaluate(`(() => {
            const real = window.EMBEDDED_TRACES.find(x => x.key === 'real_model').trace;
            window.__traceApp.selectCall(real.events.find(e => e.type === 'tool' && e.status === 'failed').id, { scrollToRow: true });
        })()`);
        const realLoaded = await evaluate(`({ turns: document.getElementById('mTurns').textContent, tokens: document.getElementById('mTokens').textContent })`);
        check("「加载示例数据」按钮切换到真实 DeepSeek 审计示例", realLoaded.turns === "1 轮" && realLoaded.tokens === "51,309", realLoaded);
        await capture("05_real_audit_error_detail.png");

        check("浏览器运行期间零未捕获异常", exceptions.length === 0, exceptions);
    } finally {
        ws.close();
        try {
            process.kill(-chrome.pid, "SIGKILL");
        } catch (e) {
        }
        server.close();
        await new Promise((r) => setTimeout(r, 300));
        try {
            fs.rmSync(profileDir, { recursive: true, force: true, maxRetries: 3 });
        } catch (e) {
        }
    }

    const passed = results.filter((r) => r.passed).length;
    const report = {
        command: `node 05/scripts/smoke_browser.mjs${WANT_SHOTS ? " --shots" : ""}`,
        chrome: chromeBin,
        total: results.length,
        passed,
        failed: results.length - passed,
        results
    };
    fs.mkdirSync(path.join(ROOT, "artifacts"), { recursive: true });
    fs.writeFileSync(path.join(ROOT, "artifacts", "ui_smoke_report.json"), JSON.stringify(report, null, 2) + "\n", "utf-8");
    console.log(`UI 冒烟测试：${passed}/${results.length} 项通过`);
    if (passed !== results.length) {
        process.exitCode = 1;
    }
}

main().catch((err) => {
    console.error(err);
    process.exitCode = 1;
});
