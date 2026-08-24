"""配置加载与校验（pydantic 模型）。

- ``pipeline`` 为操作列表，用判别联合（on ``op`` 字段）校验；
  新增操作 = 新增子模型 + 加入 ``OpConfig`` 联合，核心零改动。
- 时间统一为秒（float），支持 ``HH:MM:SS.mmm`` 字符串或纯秒数字。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal, Union

import pydantic
import yaml
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from videocut.errors import ConfigError

# --------------------------------------------------------------------------
# 时间类型
# --------------------------------------------------------------------------


def parse_time(value: object) -> float:
    """把 ``HH:MM:SS.mmm`` / ``MM:SS`` / 纯秒 解析为秒。非法格式抛 ConfigError。"""
    if isinstance(value, (int, float)):
        if value < 0:
            raise ConfigError(f"时间不能为负数: {value}")
        return float(value)
    if value is None:
        raise ConfigError("时间不能为空")
    text = str(value).strip()
    if not text:
        raise ConfigError("时间不能为空字符串")
    if ":" in text:
        parts = text.split(":")
        if len(parts) not in (2, 3):
            raise ConfigError(f"非法时间格式 {text!r}，支持 'HH:MM:SS.mmm' / 'MM:SS' / 秒数")
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            raise ConfigError(f"非法时间格式 {text!r}，含非数字部分")
        if len(nums) == 2:
            m, s = nums
            h = 0.0
        else:
            h, m, s = nums
        seconds = h * 3600 + m * 60 + s
        if seconds < 0:
            raise ConfigError(f"时间不能为负数: {text!r}")
        return seconds
    try:
        seconds = float(text)
    except ValueError:
        raise ConfigError(f"非法时间格式 {text!r}，支持 'HH:MM:SS.mmm' 或秒数")
    if seconds < 0:
        raise ConfigError(f"时间不能为负数: {text!r}")
    return seconds


def _to_seconds(value: object) -> float:
    """pydantic BeforeValidator 包装：把 ConfigError 转成 ValueError（pydantic 惯例）。"""
    try:
        return parse_time(value)
    except ConfigError as exc:
        raise ValueError(str(exc)) from exc


Time = Annotated[float, BeforeValidator(_to_seconds)]

# --------------------------------------------------------------------------
# 顶层各节
# --------------------------------------------------------------------------


class InputSection(BaseModel):
    path: Path


class OutputSection(BaseModel):
    dir: Path = Field(default=Path("./output"))
    overwrite: bool = True
    prefix: str = "part"
    # 占位符：{prefix} {index} {start} {end}（split）；{stem}（remove，源文件名主干）
    name_pattern_split: str = "{prefix}_{index:02d}.mp4"
    name_pattern_remove: str = "{stem}_edited.mp4"


class StreamsSection(BaseModel):
    map: list[str] = Field(default_factory=list)  # 留空=复制全部流；如 ["0:v:0","0:a:0"]
    video_codec: Literal["copy"] = "copy"          # v1 仅支持无损 copy
    audio_codec: Literal["copy"] = "copy"


class FFmpegSection(BaseModel):
    backend: str = "ffmpeg"
    path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    extra_args: list[str] = Field(default_factory=lambda: ["-nostdin"])


class LoggingSection(BaseModel):
    verbose: bool = False


# --------------------------------------------------------------------------
# 操作参数模型（判别联合成员）
# --------------------------------------------------------------------------


class TimeRange(BaseModel):
    start: Time
    end: Time

    @model_validator(mode="after")
    def _check_range(self) -> "TimeRange":
        if self.end <= self.start:
            raise ValueError(f"时间区间必须 end > start，当前 [{self.start}, {self.end}]")
        return self


class RemoveParams(BaseModel):
    op: Literal["remove"]
    ranges: list[TimeRange] = Field(min_length=1)
    # 起点吸附方向：before=往前(多删) | after=往后(少删)
    keyframe_snap_start: Literal["before", "after"] = "before"
    # 终点吸附方向：after=往后(多删) | before=往前(少删)
    keyframe_snap_end: Literal["before", "after"] = "after"


class SplitParams(BaseModel):
    op: Literal["split"]
    cut_points: list[Time] | None = Field(default=None, min_length=1)
    parts: int | None = None
    keyframe_snap: Literal["nearest", "before", "after"] = "nearest"
    size_limit_gb: float | None = None  # 每段上限校验，超限告警

    @model_validator(mode="after")
    def _check_split(self) -> "SplitParams":
        has_points = self.cut_points is not None
        has_parts = self.parts is not None
        if has_points == has_parts:
            raise ValueError("split 需在 cut_points 与 parts 中二选一（不可同时、不可都空）")
        if self.parts is not None and self.parts < 2:
            raise ValueError(f"split.parts 必须 >= 2，当前 {self.parts}")
        if self.cut_points is not None:
            points = list(self.cut_points)
            if any(p <= 0 for p in points):
                raise ValueError("split.cut_points 必须全部 > 0")
            if any(b <= a for a, b in zip(points, points[1:])):
                raise ValueError("split.cut_points 必须严格递增")
        return self


OpConfig = Annotated[Union[RemoveParams, SplitParams], Field(discriminator="op")]


# --------------------------------------------------------------------------
# 顶层配置
# --------------------------------------------------------------------------


class VideoConfig(BaseModel):
    input: InputSection
    output: OutputSection = OutputSection()
    pipeline: list[OpConfig] = Field(min_length=1)
    streams: StreamsSection = StreamsSection()
    ffmpeg: FFmpegSection = FFmpegSection()
    logging: LoggingSection = LoggingSection()


def load_config(path: str | Path) -> VideoConfig:
    """加载 YAML 配置并做启动校验。失败抛 ConfigError。"""
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"配置文件不存在: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败 {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"配置根节点必须是映射（key: value），当前是 {type(raw).__name__}")
    try:
        cfg = VideoConfig.model_validate(raw)
    except pydantic.ValidationError as exc:
        raise ConfigError(f"配置校验失败:\n{exc}") from exc
    except ConfigError:
        raise
    if not cfg.input.path.exists():
        raise ConfigError(f"输入视频不存在: {cfg.input.path}")
    return cfg


__all__ = [
    "ConfigError",
    "parse_time",
    "Time",
    "VideoConfig",
    "InputSection",
    "OutputSection",
    "StreamsSection",
    "FFmpegSection",
    "LoggingSection",
    "RemoveParams",
    "SplitParams",
    "TimeRange",
    "OpConfig",
    "load_config",
]
