# 作业五：Agent 对话轨迹图可视化

用纯原生 HTML + CSS + SVG 内联图标 + JavaScript 实现一次完整 Agent 对话的轨迹可视化工具，布局与交互对齐课程提供的 DeepSeek Harness「轨迹」页参考图。零外部 CDN、零 npm 依赖、离线可用，直接双击 `05/index.html` 或运行本地静态服务即可查看。

## 一、快速运行与依赖

### 依赖说明

- **打开页面**：任意现代浏览器（Chrome / Edge / Safari / Firefox），无需安装任何依赖，无需联网。内置示例已通过 `js/sample-data.js` 内嵌为 JS 变量，因此在 `file://` 协议直接双击打开也不会触发 `fetch` 跨域限制（已在无头 Chrome `file://` 方式下实测无异常、正常渲染 27 行调用）。
- **数据生成脚本与 Python 测试**：仅使用 Python 标准库（Python 3.9+；已在 Python 3.9.13 与 Python 3.12.16 下实测通过）。

### 运行方式（在仓库根目录执行）

方式 1：直接双击打开（无需启动服务）

```bash
open 05/index.html
```

方式 2：一键启动本地静态服务

```bash
python3 05/scripts/serve.py --port 8765
```

然后在浏览器访问 `http://127.0.0.1:8765/index.html`（也可直接使用标准库命令 `python3 -m http.server 8765 --directory 05`）。

## 二、作业要求与实现对应表

| 作业要求 | 界面位置与实现方式 | 验证测试与证据 | 截图证据 |
| --- | --- | --- | --- |
| ① 本次对话总运行时长 | 顶部第一张指标卡「总运行时长」（显示秒数与精确毫秒数），底部状态栏同步显示；计算公式见 `docs/design.md` | `test_trace_core.js`「总运行时长取 started_at/ended_at、total_duration_ms 与最晚调用结束的最大跨度」；`test_convert_audit.py` `test_total_duration_and_timestamps_from_real_audit` | `01_overview.png` 左上卡片（`1.30 秒 / 1301.3 ms`） |
| ② 本次对话轮次 | 顶部第二张指标卡「对话轮次」（如 `3 轮`，悬停显示「用户每发起一轮请求开启一个对话轮次」口径说明），同时展示模型调用次数、工具调用次数等辅助指标避免歧义 | `test_trace_core.js`「对话轮次按用户轮次 turn 统计…」；浏览器冒烟「默认加载内嵌示例的总时长/轮次/模型/工具指标卡」（`artifacts/ui_smoke_report.json`） | `01_overview.png` 显示 `3 轮`；`05_real_audit_error_detail.png` 显示单轮对话为 `1 轮` |
| ③ 每次调用的开始时间 | 每行标签右侧固定显示相对起点偏移（如 `+1.13s`），时间轴顶部有秒刻度标尺（`0s / 2s / 4s…`）；选中任意行后右侧「请求计时 → 开始时间」显示 `YYYY-MM-DD HH:MM:SS.mmm` 精确毫秒时刻 | `test_trace_core.js`「formatClockMs 输出 YYYY-MM-DD HH:MM:SS.mmm 精确毫秒格式」；浏览器冒烟「详情概览包含轮步标题、毫秒级开始时间、总时长与 Token」 | `02_detail_overview.png`（`2027-01-02 11:53:45.953`）、`05_real_audit_error_detail.png`（`2026-12-26 17:26:45.391`） |
| ④ 每次调用的持续时长 | 每条甘特条宽度按 `duration_ms / totalDurationMs` 比例绘制，条右侧（超宽时条内或左侧）直接标注持续时长；详情「请求计时 → 总时长」显示秒与毫秒 | `test_trace_core.js`「每次调用的 duration_ms 与原始输入逐项一致」「甘特几何 leftPx 与 exactWidthPx 和 start/duration 严格成比例」；浏览器冒烟实测甘特位置误差 `maxLeftErrMs = 0.031` | `01_overview.png`（`72 ms`、`49 ms`、`121 ms` 等逐条标注） |
| ⑤ 每次调用的内容或内容摘要 | 每行标签直接显示摘要（工具显示名称 + 参数 JSON + 结果摘要，模型显示输出/思考摘要文本）；右侧「概览 → 预览 / 思考」折叠区显示摘要与返回内容，「预览」标签显示完整参数与完整返回文本，「原始内容」显示完整 JSON | `test_trace_core.js`「搜索匹配名称、参数、内容与摘要…」；浏览器冒烟「预览标签展示参数与内容文本」「原始内容标签展示可解析的原始事件 JSON」 | `01_overview.png`、`05_real_audit_error_detail.png`（预览区展示真实 pytest 输出） |
| 正确反映调用时间先后关系 | 「时长」视图按物理时间轴定位并保证父在前子在后的树序；「调用」视图严格按 `startMs` 全局升序扁平编号 `#1..#N`；顶部泳道色块共用同一时间横轴 | `test_trace_core.js`「时长视图根节点与兄弟节点按 offset_ms 升序排列」「调用视图严格按开始时间扁平排序…」；浏览器冒烟「调用视图按开始时间先后扁平排序并标注序号」 | `01_overview.png`（条右端依次级联）、`03_turns_view.png` |
| 额外信息：调用类型、状态、父子关系、错误信息、模型/工具名 | 类型图标 + 颜色图例（紫模型、橙工具、青子代理、红失败/拦截）；状态文字与状态点；树形缩进连线与父子路径面包屑；红色「错误信息」区块与原始报错文本；详情显示模型名或工具名 | `test_trace_core.js`「父子调用层级深度与 children 关联正确…」「错误状态 failed 与 blocked 保留 error 信息…」；`test_convert_audit.py` `test_denied_sensitive_file_becomes_blocked_call` | `02_detail_overview.png`（父子/思考/Token/吞吐量）、`04_search_error.png`（错误信息红框）、`05_real_audit_error_detail.png` |
| 数据真实性（非手编假时间） | 一份离线多轮智能体真实执行计时轨迹 + 两份作业三 Guarded Harness 真实审计日志转换轨迹，均内嵌可选 | `test_convert_audit.py`、`test_sample_runner.py`（18 个 Python 测试全部通过，见 `artifacts/test_results.txt`） | `01_overview.png`（离线示例）、`05_real_audit_error_detail.png`（真实 DeepSeek 审计示例） |
| 参考图对齐（泳道密度条、甘特时间轴、右侧详情抽屉、请求计时字段） | 详见 [docs/design.md](docs/design.md#与-deepseek-harness-参考图的对齐设计) | 浏览器冒烟 15/15 项通过（`artifacts/ui_smoke_report.json`） | 下方全部 5 张运行截图 |

> 参考图仅作本地设计参考使用，未放入仓库，也未作为交付截图；本目录全部截图均由本页面在无头 Chrome 中真实渲染生成。

## 三、使用说明

### 数据入口

1. **加载示例数据**：页面默认已自动加载第一份内嵌示例。点击右上角下拉框可选择另外两份内置示例，再点击「**加载示例数据**」按钮加载：
   - `离线多轮智能体（3 轮 · 子代理 · 失败重试）` → `examples/sample_trace.json`
   - `真实 DeepSeek 代码修复（1 轮 · 11 步 · 审批与失败测试）` → `examples/real_model_trace.json`
   - `门禁审计演示（1 轮 · 越权拦截 · 跨进程审批恢复）` → `examples/demo_audit_trace.json`
2. **导入本地 JSON 轨迹文件**：点击右上角「**导入 JSON**」按钮选择本地 `.json` 文件。顶层格式为 `{ "trace_id": "...", "started_at": "...", "events": [...] }`（`events` 中每条含 `id`、`parent_id`、`type`、`name`、`turn`、`step`、`start_time` 或 `offset_ms`、`duration_ms`、`status`、`summary` 等）。完整字段表见 [docs/design.md](docs/design.md#轨迹-json-字段结构)。导入格式错误或缺少调用事件时页面弹出提示横幅并保留当前轨迹，不会崩溃。

### 视图切换（顶部工具栏三个按钮）

- **时长**（默认）：按统一物理时间轴（秒刻度）绘制甘特瀑布，条形位置 = `offset_ms`、宽度 = `duration_ms`，按父子关系树形缩进展示，真实反映并发、先后与间隔。顶部泳道为「输入 / 模型 / 工具（/ 子代理 / 审批）」。
- **轮次**：顶部密度概览切换为按对话轮次分泳道（每条「第 X 轮」泳道上半条为模型调用、下半条为工具与子代理调用），下方列表按对话轮次分组，组标题行显示该轮用户请求摘要、本轮跨度、模型/工具次数与失败数。点击组标题可折叠/展开该轮。
- **调用**：忽略层级缩进，把每次调用按真实开始时间先后扁平排列，左侧标注全局序号 `#1、#2…`，条形右侧标注每次调用持续时长，便于逐次对比每次调用。

### 查看、过滤与详情操作

- **点击行或泳道色块**：选中该行（蓝色高亮边框 + 条形深蓝描边）并在右侧打开详情面板；点击详情右上角「×」关闭面板，再次点击任意行重新展开。
- **详情标签页**：「概览」含来源、状态、Token、预览、思考、请求计时（开始时间 / 总时长 / 首 token 延迟 / 生成 / 吞吐量，无数据项不显示）；「预览」展示完整参数与返回内容；「原始内容」展示格式化语法高亮 JSON 并支持复制。
- **搜索框**：输入关键词实时过滤并高亮（匹配名称、参数 JSON、摘要、思考、内容、错误信息与类型/状态中文名，不区分大小写）。命中文本以黄色底纹标注；若匹配点位于截断文本后方，行尾自动追加黄色高亮的「匹配片段」标签保证可见。同时保留命中调用的父级上下文行（标注「父级」并淡化），顶部泳道非命中色块变淡、命中色块高亮描边。点击搜索框右侧「×」清空。
- **仅看异常 / 异常指标卡**：点击「仅看异常」按钮或第六张指标卡「失败 / 拦截」，只显示 `failed` 与 `blocked` 状态的调用及其父级上下文，再次点击恢复。
- **「对话」标签**：顶部切到「对话」可按用户轮次与模型步查看对话气泡流与工具卡片；点击任意工具卡片自动跳回「轨迹」并选中该调用。

## 四、示例数据来源与真实计时说明

三份示例数据的时间戳与耗时均来自真实运行或真实审计记录，没有手工编造时间：

1. **`examples/sample_trace.json`（离线多轮智能体，默认示例）**
   - 生成方式：运行 `python3 05/scripts/run_demo_agent.py`（实现见 `scripts/run_demo_agent.py:403` `OfflinePricingAgent`）。在临时目录真实创建 `src/order_pricing.py`（折扣率 `discount_rate_bps` 被误除以 `1000`）与 `src/refund.py` 及 5 个 `unittest` 用例，并在真实 SQLite 数据库 `orders.db` 中插入 20,000 行订单数据。
   - 三轮用户请求：第 1 轮跑测试与读源码定位根因；第 2 轮查数据库并派生 `code-auditor` 子代理（含子代理内部 3 次模型调用与 2 次真实检索/读文件工具调用，形成 4 级父子层级）；第 3 轮应用真实补丁并跑全部测试验收。
   - 真实失败与重试：首次全量测试真实失败（`4/5` 用例失败，子进程 `python3 -m unittest` 退出码 1）、首次 SQL 查询真实触发 `sqlite3.OperationalError: no such column: discount_bps`；随后通过查 `sqlite_master` 表结构改正 SQL 并成功查询，应用补丁后 5/5 测试通过。
   - 计时与 Token 口径：开始时刻与持续时长由 `time.perf_counter()` 对真实执行计时；模型决策由本地规则策略模型产生，不调用外部大模型 API，预填充与流式解码执行真实分词、二元词组统计与 SHA-256 链式计算（按计算预算控制本地计算量），`ttft_ms` 为预填充完成后产出首批 token 的实测时刻，`gen_ms` 为其余 token 解码的实测耗时；`tokens` 由正则分词器对真实上下文与产出文本切分计数（精确 token 片数）。内置示例实测总时长 `1301.292 ms`、3 轮、14 次模型调用、12 次工具调用、1 个子代理跨度、3 次失败调用、模型 Token 合计 `23,086`（输入 `22,598`、输出 `488`）。
2. **`examples/real_model_trace.json`（真实 DeepSeek 模型审计轨迹转换）**
   - 来源：作业三已提交的真实运行产物 `03/artifacts/real_model_audit.jsonl` 与 `03/artifacts/real_model_run.json`（模型 `deepseek-chat`，单用户任务）。由 `python3 05/scripts/convert_audit.py --audit 03/artifacts/real_model_audit.jsonl --run 03/artifacts/real_model_run.json -o 05/examples/real_model_trace.json` 生成。
   - 规模：总时长 `9320.909 ms`、1 个对话轮次、11 次模型调用（步 1–11）、12 次工具调用、1 段人工审批跨度、2 次 `run_tests` 失败（含真实 pytest `AssertionError` 输出）；模型 Token 合计 `51,309`（输入 `50,296`、输出 `1,013`），与 `real_model_run.json` 的 `usage` 完全一致（测试 `test_turn_count_step_count_and_token_usage_match_model_audit` 逐值断言）。
3. **`examples/demo_audit_trace.json`（门禁审计演示轨迹转换）**
   - 来源：`03/artifacts/demo_audit.jsonl` 与 `03/artifacts/demo_run.json`。总时长 `1389.14 ms`、1 轮、10 次模型调用、10 次工具调用，包含 `.env` 敏感文件被门禁拒绝（`decision = deny` 转为 `status = blocked`，显示拦截原因）以及跨进程恢复的审批等待子跨度（`pending` → `approved` 实测 `264.165 ms`）。

`convert_audit.py` 的审计时长口径（代码见 `scripts/convert_audit.py:92` `convert_audit`）：

- 审计日志的 `ts` 来自 `03/guarded_harness/audit.py` 写入时的 `time.time()`，是真实墙钟时间戳；`started_at` 取 `phase = start` 行的 `ts`，`total_duration_ms` = 最后一条审计记录 `ts` 减 `start` 行 `ts`。
- **工具调用时长**：Harness 只在各阶段节点写审计，工具执行未单独写开始/结束两行，因此取该 `tool_call_id` 首次 `gate` 记录时间戳到 `execute`（无执行记录则取 `complete`）记录时间戳的差值作为「门禁判定到执行完成」的真实区间；被 `gate(deny)` 拦截未执行的工具无 `execute` 记录，取 `gate` 时间戳到下一条审计记录时间戳的间隔作为判定耗时。
- **模型推理区间**：Harness 的 `model` 审计行在 smolagents 的 `on_step` 回调（即本轮模型推理加本轮工具都结束后）写入，因此单次模型推理区间重建为「上一步最后工具完成时刻（首轮为任务 `start` 时刻）→ 本步首个工具首次 `gate` 时刻」；该 `model` 审计行自身的原始时间戳保留在 `meta.audit_model_callback_ts` 中供核对，`tokens` 与 `step_index` 直接取自该 `model` 行的 `usage` 与 `step_index`。
- **工具参数真实性**：审计 JSONL 默认只存参数哈希 `args_digest`，因此转换器在无 `--checkpoint` 时不编造参数内容（如 `read_file` 的 `args` 留空 `{}`），只填入运行摘要 `test_runs` 中明确记录的 `scope`；如本机保留 Harness 检查点 JSON，可加 `--checkpoint <path>` 填入真实 `model_history` 中的工具 `arguments`（有单元测试覆盖）。

示例 JSON 与内嵌 JS 的同步命令：

```bash
python3 05/scripts/run_demo_agent.py
python3 05/scripts/convert_audit.py --audit 03/artifacts/real_model_audit.jsonl --run 03/artifacts/real_model_run.json -o 05/examples/real_model_trace.json
python3 05/scripts/convert_audit.py --audit 03/artifacts/demo_audit.jsonl --run 03/artifacts/demo_run.json -o 05/examples/demo_audit_trace.json
python3 05/scripts/build_sample_data.py
```

## 五、运行截图（本程序真实渲染）

以下截图均在 `1440 × 900` 视口（2 倍像素密度）下通过 `node 05/scripts/smoke_browser.mjs --shots` 驱动无头 Chrome 访问本地静态服务真实渲染生成：

1. **默认轨迹全景**：顶部总时长、轮次等 6 张指标卡 + 输入/模型/工具/子代理泳道密度概览 + 秒刻度标尺 + 甘特瀑布 + 默认选中详情。
   ![默认轨迹全景](artifacts/screenshots/01_overview.png)
2. **选中调用详情面板**：选中第 1 轮第 3 步模型调用，展示来源、状态、Token（输入/输出）、预览、思考与请求计时（毫秒级开始时间、总时长、首 token 延迟、生成耗时、吞吐量）。
   ![选中调用详情面板](artifacts/screenshots/02_detail_overview.png)
3. **「轮次」视图**：顶部按「第 1 轮 / 第 2 轮 / 第 3 轮」分泳道密度条，下方按对话轮次分组并显示每轮跨度与调用统计。
   ![轮次视图](artifacts/screenshots/03_turns_view.png)
4. **搜索过滤与错误高亮**：搜索「失败」命中 7/27 次调用（黄色关键词高亮与行尾匹配片段标签、保留父级上下文、泳道非命中块淡化），右侧同步展示失败工具的错误信息与请求计时。
   ![搜索过滤与错误高亮](artifacts/screenshots/04_search_error.png)
5. **真实 DeepSeek 审计示例与失败详情**：切换到真实 `deepseek-chat` 运行轨迹（1 轮、9.32 秒、51,309 Token），展示 `apply_patch` 下的人工审批子调用与失败 `run_tests` 的真实报错详情。
   ![真实审计示例与失败详情](artifacts/screenshots/05_real_audit_error_detail.png)

## 六、自动化测试与证据路径

所有测试命令在仓库根目录执行（已在 Node `v16.14.2` 与 `v22.24.0`、Python `3.9.13` 标准库 `unittest` 与 `pytest 9.2.0` 下运行通过）：

```bash
# 1. 纯逻辑核心单元测试（21 个用例，Node 16 与 Node 22 均兼容）
node 05/tests/test_trace_core.js

# 2. Python 数据转换与离线运行器测试（18 个测试方法，零第三方依赖）
python3 -m unittest discover -s 05/tests -v

# 3. 如本机有 pytest，可直接用 pytest 运行同一批测试（18 个测试）
pytest 05/tests -v

# 4. 浏览器端到端冒烟测试（15 项界面断言，需 Node 22+ 与本机 Chrome，CHROME_BIN 可指定路径）
#    加 --shots 参数会同时重新生成上述 5 张截图
node 05/scripts/smoke_browser.mjs
```

测试覆盖核对点：总时长与轮次计算、每次调用 `start_time`/`offset_ms`/`duration_ms` 与原始数据一致、甘特 `left`/`width` 与起止比例（浏览器亚像素实测最大误差 `0.031 ms`）、时间先后排序、父子层级缩进与跨度包含、错误状态与错误信息、越权拦截、空输入与异常字段不崩溃、非法 JSON 导入保留原轨迹。

证据文件：

- 各测试完整运行输出：`05/artifacts/test_results.txt`（Node 16 `21/21`、Node 22 `21/21`、`unittest` `18` 通过、`pytest` `18 passed`、浏览器冒烟 `15/15`）
- 浏览器冒烟测试结构化报告：`05/artifacts/ui_smoke_report.json`
- 目录结构与纯计算核心：`05/index.html`、`05/css/style.css`、`05/js/trace-core.js`（逻辑层，不依赖 DOM）、`05/js/app.js`（表现层）、`05/js/sample-data.js`（内嵌示例）
