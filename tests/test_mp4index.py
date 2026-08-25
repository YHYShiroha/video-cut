"""MP4 快速关键帧解析测试：与 ffprobe 全量扫描逐项一致。"""

from __future__ import annotations

from videocut.media.ffmpeg import FFmpegBackend
from videocut.media.mp4index import parse_mp4_keyframes


def test_fast_parser_matches_ffprobe(sample_clip):
    """快速解析（只读 moov）与 ffprobe 全量扫描结果完全一致。"""
    backend = FFmpegBackend()
    fast = parse_mp4_keyframes(sample_clip)
    assert fast is not None
    ref = backend.list_keyframes(sample_clip, use_fast=False)
    assert len(fast) == len(ref) > 0
    for a, b in zip(fast, ref):
        assert abs(a.pts_time - b.pts_time) < 1e-4
        assert a.pkt_pos == b.pkt_pos


def test_fast_parser_on_non_mp4_returns_none(tmp_path):
    """非 MP4 内容应返回 None（调用方回退 ffprobe），而不是抛异常。"""
    blob = tmp_path / "a.bin"
    blob.write_bytes(b"\x00" * 1024)
    assert parse_mp4_keyframes(blob) is None
