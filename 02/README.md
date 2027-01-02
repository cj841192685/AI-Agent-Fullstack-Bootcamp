# 作业二：为治理框架增加“转账”工具

在课程附录 `tool_governance_demo.py` 基础上接入 `transfer` 工具，跑通参数校验 → 业务预检 → 权限判断 → 人工审批 → 超时处理 → 结果脱敏 → 审计追踪整条链路。

## 实现

- 账户数据：新增 `ACCOUNTS`，按 `(tenant_id, account_id)` 保存四个预设账户余额（`tool_governance_demo.py` 中 `ACCOUNTS`）。
- 参数模型：`TransferArgs` 约束账号格式、金额 `gt=0, le=100_000`，并保留 `StrictArgs` 的 `extra="forbid"`。
- 业务预检：`transfer_precheck` 先拦截 `50000 < amount <= 80000` 的 `EXCEED_LIMIT`，再检查转出账户是否存在（`ACCOUNT_NOT_FOUND`）及余额是否充足（`INSUFFICIENT_BALANCE`）。
- 转账处理：`transfer_handler` 在 `amount > 80000` 时先 `sleep(3.0)`（触发框架 2 秒超时且不扣款），再校验转入账户（不存在报 `ACCOUNT_NOT_FOUND`）并更新双方余额，返回 `txn_id` 等信息。
- 工具注册：在 `build_tools()` 注册 `transfer`，写操作、高风险、需要人工审批、权限 `transfer:execute`、非幂等、超时 2 秒。
- 结果脱敏：`_redact` 把账号处理为 `ACC-A-****3456` 形式。

`PermissionEngine.decide` 未改动，演示与测试全部通过 `ToolRuntime.invoke()` 调用。

## 离线演示输出

运行 `.venv/bin/python tool_governance_demo.py`（默认无参数入口，不调用真实模型或真实转账），除订单与退款演示外，还依次打印：

1. `transfer_unapproved`：未带审批的 `transfer` 调用返回 `action="confirm"`、`code="APPROVAL_REQUIRED"`，余额不变。
2. `transfer_executed`：模拟人工确认后执行成功，返回脱敏账号 `ACC-A-****3456` / `ACC-A-****4321` 与 `status="accepted"`。
3. `transfer_audit`：同一 `trace_id` 下关联 `tool_call_id` 的审计明细，逐条含 `phase`（`decision`/`execution`）、`decision`（`confirm`/`allow`/`executed`）和 `code`（`APPROVAL_REQUIRED`/`APPROVED`/`OK`）。

证据：测试 `tests/test_transfer_demo.py::test_run_offline_demo_prints_transfer_approval_chain_and_linked_audit` 断言上述打印内容且完整账号不出现在输出中；`tests/test_transfer_demo.py::test_run_transfer_demo_keeps_audit_balance_and_approval_consistent` 断言双方余额变动、`txn_id` 与同一 `tool_call_id` 的 `decision`/`execution` 审计关联。

## 运行

要求 Python 3.11+（`StrEnum`、`asyncio.timeout`）。

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python tool_governance_demo.py
```

## 验收

```bash
.venv/bin/python -m pytest tests/test_tool_governance.py -v -k "transfer"
.venv/bin/python -m pytest -q
```

结果：官方原始转账测试 **5 passed**（`tests/test_tool_governance.py` 保持附录原文件不变；在独立临时目录用飞书附录原版测试复跑同为 **5 passed**）；仓库全量 **7 passed**（新增 `tests/test_transfer_demo.py` 2 条演示与关联断言）。
