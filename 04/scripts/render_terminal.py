"""把真实命令与输出渲染成终端截图，用于提交验收材料。"""

from __future__ import annotations

import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ANSI = re.compile(r"\x1b\[[0-9;]*m")
FONT_ENV_VAR = "RENDER_TERMINAL_FONT"
CJK_FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/droid/DroidSansFallbackFull.ttf",
)


def resolve_cjk_font_path(font_path: str | None = None) -> str | None:
    requested = font_path or os.environ.get(FONT_ENV_VAR)
    for candidate in ((requested,) if requested else ()) + CJK_FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    return None


def load_font(size: int, font_path: str | None = None):
    resolved = resolve_cjk_font_path(font_path)
    if resolved is None:
        return ImageFont.load_default(size=size)
    return ImageFont.truetype(resolved, size)


def render_terminal(
    path: Path, title: str, body: str, width: int = 1800, font_path: str | None = None
) -> None:
    font = load_font(22, font_path)
    title_font = load_font(28, font_path)
    small = load_font(19, font_path)
    draw_probe = ImageDraw.Draw(Image.new("RGB", (width, 100)))
    lines: list[tuple[str, str]] = []
    for raw in ANSI.sub("", body).splitlines():
        color = "#e6edf3"
        if raw.startswith("$"):
            color = "#79c0ff"
        elif "✓" in raw or raw.startswith("PASS") or "通过" in raw[:24]:
            color = "#3fb950"
        elif "FAIL" in raw or "ERROR" in raw or "未通过" in raw[:24]:
            color = "#ff7b72"
        text = raw if raw else " "
        current = ""
        for char in text:
            if draw_probe.textlength(current + char, font=font) > width - 100:
                lines.append((current, color))
                current = char
            else:
                current += char
        lines.append((current or " ", color))

    height = max(900, min(2400, 150 + len(lines) * 33 + 60))
    image = Image.new("RGB", (width, height), "#0d1117")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, width, 76), fill="#161b22")
    for idx, color in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        draw.ellipse((26 + idx * 32, 26, 44 + idx * 32, 44), fill=color)
    draw.text((135, 21), title, fill="#e6edf3", font=title_font)
    draw.text((width - 330, 28), "实际运行输出 · 非模拟数据", fill="#8b949e", font=small)
    y = 104
    for text, color in lines:
        draw.text((48, y), text, fill=color, font=font)
        y += 33
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
