---
service: login_demo
topic: testing
owner: 认证组
---

# login_demo 测试指南

## 测试入口

- 统一入口：`python -m pytest tests/auth/test_session.py -q`
- 运行前先激活虚拟环境：`source .venv/bin/activate`。

## 关键用例

- `test_expire_boundary`：覆盖 `now == expires_at`，期望返回 `False`。
- `test_refresh_extends_ttl`：覆盖续期后到期时间被推后 30 分钟。
- `test_logout_invalidates`：退出登录后，同一个会话令牌应判定为无效。
