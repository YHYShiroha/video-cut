"""通用工具：关键帧吸附、时间格式化、进度条。"""

from __future__ import annotations

from tqdm import tqdm

from videocut.errors import ConfigError

# 时间比较容差（秒）
EPS = 1e-6


def fmt_ts(seconds: float) -> str:
    """秒 → ``HH:MM:SS.mmm`` 字符串。"""
    total = max(0.0, float(seconds))
    h = int(total // 3600)
    m = int((total % 3600) // 60)
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


def snap(t: float, keyframes: list[float], mode: str) -> float:
    """把时间 ``t`` 吸附到关键帧时间点（升序列表）。

    mode:
      - nearest: 取最近的关键帧
      - before : 取 ``t`` 及之前最近的关键帧
      - after  : 取 ``t`` 及之后最近的关键帧
    """
    if not keyframes:
        return float(t)
    if mode == "nearest":
        return min(keyframes, key=lambda k: abs(k - float(t)))
    if mode == "before":
        prev = [k for k in keyframes if k <= float(t) + EPS]
        return prev[-1] if prev else keyframes[0]
    if mode == "after":
        nxt = [k for k in keyframes if k >= float(t) - EPS]
        return nxt[0] if nxt else keyframes[-1]
    raise ConfigError(f"未知关键帧吸附模式: {mode!r}（可选 nearest/before/after）")


def is_mp4_format(format_name: str) -> bool:
    """判断容器是否为 MP4/MOV（mov,mp4,m4a,3gp,3g2,mj2）。"""
    return "mp4" in format_name or "mov" in format_name


def progress_bar(total: float, desc: str) -> tqdm:
    """ffmpeg 操作进度条（以秒为进度单位，ASCII 兼容 Windows GBK 控制台）。"""
    return tqdm(
        total=total,
        desc=desc,
        unit="s",
        unit_scale=True,
        ascii=True,
        ncols=80,
        leave=False,
    )
