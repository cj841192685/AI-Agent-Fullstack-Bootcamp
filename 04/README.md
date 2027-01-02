# 作业四：pi 项目长期记忆与混合检索 RAG

本作业包含两道题，沿用 `login_demo` 会话场景。代码在课程 `pi` 工具运行时与 LlamaIndex 示例的基础上补齐更新、删除、项目过滤和端到端验收；没有直接提交课程原样代码。

## 一、目录

```text
task1_memory/
  pi/                 pi Agent 工程、受治理记忆工具、Vitest 单测
  initial_workspace/  演示起点的会话测试与测试说明
  workspace/          演示后的工作区（测试已迁移到 tests/auth/）
  memory/             持久化 OKF 长期记忆（含 index.md、log.md）
  scripts/run_demo.py 第一题端到端验证
task2_rag/
  src/                BGE Embedding、向量/BM25 索引、RRF、DeepSeek 调用
  tests/              离线单测
  initial_corpus/     30 分钟原始资料
  corpus/             演示后的资料（已改为 20 分钟）
  storage/            最终落盘的向量索引、BM25 索引和 manifest
  scripts/run_demo.py 第二题端到端验证
scripts/render_terminal.py  将真实命令输出渲染成验收图（字体跨平台解析，见下）
scripts/test_render_terminal.py  截图字体解析与降级单测
artifacts/            6 张验收图、原始运行日志与 summary.json、测试日志
```

## 二、第一题：pi 长期记忆

### 工具与治理

基于 pi 的 `ToolRegistry`、`PolicyEngine`、`ToolRuntime` 实现三件工具（写入与更新共用 `memory_remember`，同一 `id` 为更新）：

| 动作 | 工具 | 风险与权限 |
|---|---|---|
| 写入、更新 | `memory_remember` | `risk=write`，`memory:write`，需人工审批 |
| 按项目查找并读取 | `memory_recall`（支持 `project` 过滤、`id` 读全文） | `risk=read`，`memory:read` |
| 删除 | `memory_forget` | `risk=write`，`memory:write`，需人工审批 |

三个工具都注册进 `ToolRegistry`，受 RBAC、白名单和路径契约约束，写入与删除同步维护 `index.md`、`log.md`，并通过 `ToolRuntime` 落审计。概念元数据带有 `project`、`sources` 和 `status`，正文记录文件 SHA-256 与实际测试结果。

### 验证结果

1. 读取 `tests/test_session.py` 与 `docs/testing-guide.md`，保存测试路径、运行命令、来源和哈希；返回实际落盘路径 `task1_memory/memory/concepts/login-test-entry.md`。
2. 新 Node 进程模拟全新会话：按 `project="login_demo"` 查询命中 1 条，按 `project="pay_demo"` 查询为 0；读全文后核对测试文件存在且哈希一致。
3. 测试迁移到 `tests/auth/test_session.py`，同步修改 `docs/testing-guide.md` 与 `docs/faq.md`，新命令 `python -m pytest tests/auth/test_session.py -q` 跑出 `3 passed`；同一概念 `created=false` 更新，来源列表只剩新测试路径。
4. 删除临时概念：第一次 `deleted=true`，重复删除 `deleted=false`；主概念保留，`log.md` 同时有 Creation、Update、Deletion。

### 三张验收图

![建库结果](artifacts/task1/01_建库结果.png)

![查询对比与回答](artifacts/task1/02_查询对比与回答.png)

![更新后的回答](artifacts/task1/03_更新后的回答.png)

## 三、第二题：向量与关键词混合检索 RAG

### 实现

- 真实 Embedding：`BAAI/bge-small-zh-v1.5`（fastembed/ONNX，本地 512 维，非模拟向量）。
- 同一批节点建立两路索引：LlamaIndex `VectorStoreIndex`（`SimpleVectorStore` 落盘为 `default__vector_store.json`）与 BM25（`bm25.pkl` 落盘）。初始共 9 份资料、30 个分块节点，样例和来源写入 `storage/manifest.json`。
- 查询「登录会话的有效期是多少分钟？」时，分别输出向量、BM25 和 RRF 混合的前 5 条结果与来源。RRF 权重为 BGE `0.7`、BM25 `0.3`，只按名次融合，不直接相加不同量纲分数。
- RRF 前 5 条证据交给真实 DeepSeek 模型（接口模型名 `deepseek-chat`）回答，程序校验引用编号不越界。
- 更新为 20 分钟后清空并重建存储目录，重新从磁盘加载两路索引。四项检查均为 `true`：旧 30 分钟节点 ID 不存在、BM25 节点不含 30 分钟、向量 docstore 不含 30 分钟、manifest 哈希与当前资料一致。

真实模型结果（完整 usage 与模型返回值见 `artifacts/task2/summary.json`）：

- 更新前：登录会话有效期 **30 分钟**；
- 更新后：登录会话有效期 **20 分钟**，引用 `docs/session-rules.md` 的新有效期条目。

### 三张验收图

![建库结果](artifacts/task2/01_建库结果.png)

![三路查询对比与回答](artifacts/task2/02_查询对比与回答.png)

![更新后的回答](artifacts/task2/03_更新后的回答.png)

## 四、测试与运行

### 已执行测试

| 测试 | 结果 | 日志 |
|---|---|---|
| pi TypeScript 类型检查 `npm run check` | 通过 | `artifacts/typecheck_task1.log.txt` |
| pi Vitest 全量单测 `npm test` | 16 个文件，130 passed | `artifacts/tests_task1_typescript.log.txt` |
| 第一题工作区测试 `pytest tests` | 3 passed | `artifacts/tests_workspace.log.txt` |
| 第二题离线单测 `pytest task2_rag/tests` | 5 passed | `artifacts/tests_task2_python.log.txt` |
| 截图字体跨平台单测 `pytest scripts/test_render_terminal.py` | 4 passed | 测试函数见 `scripts/test_render_terminal.py` |

### 截图字体解析（`scripts/render_terminal.py`）

按优先级解析可用字体路径：显式参数 `font_path` → 环境变量 `RENDER_TERMINAL_FONT` → `CJK_FONT_CANDIDATES` 候选列表（macOS PingFang/冬青黑体/华文黑体，Linux Noto Sans CJK、文泉驿微黑/正黑、Droid Sans Fallback，取第一个 `os.path.isfile` 为真的路径）。若全部不存在或传入路径不可用，降级到 PIL `ImageFont.load_default(size=...)` 继续渲染，不抛 `FileNotFoundError` 中断。跨平台分支证据：`test_resolve_cjk_font_picks_macos_path`、`test_resolve_cjk_font_picks_linux_noto_path`、`test_resolve_cjk_font_honors_env_and_explicit_path`、`test_render_terminal_falls_back_without_chinese_font`（mock `os.path.isfile` 覆盖 macOS、Linux Noto、环境变量/显式参数优先级及无中文字体降级）。

### 复现命令

依赖：Node `>=22.19`、Python `>=3.12`、`uv`。API Key 只通过环境变量传入，项目文件不保存任何 Key。

```bash
cd 04
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r task2_rag/requirements.txt

cd task1_memory/pi
npm ci
npm run check
npm test
cd ../..

# 第一题端到端演示（使用当前 shell 的 node，要求 >=22.19）
.venv/bin/python task1_memory/scripts/run_demo.py

# 第二题离线单测与截图字体跨平台单测
PYTHONPATH=task2_rag .venv/bin/python -m pytest task2_rag/tests scripts/test_render_terminal.py -q

# 第二题真实 Embedding + 真实模型演示
DEEPSEEK_API_KEY=... PYTHONPATH=task2_rag .venv/bin/python task2_rag/scripts/run_demo.py
```

演示脚本每次从 `initial_workspace` 和 `initial_corpus` 重建起点，可以重复执行。仓库中的 `memory/`、`task1_memory/workspace/` 和 `task2_rag/storage/` 是最近一次成功演示后的产物。
