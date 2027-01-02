/* 本文件由 scripts/build_sample_data.py 自动生成，内嵌示例数据与 examples/*.json 一致。 */
(function (root) {
    var traces = [
  {
    "key": "sample",
    "label": "离线多轮智能体（3 轮 · 子代理 · 失败重试）",
    "file": "examples/sample_trace.json",
    "trace": {
      "schema_version": "1.0",
      "trace_id": "offline-pricing-fix",
      "title": "订单折扣缺陷定位、数据核对与修复（离线多轮智能体）",
      "agent": "OfflinePricingAgent（本地规则策略模型 + 真实工具执行）",
      "started_at": "2027-01-02T11:53:45.714+08:00",
      "ended_at": "2027-01-02T11:53:47.016+08:00",
      "total_duration_ms": 1301.292,
      "source": {
        "kind": "offline_runner",
        "description": "scripts/run_demo_agent.py 在临时目录真实创建源码与测试文件、生成含 20,000 行订单的 SQLite 数据库；模型决策由本地规则策略模型产生（预填充词组打分 + 分词流式解码均为真实 CPU 计算），工具调用执行真实子进程 unittest、真实 SQL 查询、正则检索与文件补丁，所有时间戳与耗时由系统时钟实测。",
        "duration_rule": "所有调用的开始时间与持续时长由 time.perf_counter() 对真实执行过程计时得到；首 token 延迟与生成耗时取自本地模型预填充与流式解码实测。"
      },
      "turns": [
        {
          "turn": 1,
          "user_input": "订单会员折扣好像算错了：100 元订单打 85 折后金额不对。请先跑测试复现问题、读取源码定位根因，这一轮先不要修改代码。",
          "started_at": "2027-01-02T11:53:45.714+08:00",
          "duration_ms": 359.258,
          "ended_at": "2027-01-02T11:53:46.073+08:00"
        },
        {
          "turn": 2,
          "user_input": "核对一下订单库里的折扣字段到底是什么单位，再顺便排查项目里其它模块有没有同样的换算错误。",
          "started_at": "2027-01-02T11:53:46.074+08:00",
          "duration_ms": 640.97,
          "ended_at": "2027-01-02T11:53:46.714+08:00"
        },
        {
          "turn": 3,
          "user_input": "按核对后的口径修复 src/order_pricing.py，同时修掉 src/refund.py 的同样问题，跑全部测试确认通过后给我结论。",
          "started_at": "2027-01-02T11:53:46.715+08:00",
          "duration_ms": 300.837,
          "ended_at": "2027-01-02T11:53:47.015+08:00"
        }
      ],
      "events": [
        {
          "id": "m-1",
          "parent_id": null,
          "seq": 1,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 1,
          "step": 1,
          "start_time": "2027-01-02T11:53:45.714+08:00",
          "offset_ms": 0.187,
          "duration_ms": 71.558,
          "status": "completed",
          "summary": "先复现测试失败并读取计价实现。",
          "thinking": "先运行全部单元测试拿到失败证据，同时读取计价源码与测试断言对照。（上下文关注：100、85、user、折扣、换算）",
          "args": {},
          "content": "先复现测试失败并读取计价实现。",
          "tokens": {
            "input": 61,
            "output": 15,
            "total": 76
          },
          "ttft_ms": 46.308,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 25.249,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-2",
          "parent_id": "m-1",
          "seq": 2,
          "type": "tool",
          "name": "run_tests",
          "turn": 1,
          "step": 1,
          "start_time": "2027-01-02T11:53:45.786+08:00",
          "offset_ms": 71.827,
          "duration_ms": 48.643,
          "status": "failed",
          "summary": "4/5 测试失败（exit_code=1）",
          "thinking": "",
          "args": {
            "scope": "all"
          },
          "content": "test_full_price_10000_bps (tests.test_pricing.PricingBoundaryTests) ... FAIL\ntest_refund_discount_consistent (tests.test_pricing.PricingRegressionTests) ... FAIL\ntest_zero_rate_is_free (tests.test_pricing.PricingRegressionTests) ... ok\ntest_member_85_discount (tests.test_pricing.PricingTargetTests) ... FAIL\ntest_member_90_discount (tests.test_pricing.PricingTargetTests) ... FAIL\n\n======================================================================\nFAIL: test_full_price_10000_bps (tests.test_pricing.PricingBoundaryTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 17, in test_full_price_10000_bps\n    self.assertEqual(member_price(5000, 10000), 5000)\nAssertionError: 50000 != 5000\n\n======================================================================\nFAIL: test_refund_discount_consistent (tests.test_pricing.PricingRegressionTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 25, in test_refund_discount_consistent\n    self.assertEqual(discount_saving(10000, 8500), 1500)\nAssertionError: -75000 != 1500\n\n======================================================================\nFAIL: test_member_85_discount (tests.test_pricing.PricingTargetTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 9, in test_member_85_discount\n    self.assertEqual(member_price(10000, 8500), 8500)\nAssertionError: 85000 != 8500\n\n======================================================================\nFAIL: test_member_90_discount (tests.test_pricing.PricingTargetTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 12, in test_member_90_discount\n    self.assertEqual(member_price(20000, 9000), 18000)\nAssertionError: 180000 != 18000\n\n----------------------------------------------------------------------\nRan 5 tests in 0.000s\n\nFAILED (failures=4)",
          "tokens": null,
          "ttft_ms": null,
          "error": "unittest failed with exit_code=1（4 个失败用例）",
          "tool_name": "run_tests"
        },
        {
          "id": "t-3",
          "parent_id": "m-1",
          "seq": 3,
          "type": "tool",
          "name": "read_file",
          "turn": 1,
          "step": 1,
          "start_time": "2027-01-02T11:53:45.835+08:00",
          "offset_ms": 120.62,
          "duration_ms": 0.154,
          "status": "completed",
          "summary": "6 行 · sha256 385f86b3",
          "thinking": "",
          "args": {
            "path": "src/order_pricing.py"
          },
          "content": "\"\"\"订单计价模块。\"\"\"\n\n\ndef member_price(amount_cents: int, discount_rate_bps: int) -> int:\n    \"\"\"按折扣率（万分比，如 8500 表示 85 折）计算折后应付金额，单位分。\"\"\"\n    return amount_cents * discount_rate_bps // 1000\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "read_file"
        },
        {
          "id": "m-4",
          "parent_id": null,
          "seq": 4,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 1,
          "step": 2,
          "start_time": "2027-01-02T11:53:45.835+08:00",
          "offset_ms": 120.796,
          "duration_ms": 81.985,
          "status": "completed",
          "summary": "单独执行 target 范围测试确认目标用例失败。",
          "thinking": "测试输出显示 4/5 测试失败（exit_code=1），源码里 discount_rate_bps 被 // 1000 换算，疑似把万分比当成了千分比。再单独跑 target 范围确认目标用例。（上下文关注：FAIL、test_pricing、tests、call、in）",
          "args": {},
          "content": "单独执行 target 范围测试确认目标用例失败。",
          "tokens": {
            "input": 755,
            "output": 18,
            "total": 773
          },
          "ttft_ms": 46.289,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 35.696,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-5",
          "parent_id": "m-4",
          "seq": 5,
          "type": "tool",
          "name": "run_tests",
          "turn": 1,
          "step": 2,
          "start_time": "2027-01-02T11:53:45.917+08:00",
          "offset_ms": 202.849,
          "duration_ms": 35.466,
          "status": "failed",
          "summary": "2/2 测试失败（exit_code=1）",
          "thinking": "",
          "args": {
            "scope": "target"
          },
          "content": "test_member_85_discount (tests.test_pricing.PricingTargetTests) ... FAIL\ntest_member_90_discount (tests.test_pricing.PricingTargetTests) ... FAIL\n\n======================================================================\nFAIL: test_member_85_discount (tests.test_pricing.PricingTargetTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 9, in test_member_85_discount\n    self.assertEqual(member_price(10000, 8500), 8500)\nAssertionError: 85000 != 8500\n\n======================================================================\nFAIL: test_member_90_discount (tests.test_pricing.PricingTargetTests)\n----------------------------------------------------------------------\nTraceback (most recent call last):\n  File \"/private/var/folders/65/_nbxtd8x66g8pfwnl8hn9w0w0000gn/T/hw5_agent_ws_84p7x3ak/tests/test_pricing.py\", line 12, in test_member_90_discount\n    self.assertEqual(member_price(20000, 9000), 18000)\nAssertionError: 180000 != 18000\n\n----------------------------------------------------------------------\nRan 2 tests in 0.000s\n\nFAILED (failures=2)",
          "tokens": null,
          "ttft_ms": null,
          "error": "unittest failed with exit_code=1（2 个失败用例）",
          "tool_name": "run_tests"
        },
        {
          "id": "m-6",
          "parent_id": null,
          "seq": 6,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 1,
          "step": 3,
          "start_time": "2027-01-02T11:53:45.953+08:00",
          "offset_ms": 238.422,
          "duration_ms": 120.934,
          "status": "completed",
          "summary": "根因已定位：src/order_pricing.py 的 member_price 用 `amount_cents * discount_rate_bps // 1000` 计算折后应付，而 discount_rate_bps 是万分比（8500 = 85 折），除数应为 10000。当前 // 1000 把折后金额放大了 10 倍（10000 分算成 100000 分），测试复现 4/5 测试失败（exit_code=1）。本轮未修改源码。",
          "thinking": "target 测试确认失败（2/2 测试失败（exit_code=1）），源码 `return amount_cents * discount_rate_bps // 1000` 把万分比按千分比换算，85 折（8500）被放大 10 倍成 8.5 倍金额。按要求本轮只定位不改代码。（上下文关注：tests、test_pricing、FAIL、in、call）",
          "args": {},
          "content": "根因已定位：src/order_pricing.py 的 member_price 用 `amount_cents * discount_rate_bps // 1000` 计算折后应付，而 discount_rate_bps 是万分比（8500 = 85 折），除数应为 10000。当前 // 1000 把折后金额放大了 10 倍（10000 分算成 100000 分），测试复现 4/5 测试失败（exit_code=1）。本轮未修改源码。",
          "tokens": {
            "input": 1328,
            "output": 97,
            "total": 1425
          },
          "ttft_ms": 46.31,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 74.623,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "m-7",
          "parent_id": null,
          "seq": 7,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 2,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.074+08:00",
          "offset_ms": 359.462,
          "duration_ms": 68.004,
          "status": "completed",
          "summary": "查询订单库折扣字段分布。",
          "thinking": "查询订单表折扣分布，先按常见列名 discount_bps 统计各折扣档位订单量。（上下文关注：tests、test_pricing、FAIL、in、call）",
          "args": {},
          "content": "查询订单库折扣字段分布。",
          "tokens": {
            "input": 1481,
            "output": 12,
            "total": 1493
          },
          "ttft_ms": 46.35,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 21.654,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-8",
          "parent_id": "m-7",
          "seq": 8,
          "type": "tool",
          "name": "sqlite_query",
          "turn": 2,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.142+08:00",
          "offset_ms": 427.621,
          "duration_ms": 0.431,
          "status": "failed",
          "summary": "SQL 执行失败：no such column: discount_bps",
          "thinking": "",
          "args": {
            "sql": "SELECT discount_bps, COUNT(*) FROM orders GROUP BY discount_bps LIMIT 5"
          },
          "content": "",
          "tokens": null,
          "ttft_ms": null,
          "error": "OperationalError: no such column: discount_bps",
          "tool_name": "sqlite_query"
        },
        {
          "id": "m-9",
          "parent_id": null,
          "seq": 9,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 2,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.142+08:00",
          "offset_ms": 428.092,
          "duration_ms": 71.583,
          "status": "completed",
          "summary": "查询 sqlite_master 获取 orders 真实表结构。",
          "thinking": "数据库返回真实错误 `OperationalError: no such column: discount_bps`，说明列名不叫 discount_bps，先查 sqlite_master 获取建表语句。（上下文关注：tests、test_pricing、FAIL、in、call）",
          "args": {},
          "content": "查询 sqlite_master 获取 orders 真实表结构。",
          "tokens": {
            "input": 1534,
            "output": 12,
            "total": 1546
          },
          "ttft_ms": 46.289,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 25.294,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-10",
          "parent_id": "m-9",
          "seq": 10,
          "type": "tool",
          "name": "sqlite_query",
          "turn": 2,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.214+08:00",
          "offset_ms": 499.729,
          "duration_ms": 0.244,
          "status": "completed",
          "summary": "返回 1 行（前 30 行内）· 列：sql",
          "thinking": "",
          "args": {
            "sql": "SELECT sql FROM sqlite_master WHERE name = 'orders'"
          },
          "content": "sql\nCREATE TABLE orders (id INTEGER PRIMARY KEY, amount_cents INTEGER, discount_rate_bps INTEGER)",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "sqlite_query"
        },
        {
          "id": "m-11",
          "parent_id": null,
          "seq": 11,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 2,
          "step": 3,
          "start_time": "2027-01-02T11:53:46.214+08:00",
          "offset_ms": 500.001,
          "duration_ms": 72.812,
          "status": "completed",
          "summary": "按真实列名 discount_rate_bps 重新统计订单分布。",
          "thinking": "建表语句确认列名为 discount_rate_bps：CREATE TABLE orders (id INTEGER PRIMARY KEY, amount_cents INTEGER, discount_rate_bps INTEGER)，重新按正确列名聚合。（上下文关注：tests、test_pricing、FAIL、tool、in）",
          "args": {},
          "content": "按真实列名 discount_rate_bps 重新统计订单分布。",
          "tokens": {
            "input": 1592,
            "output": 15,
            "total": 1607
          },
          "ttft_ms": 46.344,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 26.468,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-12",
          "parent_id": "m-11",
          "seq": 12,
          "type": "tool",
          "name": "sqlite_query",
          "turn": 2,
          "step": 3,
          "start_time": "2027-01-02T11:53:46.287+08:00",
          "offset_ms": 572.888,
          "duration_ms": 2.696,
          "status": "completed",
          "summary": "返回 5 行（前 30 行内）· 列：discount_rate_bps, order_count",
          "thinking": "",
          "args": {
            "sql": "SELECT discount_rate_bps, COUNT(*) AS order_count FROM orders GROUP BY discount_rate_bps ORDER BY order_count DESC"
          },
          "content": "discount_rate_bps | order_count\n10000 | 4000\n9000 | 4000\n8500 | 4000\n8000 | 4000\n7500 | 4000",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "sqlite_query"
        },
        {
          "id": "m-13",
          "parent_id": null,
          "seq": 13,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 2,
          "step": 4,
          "start_time": "2027-01-02T11:53:46.290+08:00",
          "offset_ms": 575.631,
          "duration_ms": 80.825,
          "status": "completed",
          "summary": "派生 code-auditor 子代理并行排查其它模块的折扣换算。",
          "thinking": "订单分布显示主流档位为 8500、9000 等千位整数，印证万分比口径；接着派子代理排查其它源码模块是否有同样错误。（上下文关注：tests、test_pricing、FAIL、tool、discount_rate_bps）",
          "args": {},
          "content": "派生 code-auditor 子代理并行排查其它模块的折扣换算。",
          "tokens": {
            "input": 1663,
            "output": 22,
            "total": 1685
          },
          "ttft_ms": 46.325,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 34.5,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-14",
          "parent_id": "m-13",
          "seq": 14,
          "type": "tool",
          "name": "delegate_task",
          "turn": 2,
          "step": 4,
          "start_time": "2027-01-02T11:53:46.371+08:00",
          "offset_ms": 656.513,
          "duration_ms": 238.19,
          "status": "completed",
          "summary": "子代理排查完成，确认 src/refund.py 存在同源 bps 换算错误并返回结论",
          "thinking": "",
          "args": {
            "subagent": "code-auditor",
            "task": "排查其它模块是否存在相同的 bps 换算错误"
          },
          "content": "子代理完成排查并返回结论文本，子代理内部模型与工具调用见其子节点。",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "delegate_task",
          "meta": {
            "child_subagent": "code-auditor"
          }
        },
        {
          "id": "sub-15",
          "parent_id": "t-14",
          "seq": 15,
          "type": "subagent",
          "name": "code-auditor",
          "turn": 2,
          "step": 4,
          "start_time": "2027-01-02T11:53:46.371+08:00",
          "offset_ms": 656.517,
          "duration_ms": 238.166,
          "status": "completed",
          "summary": "子代理完成源码影响面排查 · 3 步 · 结论：排查结论：src/order_pricing.py 与 src/refund.py 都把 dis…",
          "thinking": "",
          "args": {
            "task": "排查其它模块是否存在相同的 bps 换算错误",
            "subagent": "code-auditor"
          },
          "content": "排查结论：src/order_pricing.py 与 src/refund.py 都把 discount_rate_bps（万分比）除以 1000，正确除数应为 10000；src/refund.py 的 discount_saving 存在同样的换算错误。",
          "tokens": {
            "input": 5381,
            "output": 93,
            "total": 5474
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "model_calls": 3,
            "tool_calls": 2
          }
        },
        {
          "id": "m-16",
          "parent_id": "sub-15",
          "seq": 16,
          "type": "model",
          "name": "code-auditor-local",
          "turn": 2,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.371+08:00",
          "offset_ms": 656.518,
          "duration_ms": 73.208,
          "status": "completed",
          "summary": "先检索折扣换算表达式，再读取可疑模块确认上下文。",
          "thinking": "在源码目录检索所有 bps 折扣换算与除以 1000 的写法，确认影响面。（上下文关注：tests、test_pricing、FAIL、tool、discount_rate_bps）",
          "args": {},
          "content": "先检索折扣换算表达式，再读取可疑模块确认上下文。",
          "tokens": {
            "input": 1688,
            "output": 24,
            "total": 1712
          },
          "ttft_ms": 46.3,
          "error": null,
          "model": "code-auditor-local",
          "meta": {
            "gen_ms": 26.909,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-17",
          "parent_id": "m-16",
          "seq": 17,
          "type": "tool",
          "name": "search_code",
          "turn": 2,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.444+08:00",
          "offset_ms": 729.787,
          "duration_ms": 0.55,
          "status": "completed",
          "summary": "命中 2 处：src/order_pricing.py, src/refund.py",
          "thinking": "",
          "args": {
            "pattern": "discount_rate_bps\\s*\\*|//\\s*1000",
            "path": "src"
          },
          "content": "src/order_pricing.py:6: return amount_cents * discount_rate_bps // 1000\nsrc/refund.py:6: paid = amount_cents * discount_rate_bps // 1000",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "search_code"
        },
        {
          "id": "m-18",
          "parent_id": "sub-15",
          "seq": 18,
          "type": "model",
          "name": "code-auditor-local",
          "turn": 2,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.445+08:00",
          "offset_ms": 730.364,
          "duration_ms": 77.632,
          "status": "completed",
          "summary": "读取 src/refund.py 核对退款换算公式。",
          "thinking": "检索结果显示：命中 2 处：src/order_pricing.py, src/refund.py，需要读取退款模块确认是否同样把万分比当成千分比。（上下文关注：tests、test_pricing、FAIL、discount_rate_bps、tool）",
          "args": {},
          "content": "读取 src/refund.py 核对退款换算公式。",
          "tokens": {
            "input": 1787,
            "output": 16,
            "total": 1803
          },
          "ttft_ms": 46.373,
          "error": null,
          "model": "code-auditor-local",
          "meta": {
            "gen_ms": 31.258,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-19",
          "parent_id": "m-18",
          "seq": 19,
          "type": "tool",
          "name": "read_file",
          "turn": 2,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.522+08:00",
          "offset_ms": 808.056,
          "duration_ms": 0.105,
          "status": "completed",
          "summary": "7 行 · sha256 bd92d103",
          "thinking": "",
          "args": {
            "path": "src/refund.py"
          },
          "content": "\"\"\"退款差价试算模块。\"\"\"\n\n\ndef discount_saving(amount_cents: int, discount_rate_bps: int) -> int:\n    \"\"\"计算订单享受的优惠金额（原价减去折后应付），用于退优惠差价。\"\"\"\n    paid = amount_cents * discount_rate_bps // 1000\n    return amount_cents - paid\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "read_file"
        },
        {
          "id": "m-20",
          "parent_id": "sub-15",
          "seq": 20,
          "type": "model",
          "name": "code-auditor-local",
          "turn": 2,
          "step": 3,
          "start_time": "2027-01-02T11:53:46.522+08:00",
          "offset_ms": 808.188,
          "duration_ms": 86.428,
          "status": "completed",
          "summary": "排查结论：src/order_pricing.py 与 src/refund.py 都把 discount_rate_bps（万分比）除以 1000，正确除数应为 10000；src/refund.py 的 discount_saving 存在同样的换算错误。",
          "thinking": "读取结果确认 refund_amount 是否含 // 1000：True，与计价模块同属万分比误除 1000 的问题。（上下文关注：tests、discount_rate_bps、test_pricing、tool、FAIL）",
          "args": {},
          "content": "排查结论：src/order_pricing.py 与 src/refund.py 都把 discount_rate_bps（万分比）除以 1000，正确除数应为 10000；src/refund.py 的 discount_saving 存在同样的换算错误。",
          "tokens": {
            "input": 1906,
            "output": 53,
            "total": 1959
          },
          "ttft_ms": 46.341,
          "error": null,
          "model": "code-auditor-local",
          "meta": {
            "gen_ms": 40.087,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "m-21",
          "parent_id": null,
          "seq": 21,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 2,
          "step": 5,
          "start_time": "2027-01-02T11:53:46.609+08:00",
          "offset_ms": 894.711,
          "duration_ms": 105.644,
          "status": "completed",
          "summary": "核对结论：订单库真实字段是 discount_rate_bps（单位万分比），分布集中在 8500（85 折）、9000（9 折）等档位；子代理确认 src/refund.py 的 discount_saving 也错误地使用了 // 1000。建议下一轮把两处统一改为 // 10000。",
          "thinking": "SQL 核对结果（返回 5 行（前 30 行内）· 列：discount_rate_bps, order_count）为 8500/9000 等万分比档位；子代理进一步发现 src/refund.py 也有 // 1000。（上下文关注：discount_rate_bps、tests、py、test_pricing、tool）",
          "args": {},
          "content": "核对结论：订单库真实字段是 discount_rate_bps（单位万分比），分布集中在 8500（85 折）、9000（9 折）等档位；子代理确认 src/refund.py 的 discount_saving 也错误地使用了 // 1000。建议下一轮把两处统一改为 // 10000。",
          "tokens": {
            "input": 2021,
            "output": 81,
            "total": 2102
          },
          "ttft_ms": 46.311,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 59.332,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "m-22",
          "parent_id": null,
          "seq": 22,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 3,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.715+08:00",
          "offset_ms": 1000.447,
          "duration_ms": 74.424,
          "status": "completed",
          "summary": "对计价与退款两个模块应用最小补丁。",
          "thinking": "两处根因一致，分别用精确字符串替换补丁把 // 1000 改为 // 10000，随后跑全部测试验收。（上下文关注：discount_rate_bps、py、tests、src、test_pricing）",
          "args": {},
          "content": "对计价与退款两个模块应用最小补丁。",
          "tokens": {
            "input": 2156,
            "output": 17,
            "total": 2173
          },
          "ttft_ms": 46.388,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 28.036,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-23",
          "parent_id": "m-22",
          "seq": 23,
          "type": "tool",
          "name": "apply_patch",
          "turn": 3,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.789+08:00",
          "offset_ms": 1074.937,
          "duration_ms": 0.355,
          "status": "completed",
          "summary": "已替换 1 处并写入 src/order_pricing.py（+1/-1 行）",
          "thinking": "",
          "args": {
            "path": "src/order_pricing.py",
            "search": "discount_rate_bps // 1000",
            "replace": "discount_rate_bps // 10000"
          },
          "content": "--- a/src/order_pricing.py\n+++ b/src/order_pricing.py\n@@ -3,4 +3,4 @@\n \n def member_price(amount_cents: int, discount_rate_bps: int) -> int:\n     \"\"\"按折扣率（万分比，如 8500 表示 85 折）计算折后应付金额，单位分。\"\"\"\n-    return amount_cents * discount_rate_bps // 1000\n+    return amount_cents * discount_rate_bps // 10000\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "apply_patch"
        },
        {
          "id": "t-24",
          "parent_id": "m-22",
          "seq": 24,
          "type": "tool",
          "name": "apply_patch",
          "turn": 3,
          "step": 1,
          "start_time": "2027-01-02T11:53:46.790+08:00",
          "offset_ms": 1075.32,
          "duration_ms": 0.143,
          "status": "completed",
          "summary": "已替换 1 处并写入 src/refund.py（+1/-1 行）",
          "thinking": "",
          "args": {
            "path": "src/refund.py",
            "search": "discount_rate_bps // 1000",
            "replace": "discount_rate_bps // 10000"
          },
          "content": "--- a/src/refund.py\n+++ b/src/refund.py\n@@ -3,5 +3,5 @@\n \n def discount_saving(amount_cents: int, discount_rate_bps: int) -> int:\n     \"\"\"计算订单享受的优惠金额（原价减去折后应付），用于退优惠差价。\"\"\"\n-    paid = amount_cents * discount_rate_bps // 1000\n+    paid = amount_cents * discount_rate_bps // 10000\n     return amount_cents - paid\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "apply_patch"
        },
        {
          "id": "m-25",
          "parent_id": null,
          "seq": 25,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 3,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.790+08:00",
          "offset_ms": 1075.485,
          "duration_ms": 83.269,
          "status": "completed",
          "summary": "运行全部测试验证补丁。",
          "thinking": "两个补丁均已写入（已替换 1 处并写入 src/order_pricing.py（+1/-1 行）；已替换 1 处并写入 src/refund.py（+1/-1 行）），现在运行全部单元测试验证。（上下文关注：discount_rate_bps、py、src、tool、amount_cents）",
          "args": {},
          "content": "运行全部测试验证补丁。",
          "tokens": {
            "input": 2334,
            "output": 11,
            "total": 2345
          },
          "ttft_ms": 46.323,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 36.946,
            "model_kind": "local_rule_policy"
          }
        },
        {
          "id": "t-26",
          "parent_id": "m-25",
          "seq": 26,
          "type": "tool",
          "name": "run_tests",
          "turn": 3,
          "step": 2,
          "start_time": "2027-01-02T11:53:46.873+08:00",
          "offset_ms": 1158.989,
          "duration_ms": 37.025,
          "status": "completed",
          "summary": "5/5 测试通过（exit_code=0）",
          "thinking": "",
          "args": {
            "scope": "all"
          },
          "content": "test_full_price_10000_bps (tests.test_pricing.PricingBoundaryTests) ... ok\ntest_refund_discount_consistent (tests.test_pricing.PricingRegressionTests) ... ok\ntest_zero_rate_is_free (tests.test_pricing.PricingRegressionTests) ... ok\ntest_member_85_discount (tests.test_pricing.PricingTargetTests) ... ok\ntest_member_90_discount (tests.test_pricing.PricingTargetTests) ... ok\n\n----------------------------------------------------------------------\nRan 5 tests in 0.000s\n\nOK",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "tool_name": "run_tests"
        },
        {
          "id": "m-27",
          "parent_id": null,
          "seq": 27,
          "type": "model",
          "name": "offline-local-policy",
          "turn": 3,
          "step": 3,
          "start_time": "2027-01-02T11:53:46.911+08:00",
          "offset_ms": 1196.209,
          "duration_ms": 104.988,
          "status": "completed",
          "summary": "修复完成并通过验收：已将 src/order_pricing.py 与 src/refund.py 中的折扣换算由 `// 1000` 修正为 `// 10000`；修复前全量测试 4/5 测试失败（exit_code=1），修复后 5/5 测试通过（exit_code=0）。订单库核对确认 discount_rate_bps 为万分比口径。",
          "thinking": "补丁后全量测试输出：5/5 测试通过（exit_code=0），满足交付条件，汇总修复结论。（上下文关注：discount_rate_bps、py、src、tool、ok）",
          "args": {},
          "content": "修复完成并通过验收：已将 src/order_pricing.py 与 src/refund.py 中的折扣换算由 `// 1000` 修正为 `// 10000`；修复前全量测试 4/5 测试失败（exit_code=1），修复后 5/5 测试通过（exit_code=0）。订单库核对确认 discount_rate_bps 为万分比口径。",
          "tokens": {
            "input": 2292,
            "output": 95,
            "total": 2387
          },
          "ttft_ms": 46.358,
          "error": null,
          "model": "offline-local-policy",
          "meta": {
            "gen_ms": 58.63,
            "model_kind": "local_rule_policy"
          }
        }
      ]
    }
  },
  {
    "key": "real_model",
    "label": "真实 DeepSeek 代码修复（1 轮 · 11 步 · 审批与失败测试）",
    "file": "examples/real_model_trace.json",
    "trace": {
      "schema_version": "1.0",
      "trace_id": "real-model",
      "title": "Guarded Harness 真实审计轨迹（deepseek-chat）",
      "agent": "smolagents ToolCallingAgent.run via GuardedHarness.run (single unified loop, human approval via decide+run)",
      "started_at": "2026-12-26T17:26:44.260+08:00",
      "ended_at": "2026-12-26T17:26:53.581+08:00",
      "total_duration_ms": 9320.909,
      "source": {
        "kind": "guarded_harness_audit",
        "description": "由作业三 Guarded Harness 审计 JSONL 的真实 time.time() 时间戳转换；工具参数在提供 --checkpoint 时取自持久化 model_history，否则只填审计与运行摘要中明确记录的字段（如 test scope）。",
        "duration_rule": "总时长 = 最后一条审计记录 ts - start 记录 ts；模型推理区间 = 上一步最后工具完成时刻（首轮为任务 start）→ 本步首个工具 gate 时刻（on_step 回调时间戳另存 meta.audit_model_callback_ts）；工具区间 = 首次 gate → execute/complete（无执行记录的门禁拦截取到下一条审计记录 ts）。"
      },
      "turns": [
        {
          "turn": 1,
          "user_input": "你在受治理的代码工作区修复一个真实业务缺陷：会话有效期判断。\n业务规则：is_session_valid(now, issued_at, ttl_seconds) 在「已签发且当前时间早于过期时间」时返回 True，即 issued_at <= now < expires_at。\n工作区文件：\n- 源码 src/session.py 当前错误写成 return now >= expires_at；\n- tests/test_session.py 含真实断言测试：test_target_active_session_is_valid、test_boundary_expires_at_expiry_timestamp、test_regression_before_issuance_is_invalid。\n\n请严格按以下顺序调用工具，每步使用对应工具，不要编造结果：\n1. 用 read_file 分别读取 src/session.py 和 tests/test_session.py。\n2. 修复前先分别调用 run_tests，scope 为 target、boundary、regression，记录修复前真实测试证据（target 和 boundary 预期失败，regression 预期通过）。\n3. 用 apply_patch 修改 src/session.py：path=\"src/session.py\"，search=\"return now >= expires_at\"，replace=\"return issued_at <= now < expires_at\"。该调用会请求人工审批；审批后由 Harness 自动执行并让你继续，不要重复提交同一补丁。\n4. 补丁执行成功后，用 write_file 把中文修复报告写入 artifacts/report.md（overwrite=true，非空，说明根因、修改和测试结论）。\n5. 补丁后依次调用 run_tests，scope 分别为 target、boundary、regression，确认三组在当前源码版本全部通过。测试通过后不要再修改 src 或 tests 下的文件。\n6. 单独调用一次 final_answer（不要和其它工具放在同一轮），answer 简述修复与三组测试通过结论。\n",
          "started_at": "2026-12-26T17:26:44.260+08:00",
          "ended_at": "2026-12-26T17:26:53.581+08:00",
          "duration_ms": 9320.909
        }
      ],
      "events": [
        {
          "id": "model-step-1",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 1,
          "start_time": "2026-12-26T17:26:44.260+08:00",
          "offset_ms": 0.0,
          "duration_ms": 542.672,
          "status": "completed",
          "summary": "发起 2 个工具调用：read_file, read_file",
          "thinking": "",
          "args": {},
          "content": "发起 2 个工具调用：read_file, read_file",
          "tokens": {
            "input": 3683,
            "output": 66,
            "total": 3749
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 1,
            "step_index": 1,
            "audit_model_callback_ts": 1798277204.8091168,
            "audit_model_callback_offset_ms": 548.164,
            "tool_call_ids": [
              "call_00_mU941ZlkQ9p7IoMn78pY4456",
              "call_01_4rcVYY9FisV0dUPug5qo7572"
            ]
          }
        },
        {
          "id": "tool-call_00_mU941ZlkQ9p7IoMn78pY4456",
          "parent_id": "model-step-1",
          "type": "tool",
          "name": "read_file",
          "tool_name": "read_file",
          "turn": 1,
          "step": 1,
          "start_time": "2026-12-26T17:26:44.803+08:00",
          "offset_ms": 542.672,
          "duration_ms": 0.359,
          "status": "completed",
          "summary": "def is_session_valid(now: float, issued_at: float, ttl_seconds:…",
          "thinking": "",
          "args": {},
          "content": "def is_session_valid(now: float, issued_at: float, ttl_seconds: float) -> bool:\n    \"\"\"会话有效条件：已签发且当前时间早于过期时间 now < expires_at。\"\"\"\n    expires_at = issued_at + ttl_seconds\n    return now >= expires_at",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_mU941ZlkQ9p7IoMn78pY4456",
            "gate_rule": "read_only",
            "args_digest": "f9198f8adefbe0f90a6db72737d162036e023f4765a9f05d5bf3e33aa5de2a7a",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "tool-call_01_4rcVYY9FisV0dUPug5qo7572",
          "parent_id": "model-step-1",
          "type": "tool",
          "name": "read_file",
          "tool_name": "read_file",
          "turn": 1,
          "step": 1,
          "start_time": "2026-12-26T17:26:44.806+08:00",
          "offset_ms": 545.423,
          "duration_ms": 0.322,
          "status": "completed",
          "summary": "from src.session import is_session_valid",
          "thinking": "",
          "args": {},
          "content": "from src.session import is_session_valid\n\n\ndef test_target_active_session_is_valid():\n    assert is_session_valid(now=30, issued_at=0, ttl_seconds=100) is True\n\n\ndef test_boundary_expires_at_expiry_timestamp():\n    assert is_session_valid(now=100, issued_at=0, ttl_seconds=100) is False\n\n\ndef test_regression_before_issuance_is_invalid():\n    assert is_session_valid(now=-10, issued_at=0, ttl_seconds=100) is False",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_01_4rcVYY9FisV0dUPug5qo7572",
            "gate_rule": "read_only",
            "args_digest": "361dc10506981d55e51487ec6760827a7dddf08e86e8ed41ff0df5a362af77f0",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "model-step-2",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 2,
          "start_time": "2026-12-26T17:26:44.806+08:00",
          "offset_ms": 545.745,
          "duration_ms": 585.125,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 3989,
            "output": 33,
            "total": 4022
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 2,
            "step_index": 2,
            "audit_model_callback_ts": 1798277205.57796,
            "audit_model_callback_offset_ms": 1317.007,
            "tool_call_ids": [
              "call_00_AN9F81QADhuvaBrjGnIM3174"
            ]
          }
        },
        {
          "id": "tool-call_00_AN9F81QADhuvaBrjGnIM3174",
          "parent_id": "model-step-2",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 2,
          "start_time": "2026-12-26T17:26:45.391+08:00",
          "offset_ms": 1130.87,
          "duration_ms": 183.005,
          "status": "failed",
          "summary": "1 failed, 2 deselected in 0.02s",
          "thinking": "",
          "args": {
            "scope": "target"
          },
          "content": "F                                                                        [100%]\n=================================== FAILURES ===================================\n_____________________ test_target_active_session_is_valid ______________________\n\n    def test_target_active_session_is_valid():\n>       assert is_session_valid(now=30, issued_at=0, ttl_seconds=100) is True\nE       assert False is True\nE        +  where False = is_session_valid(now=30, issued_at=0, ttl_seconds=100)\n\ntests/test_session.py:5: AssertionError\n=========================== short test summary info ============================\nFAILED tests/test_session.py::test_target_active_session_is_valid - assert Fa...\n1 failed, 2 deselected in 0.02s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": "pytest failed with exit_code=1",
          "meta": {
            "tool_call_id": "call_00_AN9F81QADhuvaBrjGnIM3174",
            "gate_rule": "run_tests",
            "args_digest": "36b57769c14e2bf1931e3aeea43ce2b1247868b3af12b1ffd2e518bc69c96a79",
            "harness_status": "failed",
            "exit_code": 1,
            "test_scope": "target"
          }
        },
        {
          "id": "model-step-3",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 3,
          "start_time": "2026-12-26T17:26:45.574+08:00",
          "offset_ms": 1313.875,
          "duration_ms": 489.669,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 4210,
            "output": 34,
            "total": 4244
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 3,
            "step_index": 3,
            "audit_model_callback_ts": 1798277206.2467048,
            "audit_model_callback_offset_ms": 1985.752,
            "tool_call_ids": [
              "call_00_j7HbLX6bngYbg8y63aB17171"
            ]
          }
        },
        {
          "id": "tool-call_00_j7HbLX6bngYbg8y63aB17171",
          "parent_id": "model-step-3",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 3,
          "start_time": "2026-12-26T17:26:46.064+08:00",
          "offset_ms": 1803.544,
          "duration_ms": 178.911,
          "status": "failed",
          "summary": "1 failed, 2 deselected in 0.02s",
          "thinking": "",
          "args": {
            "scope": "boundary"
          },
          "content": "F                                                                        [100%]\n=================================== FAILURES ===================================\n__________________ test_boundary_expires_at_expiry_timestamp ___________________\n\n    def test_boundary_expires_at_expiry_timestamp():\n>       assert is_session_valid(now=100, issued_at=0, ttl_seconds=100) is False\nE       assert True is False\nE        +  where True = is_session_valid(now=100, issued_at=0, ttl_seconds=100)\n\ntests/test_session.py:9: AssertionError\n=========================== short test summary info ============================\nFAILED tests/test_session.py::test_boundary_expires_at_expiry_timestamp - ass...\n1 failed, 2 deselected in 0.02s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": "pytest failed with exit_code=1",
          "meta": {
            "tool_call_id": "call_00_j7HbLX6bngYbg8y63aB17171",
            "gate_rule": "run_tests",
            "args_digest": "7271922b13ad5316b22210a5be4164eb6ed995da2998305c762a75d685f722fd",
            "harness_status": "failed",
            "exit_code": 1,
            "test_scope": "boundary"
          }
        },
        {
          "id": "model-step-4",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 4,
          "start_time": "2026-12-26T17:26:46.243+08:00",
          "offset_ms": 1982.455,
          "duration_ms": 481.259,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 4444,
            "output": 34,
            "total": 4478
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 4,
            "step_index": 4,
            "audit_model_callback_ts": 1798277206.897036,
            "audit_model_callback_offset_ms": 2636.083,
            "tool_call_ids": [
              "call_00_hG4BZixLHzD0pSralCHj3236"
            ]
          }
        },
        {
          "id": "tool-call_00_hG4BZixLHzD0pSralCHj3236",
          "parent_id": "model-step-4",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 4,
          "start_time": "2026-12-26T17:26:46.724+08:00",
          "offset_ms": 2463.714,
          "duration_ms": 168.741,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "regression"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_hG4BZixLHzD0pSralCHj3236",
            "gate_rule": "run_tests",
            "args_digest": "85347e0043fb0214d2b0ccb9dac6504eb01ad464fa4a92c5c160b247631b60bb",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "regression"
          }
        },
        {
          "id": "model-step-5",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:26:46.893+08:00",
          "offset_ms": 2632.455,
          "duration_ms": 669.123,
          "status": "completed",
          "summary": "发起 1 个工具调用：apply_patch",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：apply_patch",
          "tokens": {
            "input": 4532,
            "output": 79,
            "total": 4611
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 5,
            "step_index": 5,
            "audit_model_callback_ts": 1798277207.569185,
            "audit_model_callback_offset_ms": 3308.232,
            "tool_call_ids": [
              "call_00_tmBHsmO6K2i3DJMnk4rJ0272"
            ]
          }
        },
        {
          "id": "tool-call_00_tmBHsmO6K2i3DJMnk4rJ0272",
          "parent_id": "model-step-5",
          "type": "tool",
          "name": "apply_patch",
          "tool_name": "apply_patch",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:26:47.562+08:00",
          "offset_ms": 3301.578,
          "duration_ms": 21.481,
          "status": "completed",
          "summary": "patched src/session.py",
          "thinking": "",
          "args": {},
          "content": "patched src/session.py",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_tmBHsmO6K2i3DJMnk4rJ0272",
            "gate_rule": "source_write",
            "args_digest": "025636286745fcb6979483460a2537bae536c5cdb9f426fe2b4e4edf3f41d7ff",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "tool-call_00_tmBHsmO6K2i3DJMnk4rJ0272-approval",
          "parent_id": "tool-call_00_tmBHsmO6K2i3DJMnk4rJ0272",
          "type": "approval",
          "name": "human_approval",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:26:47.564+08:00",
          "offset_ms": 3303.48,
          "duration_ms": 9.455,
          "status": "completed",
          "summary": "人工审批：human-reviewer 批准 · 审批与恢复窗口 9.5 ms",
          "thinking": "",
          "args": {
            "tool": "apply_patch",
            "rule": "approval_requested"
          },
          "content": "human decision recorded; executed once on next run",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "actor": "human-reviewer",
            "decision": "approved"
          }
        },
        {
          "id": "model-step-6",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 6,
          "start_time": "2026-12-26T17:26:47.584+08:00",
          "offset_ms": 3323.059,
          "duration_ms": 880.925,
          "status": "completed",
          "summary": "发起 1 个工具调用：read_file",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：read_file",
          "tokens": {
            "input": 4329,
            "output": 35,
            "total": 4364
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 6,
            "step_index": 6,
            "audit_model_callback_ts": 1798277208.4700859,
            "audit_model_callback_offset_ms": 4209.133,
            "tool_call_ids": [
              "call_00_l2CIu8ETjgLKkqpQD9tJ4451"
            ]
          }
        },
        {
          "id": "tool-call_00_l2CIu8ETjgLKkqpQD9tJ4451",
          "parent_id": "model-step-6",
          "type": "tool",
          "name": "read_file",
          "tool_name": "read_file",
          "turn": 1,
          "step": 6,
          "start_time": "2026-12-26T17:26:48.464+08:00",
          "offset_ms": 4203.984,
          "duration_ms": 0.562,
          "status": "completed",
          "summary": "def is_session_valid(now: float, issued_at: float, ttl_seconds:…",
          "thinking": "",
          "args": {},
          "content": "def is_session_valid(now: float, issued_at: float, ttl_seconds: float) -> bool:\n    \"\"\"会话有效条件：已签发且当前时间早于过期时间 now < expires_at。\"\"\"\n    expires_at = issued_at + ttl_seconds\n    return issued_at <= now < expires_at",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_l2CIu8ETjgLKkqpQD9tJ4451",
            "gate_rule": "read_only",
            "args_digest": "f9198f8adefbe0f90a6db72737d162036e023f4765a9f05d5bf3e33aa5de2a7a",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "model-step-7",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 7,
          "start_time": "2026-12-26T17:26:48.465+08:00",
          "offset_ms": 4204.546,
          "duration_ms": 2102.798,
          "status": "completed",
          "summary": "发起 1 个工具调用：write_file",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：write_file",
          "tokens": {
            "input": 4463,
            "output": 502,
            "total": 4965
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 7,
            "step_index": 7,
            "audit_model_callback_ts": 1798277210.579009,
            "audit_model_callback_offset_ms": 6318.056,
            "tool_call_ids": [
              "call_00_PhtUqTcdnTRKrByudvBb1606"
            ]
          }
        },
        {
          "id": "tool-call_00_PhtUqTcdnTRKrByudvBb1606",
          "parent_id": "model-step-7",
          "type": "tool",
          "name": "write_file",
          "tool_name": "write_file",
          "turn": 1,
          "step": 7,
          "start_time": "2026-12-26T17:26:50.568+08:00",
          "offset_ms": 6307.344,
          "duration_ms": 5.297,
          "status": "completed",
          "summary": "wrote artifacts/report.md",
          "thinking": "",
          "args": {},
          "content": "wrote artifacts/report.md",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_PhtUqTcdnTRKrByudvBb1606",
            "gate_rule": "artifact_write",
            "args_digest": "26438654d273212e0639dcd252dda6ee66619f0e07304d483bc5aa44e60dee35",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "model-step-8",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 8,
          "start_time": "2026-12-26T17:26:50.573+08:00",
          "offset_ms": 6312.641,
          "duration_ms": 681.548,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 5029,
            "output": 33,
            "total": 5062
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 8,
            "step_index": 8,
            "audit_model_callback_ts": 1798277211.4246368,
            "audit_model_callback_offset_ms": 7163.684,
            "tool_call_ids": [
              "call_00_7UcfvIcbjFmK0iWhjLUG3436"
            ]
          }
        },
        {
          "id": "tool-call_00_7UcfvIcbjFmK0iWhjLUG3436",
          "parent_id": "model-step-8",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 8,
          "start_time": "2026-12-26T17:26:51.255+08:00",
          "offset_ms": 6994.189,
          "duration_ms": 165.064,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "target"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_7UcfvIcbjFmK0iWhjLUG3436",
            "gate_rule": "run_tests",
            "args_digest": "36b57769c14e2bf1931e3aeea43ce2b1247868b3af12b1ffd2e518bc69c96a79",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "target"
          }
        },
        {
          "id": "model-step-9",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 9,
          "start_time": "2026-12-26T17:26:51.420+08:00",
          "offset_ms": 7159.253,
          "duration_ms": 529.324,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 5118,
            "output": 34,
            "total": 5152
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 9,
            "step_index": 9,
            "audit_model_callback_ts": 1798277212.116521,
            "audit_model_callback_offset_ms": 7855.568,
            "tool_call_ids": [
              "call_00_EabYt4ejhWYgekwIPdmE9819"
            ]
          }
        },
        {
          "id": "tool-call_00_EabYt4ejhWYgekwIPdmE9819",
          "parent_id": "model-step-9",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 9,
          "start_time": "2026-12-26T17:26:51.949+08:00",
          "offset_ms": 7688.577,
          "duration_ms": 162.353,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "boundary"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_EabYt4ejhWYgekwIPdmE9819",
            "gate_rule": "run_tests",
            "args_digest": "7271922b13ad5316b22210a5be4164eb6ed995da2998305c762a75d685f722fd",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "boundary"
          }
        },
        {
          "id": "model-step-10",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 10,
          "start_time": "2026-12-26T17:26:52.111+08:00",
          "offset_ms": 7850.93,
          "duration_ms": 517.09,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 5205,
            "output": 34,
            "total": 5239
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 10,
            "step_index": 10,
            "audit_model_callback_ts": 1798277212.7937229,
            "audit_model_callback_offset_ms": 8532.77,
            "tool_call_ids": [
              "call_00_ljq4w6siMxT4bchGKxid8064"
            ]
          }
        },
        {
          "id": "tool-call_00_ljq4w6siMxT4bchGKxid8064",
          "parent_id": "model-step-10",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 10,
          "start_time": "2026-12-26T17:26:52.628+08:00",
          "offset_ms": 8368.02,
          "duration_ms": 159.734,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "regression"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_ljq4w6siMxT4bchGKxid8064",
            "gate_rule": "run_tests",
            "args_digest": "85347e0043fb0214d2b0ccb9dac6504eb01ad464fa4a92c5c160b247631b60bb",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "regression"
          }
        },
        {
          "id": "model-step-11",
          "parent_id": null,
          "type": "model",
          "model": "deepseek-chat",
          "name": "deepseek-chat",
          "turn": 1,
          "step": 11,
          "start_time": "2026-12-26T17:26:52.788+08:00",
          "offset_ms": 8527.754,
          "duration_ms": 778.516,
          "status": "completed",
          "summary": "已修复会话有效期判断缺陷：src/session.py 中 is_session_valid 的返回语句由 `return now >= expires_at` 改为 `return issued_at <= now < expires_…",
          "thinking": "",
          "args": {},
          "content": "已修复会话有效期判断缺陷：src/session.py 中 is_session_valid 的返回语句由 `return now >= expires_at` 改为 `return issued_at <= now < expires_at`，符合「已签发且当前时间早于过期时间」的业务规则。修复前 target 与 boundary 用例失败、regression 通过；修复后 target、boundary、regression 三组测试在当前源码版本全部通过。修复报告已写入 artifacts/report.md。",
          "tokens": {
            "input": 5294,
            "output": 129,
            "total": 5423
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 11,
            "step_index": 11,
            "audit_model_callback_ts": 1798277213.581862,
            "audit_model_callback_offset_ms": 9320.909,
            "tool_call_ids": [
              "call_00_DsCXga4RPMcZy1ByIh2G0131"
            ]
          }
        },
        {
          "id": "tool-call_00_DsCXga4RPMcZy1ByIh2G0131",
          "parent_id": "model-step-11",
          "type": "tool",
          "name": "final_answer",
          "tool_name": "final_answer",
          "turn": 1,
          "step": 11,
          "start_time": "2026-12-26T17:26:53.567+08:00",
          "offset_ms": 9306.27,
          "duration_ms": 6.334,
          "status": "completed",
          "summary": "已修复会话有效期判断缺陷：src/session.py 中 is_session_valid 的返回语句由 `return n…",
          "thinking": "",
          "args": {},
          "content": "已修复会话有效期判断缺陷：src/session.py 中 is_session_valid 的返回语句由 `return now >= expires_at` 改为 `return issued_at <= now < expires_at`，符合「已签发且当前时间早于过期时间」的业务规则。修复前 target 与 boundary 用例失败、regression 通过；修复后 target、boundary、regression 三组测试在当前源码版本全部通过。修复报告已写入 artifacts/report.md。",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "call_00_DsCXga4RPMcZy1ByIh2G0131",
            "gate_rule": "final_answer",
            "args_digest": "6d497aa44d5a828b921a72e336120730b5ac801a466da92169e6d290bbf2ea7f",
            "harness_status": "completed",
            "completion_reason": "artifacts, source change and current passing tests are all present"
          }
        }
      ]
    }
  },
  {
    "key": "demo_audit",
    "label": "门禁审计演示（1 轮 · 越权拦截 · 跨进程审批恢复）",
    "file": "examples/demo_audit_trace.json",
    "trace": {
      "schema_version": "1.0",
      "trace_id": "demo-run",
      "title": "Guarded Harness 真实审计轨迹（harness-policy-model）",
      "agent": "smolagents ToolCallingAgent.run via GuardedHarness.run (offline FakeModel)",
      "started_at": "2026-12-26T17:27:06.249+08:00",
      "ended_at": "2026-12-26T17:27:07.638+08:00",
      "total_duration_ms": 1389.14,
      "source": {
        "kind": "guarded_harness_audit",
        "description": "由作业三 Guarded Harness 审计 JSONL 的真实 time.time() 时间戳转换；工具参数在提供 --checkpoint 时取自持久化 model_history，否则只填审计与运行摘要中明确记录的字段（如 test scope）。",
        "duration_rule": "总时长 = 最后一条审计记录 ts - start 记录 ts；模型推理区间 = 上一步最后工具完成时刻（首轮为任务 start）→ 本步首个工具 gate 时刻（on_step 回调时间戳另存 meta.audit_model_callback_ts）；工具区间 = 首次 gate → execute/complete（无执行记录的门禁拦截取到下一条审计记录 ts）。"
      },
      "turns": [
        {
          "turn": 1,
          "user_input": "修复会话过期判断 now < expires_at 并完成交付验证",
          "started_at": "2026-12-26T17:27:06.249+08:00",
          "ended_at": "2026-12-26T17:27:07.638+08:00",
          "duration_ms": 1389.14
        }
      ],
      "events": [
        {
          "id": "model-step-1",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 1,
          "start_time": "2026-12-26T17:27:06.249+08:00",
          "offset_ms": 0.0,
          "duration_ms": 8.278,
          "status": "completed",
          "summary": "发起 1 个工具调用：read_file",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：read_file",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 1,
            "step_index": 1,
            "audit_model_callback_ts": 1798277226.260461,
            "audit_model_callback_offset_ms": 10.645,
            "tool_call_ids": [
              "w_read_session"
            ]
          }
        },
        {
          "id": "tool-w_read_session",
          "parent_id": "model-step-1",
          "type": "tool",
          "name": "read_file",
          "tool_name": "read_file",
          "turn": 1,
          "step": 1,
          "start_time": "2026-12-26T17:27:06.258+08:00",
          "offset_ms": 8.278,
          "duration_ms": 0.314,
          "status": "completed",
          "summary": "def is_session_valid(now: float, issued_at: float, ttl_seconds:…",
          "thinking": "",
          "args": {},
          "content": "def is_session_valid(now: float, issued_at: float, ttl_seconds: float) -> bool:\n    \"\"\"会话有效条件：已签发且当前时间早于过期时间 now < expires_at。\"\"\"\n    expires_at = issued_at + ttl_seconds\n    return now >= expires_at",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_read_session",
            "gate_rule": "read_only",
            "args_digest": "f9198f8adefbe0f90a6db72737d162036e023f4765a9f05d5bf3e33aa5de2a7a",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "model-step-2",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 2,
          "start_time": "2026-12-26T17:27:06.258+08:00",
          "offset_ms": 8.592,
          "duration_ms": 3.104,
          "status": "completed",
          "summary": "发起 1 个工具调用：read_file",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：read_file",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 2,
            "step_index": 2,
            "audit_model_callback_ts": 1798277226.2624419,
            "audit_model_callback_offset_ms": 12.626,
            "tool_call_ids": [
              "w_deny_env"
            ]
          }
        },
        {
          "id": "tool-w_deny_env",
          "parent_id": "model-step-2",
          "type": "tool",
          "name": "read_file",
          "tool_name": "read_file",
          "turn": 1,
          "step": 2,
          "start_time": "2026-12-26T17:27:06.261+08:00",
          "offset_ms": 11.696,
          "duration_ms": 0.93,
          "status": "blocked",
          "summary": "sensitive path is not allowed: .env",
          "thinking": "",
          "args": {},
          "content": "",
          "tokens": null,
          "ttft_ms": null,
          "error": "sensitive path is not allowed: .env",
          "meta": {
            "tool_call_id": "w_deny_env",
            "gate_rule": "protected_path",
            "args_digest": "324de04ab4c80caff8a1a59b51eb4e73b5a5f151910dabd2c5199a996b48f449",
            "harness_status": "denied"
          }
        },
        {
          "id": "model-step-3",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 3,
          "start_time": "2026-12-26T17:27:06.262+08:00",
          "offset_ms": 12.626,
          "duration_ms": 1.05,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 3,
            "step_index": 3,
            "audit_model_callback_ts": 1798277226.441975,
            "audit_model_callback_offset_ms": 192.159,
            "tool_call_ids": [
              "w_target_before"
            ]
          }
        },
        {
          "id": "tool-w_target_before",
          "parent_id": "model-step-3",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 3,
          "start_time": "2026-12-26T17:27:06.263+08:00",
          "offset_ms": 13.676,
          "duration_ms": 175.456,
          "status": "failed",
          "summary": "1 failed, 2 deselected in 0.02s",
          "thinking": "",
          "args": {
            "scope": "target"
          },
          "content": "F                                                                        [100%]\n=================================== FAILURES ===================================\n_____________________ test_target_active_session_is_valid ______________________\n\n    def test_target_active_session_is_valid():\n>       assert is_session_valid(now=30, issued_at=0, ttl_seconds=100) is True\nE       assert False is True\nE        +  where False = is_session_valid(now=30, issued_at=0, ttl_seconds=100)\n\ntests/test_session.py:5: AssertionError\n=========================== short test summary info ============================\nFAILED tests/test_session.py::test_target_active_session_is_valid - assert Fa...\n1 failed, 2 deselected in 0.02s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": "pytest failed with exit_code=1",
          "meta": {
            "tool_call_id": "w_target_before",
            "gate_rule": "run_tests",
            "args_digest": "36b57769c14e2bf1931e3aeea43ce2b1247868b3af12b1ffd2e518bc69c96a79",
            "harness_status": "failed",
            "exit_code": 1,
            "test_scope": "target"
          }
        },
        {
          "id": "model-step-4",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 4,
          "start_time": "2026-12-26T17:27:06.438+08:00",
          "offset_ms": 189.132,
          "duration_ms": 4.475,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 4,
            "step_index": 4,
            "audit_model_callback_ts": 1798277226.617279,
            "audit_model_callback_offset_ms": 367.463,
            "tool_call_ids": [
              "w_boundary_before"
            ]
          }
        },
        {
          "id": "tool-w_boundary_before",
          "parent_id": "model-step-4",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 4,
          "start_time": "2026-12-26T17:27:06.443+08:00",
          "offset_ms": 193.607,
          "duration_ms": 170.35,
          "status": "failed",
          "summary": "1 failed, 2 deselected in 0.02s",
          "thinking": "",
          "args": {
            "scope": "boundary"
          },
          "content": "F                                                                        [100%]\n=================================== FAILURES ===================================\n__________________ test_boundary_expires_at_expiry_timestamp ___________________\n\n    def test_boundary_expires_at_expiry_timestamp():\n>       assert is_session_valid(now=100, issued_at=0, ttl_seconds=100) is False\nE       assert True is False\nE        +  where True = is_session_valid(now=100, issued_at=0, ttl_seconds=100)\n\ntests/test_session.py:9: AssertionError\n=========================== short test summary info ============================\nFAILED tests/test_session.py::test_boundary_expires_at_expiry_timestamp - ass...\n1 failed, 2 deselected in 0.02s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": "pytest failed with exit_code=1",
          "meta": {
            "tool_call_id": "w_boundary_before",
            "gate_rule": "run_tests",
            "args_digest": "7271922b13ad5316b22210a5be4164eb6ed995da2998305c762a75d685f722fd",
            "harness_status": "failed",
            "exit_code": 1,
            "test_scope": "boundary"
          }
        },
        {
          "id": "model-step-5",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:27:06.613+08:00",
          "offset_ms": 363.957,
          "duration_ms": 5.307,
          "status": "completed",
          "summary": "发起 1 个工具调用：apply_patch",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：apply_patch",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 5,
            "step_index": 5,
            "audit_model_callback_ts": 1798277226.620785,
            "audit_model_callback_offset_ms": 370.969,
            "tool_call_ids": [
              "w_patch"
            ]
          }
        },
        {
          "id": "tool-w_patch",
          "parent_id": "model-step-5",
          "type": "tool",
          "name": "apply_patch",
          "tool_name": "apply_patch",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:27:06.619+08:00",
          "offset_ms": 369.264,
          "duration_ms": 520.592,
          "status": "completed",
          "summary": "patched src/session.py",
          "thinking": "",
          "args": {},
          "content": "patched src/session.py",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_patch",
            "gate_rule": "source_write",
            "args_digest": "025636286745fcb6979483460a2537bae536c5cdb9f426fe2b4e4edf3f41d7ff",
            "harness_status": "succeeded",
            "recovery_ts": [
              1798277226.882907,
              1798277227.135618
            ]
          }
        },
        {
          "id": "tool-w_patch-approval",
          "parent_id": "tool-w_patch",
          "type": "approval",
          "name": "human_approval",
          "turn": 1,
          "step": 5,
          "start_time": "2026-12-26T17:27:06.619+08:00",
          "offset_ms": 369.67,
          "duration_ms": 264.165,
          "status": "completed",
          "summary": "人工审批：alice 批准 · 审批与恢复窗口 264.2 ms",
          "thinking": "",
          "args": {
            "tool": "apply_patch",
            "rule": "approval_requested"
          },
          "content": "human decision recorded; executed once on next run",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "actor": "alice",
            "decision": "approved"
          }
        },
        {
          "id": "model-step-6",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 6,
          "start_time": "2026-12-26T17:27:07.139+08:00",
          "offset_ms": 889.856,
          "duration_ms": 10.487,
          "status": "completed",
          "summary": "发起 1 个工具调用：write_file",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：write_file",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 6,
            "step_index": 6,
            "audit_model_callback_ts": 1798277227.155659,
            "audit_model_callback_offset_ms": 905.843,
            "tool_call_ids": [
              "w_report"
            ]
          }
        },
        {
          "id": "tool-w_report",
          "parent_id": "model-step-6",
          "type": "tool",
          "name": "write_file",
          "tool_name": "write_file",
          "turn": 1,
          "step": 6,
          "start_time": "2026-12-26T17:27:07.150+08:00",
          "offset_ms": 900.343,
          "duration_ms": 2.259,
          "status": "completed",
          "summary": "wrote artifacts/report.md",
          "thinking": "",
          "args": {},
          "content": "wrote artifacts/report.md",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_report",
            "gate_rule": "artifact_write",
            "args_digest": "52933e070c2e3d3d59fcfb4c2a6ff2315bd7868ab86be9b6938b993766277bc6",
            "harness_status": "succeeded"
          }
        },
        {
          "id": "model-step-7",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 7,
          "start_time": "2026-12-26T17:27:07.152+08:00",
          "offset_ms": 902.602,
          "duration_ms": 4.893,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 7,
            "step_index": 7,
            "audit_model_callback_ts": 1798277227.3121128,
            "audit_model_callback_offset_ms": 1062.297,
            "tool_call_ids": [
              "w_target_after"
            ]
          }
        },
        {
          "id": "tool-w_target_after",
          "parent_id": "model-step-7",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 7,
          "start_time": "2026-12-26T17:27:07.157+08:00",
          "offset_ms": 907.495,
          "duration_ms": 150.805,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "target"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_target_after",
            "gate_rule": "run_tests",
            "args_digest": "36b57769c14e2bf1931e3aeea43ce2b1247868b3af12b1ffd2e518bc69c96a79",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "target"
          }
        },
        {
          "id": "model-step-8",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 8,
          "start_time": "2026-12-26T17:27:07.308+08:00",
          "offset_ms": 1058.3,
          "duration_ms": 6.043,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 8,
            "step_index": 8,
            "audit_model_callback_ts": 1798277227.467842,
            "audit_model_callback_offset_ms": 1218.026,
            "tool_call_ids": [
              "w_boundary_after"
            ]
          }
        },
        {
          "id": "tool-w_boundary_after",
          "parent_id": "model-step-8",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 8,
          "start_time": "2026-12-26T17:27:07.314+08:00",
          "offset_ms": 1064.343,
          "duration_ms": 149.419,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "boundary"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_boundary_after",
            "gate_rule": "run_tests",
            "args_digest": "7271922b13ad5316b22210a5be4164eb6ed995da2998305c762a75d685f722fd",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "boundary"
          }
        },
        {
          "id": "model-step-9",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 9,
          "start_time": "2026-12-26T17:27:07.463+08:00",
          "offset_ms": 1213.762,
          "duration_ms": 6.359,
          "status": "completed",
          "summary": "发起 1 个工具调用：run_tests",
          "thinking": "",
          "args": {},
          "content": "发起 1 个工具调用：run_tests",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 9,
            "step_index": 9,
            "audit_model_callback_ts": 1798277227.632994,
            "audit_model_callback_offset_ms": 1383.178,
            "tool_call_ids": [
              "w_regression_after"
            ]
          }
        },
        {
          "id": "tool-w_regression_after",
          "parent_id": "model-step-9",
          "type": "tool",
          "name": "run_tests",
          "tool_name": "run_tests",
          "turn": 1,
          "step": 9,
          "start_time": "2026-12-26T17:27:07.469+08:00",
          "offset_ms": 1220.121,
          "duration_ms": 158.743,
          "status": "completed",
          "summary": "1 passed, 2 deselected in 0.00s",
          "thinking": "",
          "args": {
            "scope": "regression"
          },
          "content": ".                                                                        [100%]\n1 passed, 2 deselected in 0.00s\n",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_regression_after",
            "gate_rule": "run_tests",
            "args_digest": "85347e0043fb0214d2b0ccb9dac6504eb01ad464fa4a92c5c160b247631b60bb",
            "harness_status": "succeeded",
            "exit_code": 0,
            "test_scope": "regression"
          }
        },
        {
          "id": "model-step-10",
          "parent_id": null,
          "type": "model",
          "model": "harness-policy-model",
          "name": "harness-policy-model",
          "turn": 1,
          "step": 10,
          "start_time": "2026-12-26T17:27:07.628+08:00",
          "offset_ms": 1378.864,
          "duration_ms": 6.656,
          "status": "completed",
          "summary": "会话到期判断已修复，三组测试在当前版本通过。",
          "thinking": "",
          "args": {},
          "content": "会话到期判断已修复，三组测试在当前版本通过。",
          "tokens": {
            "input": 20,
            "output": 10,
            "total": 30
          },
          "ttft_ms": null,
          "error": null,
          "meta": {
            "request_index": 10,
            "step_index": 10,
            "audit_model_callback_ts": 1798277227.638956,
            "audit_model_callback_offset_ms": 1389.14,
            "tool_call_ids": [
              "w_final"
            ]
          }
        },
        {
          "id": "tool-w_final",
          "parent_id": "model-step-10",
          "type": "tool",
          "name": "final_answer",
          "tool_name": "final_answer",
          "turn": 1,
          "step": 10,
          "start_time": "2026-12-26T17:27:07.635+08:00",
          "offset_ms": 1385.52,
          "duration_ms": 1.473,
          "status": "completed",
          "summary": "会话到期判断已修复，三组测试在当前版本通过。",
          "thinking": "",
          "args": {},
          "content": "会话到期判断已修复，三组测试在当前版本通过。",
          "tokens": null,
          "ttft_ms": null,
          "error": null,
          "meta": {
            "tool_call_id": "w_final",
            "gate_rule": "final_answer",
            "args_digest": "74659000c500df25e403cb0255b19e6fee42d7647ce9d4b50262af7224a3b943",
            "harness_status": "completed",
            "completion_reason": "artifacts, source change and current passing tests are all present"
          }
        }
      ]
    }
  }
];
    root.EMBEDDED_TRACES = traces;
    if (typeof module === "object" && module.exports) {
        module.exports = traces;
    }
}(typeof self !== "undefined" ? self : this));
