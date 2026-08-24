"""校验模块单元/集成测试。"""

from __future__ import annotations

import pytest

from videocut.errors import VerifyError
from videocut.media.ffmpeg import FFmpegBackend
from videocut.models import MediaInfo, StreamInfo
from videocut.verify import check_duration_approx, check_streams_match


def _meta(codec="h264", w=320, h=240, acodec="aac") -> MediaInfo:
    return MediaInfo(
        path="x.mp4",
        format_name="mp4",
        duration=8.0,
        size_bytes=1,
        streams=[
            StreamInfo(index=0, codec_type="video", codec_name=codec, width=w, height=h),
            StreamInfo(index=1, codec_type="audio", codec_name=acodec),
        ],
    )


def test_check_streams_match_ok():
    m = _meta()
    check_streams_match(m, m, "same")  # 不应抛异常


def test_check_streams_match_video_codec_mismatch():
    with pytest.raises(VerifyError):
        check_streams_match(_meta(codec="hevc"), _meta(codec="h264"), "x")


def test_check_streams_match_resolution_mismatch():
    with pytest.raises(VerifyError):
        check_streams_match(_meta(w=1920, h=1080), _meta(w=320, h=240), "x")


def test_check_streams_match_audio_mismatch():
    with pytest.raises(VerifyError):
        check_streams_match(_meta(acodec="mp3"), _meta(acodec="aac"), "x")


def test_check_duration_approx_ok(sample_clip, ffprobe_bin):
    backend = FFmpegBackend(ffprobe_bin=ffprobe_bin)
    dur = backend.probe(sample_clip).duration
    check_duration_approx(sample_clip, backend, dur, "x")  # 不抛异常


def test_check_duration_approx_mismatch(sample_clip, ffprobe_bin):
    backend = FFmpegBackend(ffprobe_bin=ffprobe_bin)
    with pytest.raises(VerifyError):
        check_duration_approx(sample_clip, backend, 9999.0, "x")
