"""登录会话的有效期与退出判定。"""

SESSION_TTL_SECONDS = 30 * 60


class Session:
    def __init__(self, issued_at: int):
        self.expires_at = issued_at + SESSION_TTL_SECONDS
        self.revoked = False

    def is_valid(self, now: int) -> bool:
        return not self.revoked and now < self.expires_at

    def refresh(self, now: int) -> None:
        self.expires_at = now + SESSION_TTL_SECONDS

    def logout(self) -> None:
        self.revoked = True


def is_session_valid(now: int, expires_at: int) -> bool:
    return now < expires_at


def refresh_expiry(now: int) -> int:
    return now + SESSION_TTL_SECONDS
