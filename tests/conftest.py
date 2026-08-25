"""pytest 共享夹具：ffmpeg 探测、合成样片、配置/上下文构造辅助。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from videocut.config import VideoConfig
from videocut.media import get_backend
from videocut.pipeline import PipelineContext


def _which(name: str) -> str:
    path = shutil.which(name)
    if not path:
        pytest.skip(f"未找到 {name}，跳过集成测试")
    return path


@pytest.fixture(scope="session")
def ffmpeg_bin() -> str:
    return _which("ffmpeg")


@pytest.fixture(scope="session")
def ffprobe_bin() -> str:
    return _which("ffprobe")


@pytest.fixture(scope="session")
def sample_clip(tmp_path_factory) -> Path:
    """生成 8 秒、24fps、关键帧在 t=0,1,...,7 的合成样片（H.264 + AAC）。"""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg 不可用"
    out = tmp_path_factory.mktemp("media") / "sample.mp4"
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc=duration=8:size=320x240:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-force_key_frames", "expr:gte(t,n_forced*1)",
        "-c:a", "aac", "-b:a", "96k",
        "-shortest",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        pytest.skip(f"无法生成合成样片（编码器不支持？）:\n{proc.stderr[:500]}")
    return out


@pytest.fixture(scope="session")
def sample_clip_mkv(tmp_path_factory) -> Path:
    """同 sample_clip，但封装为 MKV（用于验证非 MP4 源自动无损重封装）。"""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg, "ffmpeg 不可用"
    out = tmp_path_factory.mktemp("media_mkv") / "sample.mkv"
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc=duration=8:size=320x240:rate=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=8",
        "-c:v", "libx264", "-preset", "ultrafast",
        "-force_key_frames", "expr:gte(t,n_forced*1)",
        "-c:a", "aac", "-b:a", "96k",
        "-shortest",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        pytest.skip(f"无法生成 MKV 样片:\n{proc.stderr[:500]}")
    return out


def make_cfg(input_path: Path, pipeline: list, tmp_path: Path, **overrides) -> VideoConfig:
    """构造最小可用配置。"""
    raw = {
        "input": {"path": str(input_path)},
        "output": {"dir": str(tmp_path / "out"), "overwrite": True},
        "pipeline": pipeline,
    }
    raw.update(overrides)
    return VideoConfig.model_validate(raw)


def make_ctx(cfg: VideoConfig, tmp_path: Path) -> PipelineContext:
    """构造 PipelineContext（输出/临时目录建在 tmp_path 下）。"""
    output_dir = tmp_path / "out"
    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / ".work"
    work_dir.mkdir(parents=True, exist_ok=True)
    return PipelineContext(
        cfg=cfg,
        backend=get_backend(cfg),
        output_dir=output_dir,
        work_dir=work_dir,
    )
