"""媒体后端工厂：按配置选择实现。

新增后端：实现 ``MediaBackend`` 接口后在此注册即可，配置 ``ffmpeg.backend`` 切换。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from videocut.errors import ConfigError
from videocut.media.base import MediaBackend
from videocut.media.ffmpeg import FFmpegBackend

if TYPE_CHECKING:
    from videocut.config import VideoConfig

_BACKENDS: dict[str, type[MediaBackend]] = {
    "ffmpeg": FFmpegBackend,
}


def register_backend(name: str, cls: type[MediaBackend]) -> None:
    """注册新的媒体后端实现（扩展点）。"""
    _BACKENDS[name] = cls


def get_backend(cfg: "VideoConfig", verbose: bool | None = None) -> MediaBackend:
    name = cfg.ffmpeg.backend
    cls = _BACKENDS.get(name)
    if cls is None:
        raise ConfigError(f"未知媒体后端 {name!r}，可用: {sorted(_BACKENDS)}")
    return cls(
        ffmpeg_bin=cfg.ffmpeg.path,
        ffprobe_bin=cfg.ffmpeg.ffprobe_path,
        extra_args=cfg.ffmpeg.extra_args,
        verbose=cfg.logging.verbose if verbose is None else verbose,
    )


__all__ = ["MediaBackend", "get_backend", "register_backend"]
