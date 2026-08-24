"""领域模型：与 ffmpeg 细节解耦的数据结构（dataclasses）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class StreamInfo:
    """单条媒体流信息。"""

    index: int
    codec_type: str              # video / audio / subtitle / data
    codec_name: str
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    bitrate: int | None = None   # bit/s
    sample_rate: int | None = None
    channels: int | None = None


@dataclass(frozen=True)
class MediaInfo:
    """一次 probe 的结果。"""

    path: Path
    format_name: str
    duration: float              # 秒
    size_bytes: int
    streams: list[StreamInfo] = field(default_factory=list)

    @property
    def video(self) -> StreamInfo | None:
        return next((s for s in self.streams if s.codec_type == "video"), None)

    @property
    def audio(self) -> StreamInfo | None:
        return next((s for s in self.streams if s.codec_type == "audio"), None)


@dataclass(frozen=True)
class Keyframe:
    """视频关键帧（I帧）信息。"""

    pts_time: float              # 秒
    pkt_pos: int                 # 在文件中的字节位置


@dataclass(frozen=True)
class Segment:
    """一段时间区间。end=None 表示到输入结尾。"""

    start: float
    end: float | None
