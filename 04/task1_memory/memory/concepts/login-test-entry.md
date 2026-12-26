---
type: Project Fact
title: login_demo 会话测试入口
description: 当前会话测试位于 tests/auth/test_session.py，按 python -m pytest 运行
tags:
  - session
  - pytest
  - login_demo
status: stable
sources:
  - tests/auth/test_session.py
  - docs/testing-guide.md
project: login_demo
generated:
  by: codebase-agent/2.0.0
  at: 2026-12-26T07:03:30.627Z
---

## 当前测试入口
- 测试文件：`tests/auth/test_session.py`
- 运行命令：`python -m pytest tests/auth/test_session.py -q`
- 适用项目：`login_demo`

## 来源文件与 SHA-256
- `tests/auth/test_session.py` sha256=49df0624c6e667bfff8935f1dc87da521144456b771319b53f3071b4f2170950
- `docs/testing-guide.md` sha256=891acbf487f32d43c1acdaead2ea6846ee4493cb3f5354783023a8dc43551b78

## 历史变更
- 原路径 `tests/test_session.py` 已迁移到 `tests/auth/test_session.py`，旧路径不再作为当前入口。

## 实测结果
- 命令：`python -m pytest tests/auth/test_session.py -q`（exit=0）
```text
...                                                                      [100%]
3 passed in 0.01s
```
