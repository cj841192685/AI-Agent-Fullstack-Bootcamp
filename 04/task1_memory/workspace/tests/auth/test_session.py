from app.session import Session, is_session_valid, refresh_expiry


def test_expire_boundary():
    assert is_session_valid(29 * 60, 30 * 60) is True
    assert is_session_valid(30 * 60, 30 * 60) is False


def test_refresh_extends_ttl():
    session = Session(issued_at=0)
    session.refresh(now=60)
    assert session.expires_at == 60 + 30 * 60
    assert session.is_valid(now=60 + 29 * 60) is True
    assert session.is_valid(now=60 + 30 * 60) is False


def test_logout_invalidates():
    session = Session(issued_at=0)
    assert session.is_valid(60) is True
    session.logout()
    assert session.is_valid(60) is False
    assert refresh_expiry(10) == 10 + 30 * 60
