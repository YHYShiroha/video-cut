"""媒体后端抽象层：所有 ffmpeg/ffprobe 访问的唯一入口。

新增媒体后端（如 PyAV）只需继承 ``MediaBackend`` 并在 ``get_backend`` 注册。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from videocut.models import Keyframe, MediaInfo


class MediaBackend(ABC):
    """媒体后端接口。"""

    name: str = "abstract"

    @abstractmethod
    def probe(self, path: Path) -> MediaInfo:
        """探测媒体信息（格式、时长、大小、各流）。"""

    @abstractmethod
    def list_keyframes(self, path: Path) -> list[Keyframe]:
        """列出视频主流的全部关键帧（时间 + 字节位置）。"""

    @abstractmethod
    def cut(self, src: Path, a: float, b: float | None, dst: Path, map_spec: list[str] | None = None) -> Path:
        """无损切出 [a, b) 段（-c copy）。b=None 表示到结尾。"""

    @abstractmethod
    def concat(self, files: list[Path], dst: Path, map_spec: list[str] | None = None) -> Path:
        """无损拼接多个文件（concat demuxer + -c copy）。"""

    @abstractmethod
    def remux(self, src: Path, dst: Path, map_spec: list[str] | None = None) -> Path:
        """无损重封装（-c copy）：用于把 MKV 等容器转成 MP4（修复非 MP4 的 -ss 定位不精确）。"""

    @abstractmethod
    def hash_stream(self, path: Path, stream: str, algo: str = "md5") -> str:
        """计算指定流的内容哈希（用于逐字节无损证明）。"""

    @abstractmethod
    def count_frames(self, path: Path, stream: str = "v:0") -> int:
        """统计指定流的包/帧数（ffprobe -count_frames）。"""
