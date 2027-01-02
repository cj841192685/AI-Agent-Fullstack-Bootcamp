"""截图字体跨平台解析与无中文字体降级测试。"""

from __future__ import annotations

import os
from pathlib import Path

from PIL import ImageFont

import render_terminal as rt


def test_resolve_cjk_font_picks_macos_path(monkeypatch) -> None:
    mac_path = "/System/Library/Fonts/PingFang.ttc"
    monkeypatch.setattr(os.path, "isfile", lambda p: p == mac_path)
    assert rt.resolve_cjk_font_path() == mac_path


def test_resolve_cjk_font_picks_linux_noto_path(monkeypatch) -> None:
    noto_path = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
    monkeypatch.setattr(os.path, "isfile", lambda p: p == noto_path)
    assert rt.resolve_cjk_font_path() == noto_path


def test_resolve_cjk_font_honors_env_and_explicit_path(monkeypatch) -> None:
    env_path = "/opt/fonts/custom-cjk.ttc"
    explicit_path = "/opt/fonts/explicit-cjk.ttc"
    monkeypatch.setenv(rt.FONT_ENV_VAR, env_path)
    monkeypatch.setattr(os.path, "isfile", lambda p: p in {env_path, explicit_path})
    assert rt.resolve_cjk_font_path() == env_path
    assert rt.resolve_cjk_font_path(explicit_path) == explicit_path


def test_render_terminal_falls_back_without_chinese_font(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv(rt.FONT_ENV_VAR, raising=False)
    monkeypatch.setattr(os.path, "isfile", lambda p: False)
    assert rt.resolve_cjk_font_path() is None
    assert isinstance(rt.load_font(22), ImageFont.FreeTypeFont)

    output = tmp_path / "fallback.png"
    rt.render_terminal(output, "字体降级验证", "$ pytest -q\n3 passed\n登录会话有效期为 20 分钟")
    assert output.is_file()
    assert output.stat().st_size > 0
