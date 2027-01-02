# 对话轨迹可视化设计说明

本文说明轨迹 JSON 字段结构、统计口径、指标公式与参考图对齐设计。运行方式、使用入口与要求对应关系见 [../README.md](../README.md)。

## 术语与统计口径

- **轮（对话轮次，Turn）**：用户每向智能体发起一次请求，开启一个对话轮次，轮号从 1 开始递增。本次对话的总轮次 = 用户发起的对话轮数。实现见 `05/js/trace-core.js` 的 `computeMetrics`（取调用 `turn` 去重计数与 `turns` 元数据长度的较大值，保证单轮轨迹显示为「1 轮」）。卡片与标题悬停提示均写明该口径。
- **步（推理步，Step）**：每个对话轮次内，模型每完成一次推理决策（返回思考文本、回复内容或一组工具调用决策）记为一步，步号 `step` 在该轮内从 1 开始。某次模型决策发起的工具调用、审批子调用继承该模型决策的 `step`；工具调用详情标题因此显示所属模型的「第 X 轮 · 第 Y 步」，同时在「来源」行显示该模型是全局第几次模型请求（`requestIndex`，对应参考图的「请求 #17」）。
- **调用（Call / Event）**：轨迹瀑布图中的一行独立执行记录，对应一条 `type` 明确的记录（模型请求、工具执行、子代理跨度或人工审批跨度），通过 `parent_id` 关联父调用。
- **父子关系**：`parent_id` 指向产生该子调用的模型调用或父工具调用；子代理内部模型与工具调用的 `parent_id` 指向子代理跨度 `id`。构建行树时会剔除自引用、缺失父级与循环引用（`05/js/trace-core.js` `normalizeTrace`），保证任意导入数据都能终止遍历。

## 指标与几何计算公式

所有计算集中在纯逻辑模块 `05/js/trace-core.js`（不操作 DOM，可在 Node 直接测试）：

| 指标 | 计算规则 | 代码锚点 | 验证测试 |
| --- | --- | --- | --- |
| 总运行时长 `totalDurationMs` | 有 `total_duration_ms` 时取 `max(total_duration_ms, 所有调用最大 endOffsetMs)`；否则取 `max(ended_at - started_at, 所有调用最大 endOffsetMs)`。保证时间轴覆盖所有条形右端不截断 | `js/trace-core.js:285` `normalizeTrace` | `test_trace_core.js`「总运行时长取 started_at/ended_at…」 |
| 对话轮次 `turnCount` | 调用 `turn` 去重数与 `turns` 元数据长度的较大值 | `js/trace-core.js:229` `computeMetrics` | `test_trace_core.js`「对话轮次按用户轮次 turn 统计…」 |
| 甘特左偏移与宽度 | `leftPct = offset_ms / totalDurationMs × 100%`；`exactWidthPx = duration_ms / totalDurationMs × trackWidthPx`；渲染宽度取 `max(2px, exactWidthPx)` 保证亚毫秒调用可见 | `js/trace-core.js:624` `computeBarGeometry` | `test_trace_core.js`「甘特几何 leftPx 与 exactWidthPx…」、浏览器实测 `maxLeftErrMs = 0.031` |
| 模型 Token 总量 | 所有 `type = model` 调用的 `tokens.total` 求和（子代理汇总跨度不重复计入） | `js/trace-core.js:229` `computeMetrics` | `test_trace_core.js`「模型/工具/子代理/审批与 Token 统计…」 |
| 首 token 延迟与生成耗时 | 仅当数据含 `ttft_ms` 时显示「首 token 延迟」与「生成」（`duration_ms - ttft_ms`）；离线示例取自实测 `meta.gen_ms` | `js/app.js:528` `renderOverviewTab` | `test_sample_runner.py` `test_model_ttft_and_generation_time_sum_to_duration` |
| 吞吐量 | `tokens.output ÷ 生成耗时`（无 `ttft_ms` 时退化为 `tokens.output ÷ 总时长`，界面悬停注明口径） | `js/trace-core.js:669` `computeThroughput` | `test_trace_core.js`「computeThroughput 区分生成耗时与总时长口径」 |
| 开始时间显示格式 | 本地时区 `YYYY-MM-DD HH:MM:SS.mmm`（精确到毫秒） | `js/trace-core.js:108` `formatClockMs` | `test_trace_core.js`「formatClockMs 输出…」 |

说明：JSON 中的 `start_time` 为精确到毫秒的 ISO 8601 带时区字符串（如 `2026-12-26T17:26:44.260+08:00`）；亚毫秒级偏移以数值字段 `offset_ms` 与 `duration_ms` 为准，界面归一化优先使用数值 `offset_ms`，避免字符串毫秒截断丢失小数位。

## 轨迹 JSON 字段结构

顶层对象：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `schema_version` | string | 结构版本，当前为 `"1.0"` |
| `trace_id` | string | 本次对话唯一标识 |
| `title` / `agent` | string | 轨迹标题与智能体/模型运行器说明（可选） |
| `started_at` / `ended_at` | string | 对话开始与结束的 ISO 8601 时间戳（支持 `+08:00` 或 `Z`） |
| `total_duration_ms` | number | 总运行时长（毫秒）；缺省时按上表规则由 `ended_at` 与调用区间推算 |
| `source` | object | 可选，记录数据来源 `kind`、`description`、`duration_rule`（时长计算口径） |
| `turns` | array | 可选，对话轮次元数据 `[{ turn, user_input, started_at, ended_at, duration_ms }]`，用于「轮次」分组标题与「对话」页用户气泡 |
| `events` | array | 调用记录数组（导入也兼容 `calls` 字段或 `turns[].events` 嵌套数组） |

`events` 中每条调用的字段（与 `js/trace-core.js` 的 `CallType`、`CallStatus` 枚举对应）：

| 字段 | 类型 / 枚举 | 必填性 | 含义 |
| --- | --- | --- | --- |
| `id` | string | 是 | 调用唯一标识（重复时自动改名去重） |
| `parent_id` | string \| null | 是 | 父调用 `id`，根调用为 `null` |
| `type` | `model` / `tool` / `subagent` / `approval` / `other` | 是 | 调用类型枚举，未知值归为 `other` |
| `name` | string | 是 | 模型名称或工具名称 |
| `turn` / `step` | number | 是 | 对话轮号与轮内推理步号（缺省分别为 1 和 0） |
| `start_time` | string | 是 | 绝对开始时间（ISO 8601；也兼容 epoch 秒或毫秒数值；与 `offset_ms` 至少提供其一） |
| `offset_ms` | number | 是 | 相对 `started_at` 的毫秒偏移，决定甘特条横向位置 |
| `duration_ms` | number | 是 | 持续时长（毫秒），决定甘特条宽度与总时长显示 |
| `status` | `completed` / `failed` / `blocked` / `pending` | 是 | 调用状态枚举（兼容 `success`/`ok`/`error`/`denied` 等同义值映射） |
| `summary` | string | 建议 | 一句话内容摘要（显示在行标签与搜索索引中） |
| `thinking` | string | 可选 | 模型思考过程文本（详情「思考」折叠区） |
| `args` | object | 可选 | 调用参数对象（工具显示紧凑 JSON，详情「预览/原始内容」展示完整内容） |
| `content` | string | 可选 | 模型输出正文、工具返回结果或子代理结论文本 |
| `tokens` | object \| null | 可选 | `{ "input": 数, "output": 数, "total": 数 }`（兼容 `input_tokens` 等键名） |
| `ttft_ms` | number \| null | 可选 | 首 token 延迟毫秒数，缺省或 `null` 时详情不展示该行 |
| `error` | string \| null | 可选 | 错误信息，非空时在详情顶部显示红色「错误信息」区块 |
| `model` / `tool_name` | string | 可选 | 模型名称或工具名称冗余字段（搜索索引包含） |
| `meta` | object | 可选 | 来源扩展字段（如 `tool_call_id`、`exit_code`、`gen_ms`、`audit_model_callback_ts`） |

归一化与异常边界：`normalizeTrace` 对负数 `duration_ms` 截为 0、字符串数字转数值、空 `events` 或 `{}` 返回空轨迹（界面显示空态提示不崩溃）、导入非法 JSON 时弹出错误横幅并保留原轨迹。

## 与 DeepSeek Harness 参考图的对齐设计

课程提供的参考图为 DeepSeek Harness「轨迹」页截图（仅作本地布局参考使用，参考图文件不放入本仓库，仓库中的截图全部由本程序真实渲染生成）。对齐点如下：

1. **顶部标签与工具栏**：左上「对话」「轨迹」两个标签，「轨迹」蓝色下划线选中（「对话」标签可点击切换到真实对话气泡视图）；工具栏左侧为「时长 / 轮次 / 调用」三个切换按钮，右侧为搜索框（`05/index.html`、`js/app.js:781` `bindEvents`）。与参考图一致地保留「搜索内容关键词并高亮」交互，并补充命中计数徽标与「仅看异常」按钮。
2. **多泳道密度概览条**：概览区与下方甘特图共用同一横向时间轴与刻度（`05/js/app.js:178` `renderOverview`）：
   - 「输入」泳道用蓝色竖标标出每个对话轮次首次调用的触发时刻（点击定位该轮首次调用）；
   - 「模型」泳道用蓝紫色块按真实 `[offset_ms, offset_ms + duration_ms]` 绘制；
   - 「工具」泳道用橙色块绘制，失败与门禁拦截的工具用红色块；
   - 存在子代理或审批跨度时自动增加「子代理」（青色）或「审批」（琥珀色）泳道；
   - 「轮次」视图下顶部概览自动切换为按对话轮次分泳道（每个轮次一条泳道，上半条模型、下半条工具与子代理），直接满足「轮次视图按对话轮次分泳道/分组」的要求。
3. **瀑布甘特列表**：左侧固定宽度行标签显示树形缩进连线、类型图标（模型为紫色星形、工具为扳手、子代理为节点方块、审批为盾牌）、工具名与参数 JSON 摘要、箭头与结果摘要（对应参考图 `write {"file_path": ...} → ...` 的行内格式）以及相对起点偏移（`+0.07s`）；右侧时间轴绘制横向甘特条，条右方直接标注持续时长（失败调用为红色文字），模型条内白色细线标出首 token 位置。失败与拦截调用整条标红（拦截为红斜纹）；选中行带左侧 3px 蓝色竖条、整行蓝色细边框与淡蓝底色，甘特条带深蓝描边（对齐参考图选中态）。
4. **右侧详情抽屉**：标题栏为角色标签（模型显示紫色「助手」标签）+「第 X 轮 · 第 Y 步」+ 右侧关闭「×」按钮；下方为「概览 / 预览 / 原始内容」三个标签页（对应参考图「概述 / 预览 / 原始内容」）：
   - 「概览」：`来源`（如 `请求 #3 ›`）、`状态`（已完成 / 失败 / 已拦截）、`Token`（总数与输入输出拆分）、红色错误信息区、可折叠的「预览」「思考」（含子调用预览按钮）与「请求计时」区块。「请求计时」字段顺序对齐参考图：开始时间、总时长（秒 + 毫秒）、首 token 延迟（有数据时）、生成（有数据时）、吞吐量（`tok/s`）。
   - 「预览」：完整参数 JSON、思考过程、完整内容 / 工具返回文本与子调用跳转按钮。
   - 「原始内容」：格式化并语法高亮的原始事件 JSON，支持一键复制。
