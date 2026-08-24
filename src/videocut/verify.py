"""输出校验：确保流一致、时长吻合、大小在限。"""

from __future__ import annotations

from pathlib import Path

from videocut.errors import VerifyError
from videocut.media.base import MediaBackend
from videocut.models import MediaInfo

DURATION_TOL = 0.2  # 秒


def check_streams_match(out: MediaInfo, ref: MediaInfo, label: str) -> None:
    """断言输出与源的视频/音频编码与分辨率一致（-c copy 应保证）。"""
    v_out, v_ref = out.video, ref.video
    if v_ref is not None and v_out is not None:
        if v_out.codec_name != v_ref.codec_name:
            raise VerifyError(f"{label}: 视频编码不一致 {v_ref.codec_name} -> {v_out.codec_name}")
        if (v_out.width, v_out.height) != (v_ref.width, v_ref.height):
            raise VerifyError(f"{label}: 分辨率不一致 {v_ref.width}x{v_ref.height} -> {v_out.width}x{v_out.height}")
    a_out, a_ref = out.audio, ref.audio
    if a_ref is not None and a_out is not None and a_out.codec_name != a_ref.codec_name:
        raise VerifyError(f"{label}: 音频编码不一致 {a_ref.codec_name} -> {a_out.codec_name}")


def check_duration_sum(outputs: list[Path], backend: MediaBackend, ref_duration: float, label: str) -> float:
    """断言各段时长之和 ≈ 源时长。返回实际总和。"""
    total = 0.0
    for p in outputs:
        total += backend.probe(p).duration
    tolerance = DURATION_TOL * (len(outputs) + 1)
    if abs(total - ref_duration) > tolerance:
        raise VerifyError(f"{label}: 分段时长总和 {total:.3f}s 与源 {ref_duration:.3f}s 相差过大(>{tolerance:.3f}s)")
    return total


def check_duration_approx(path: Path, backend: MediaBackend, expected: float, label: str) -> float:
    """断言输出时长 ≈ 期望值（容差 DURATION_TOL）。返回实际时长。"""
    actual = backend.probe(path).duration
    if abs(actual - expected) > DURATION_TOL:
        raise VerifyError(f"{label}: 时长 {actual:.3f}s 与期望 {expected:.3f}s 相差过大(>{DURATION_TOL}s)")
    return actual


def warn_size(path: Path, limit_gb: float | None, name: str) -> None:
    """超过 size_limit_gb 时告警（不阻断）。"""
    if limit_gb is None or limit_gb <= 0:
        return
    gb = path.stat().st_size / 1e9
    if gb > limit_gb:
        print(f"[!] {name}: {path.name} 大小 {gb:.2f}GB 超过 size_limit_gb={limit_gb}GB，建议增加/调整切点")
