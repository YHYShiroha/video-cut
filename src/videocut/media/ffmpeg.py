"""基于 ffmpeg / ffprobe 的媒体后端实现。"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from videocut.errors import MediaBackendError
from videocut.media.base import MediaBackend
from videocut.media.mp4index import parse_mp4_keyframes
from videocut.models import Keyframe, MediaInfo, StreamInfo


def _parse_int(value: object) -> int | None:
    try:
        return int(value) if value not in (None, "N/A") else None
    except (TypeError, ValueError):
        return None


def _parse_float(value: object) -> float | None:
    try:
        return float(value) if value not in (None, "N/A") else None
    except (TypeError, ValueError):
        return None


def _parse_fraction(value: object) -> float | None:
    """把 "30000/1001" / "30/1" 解析为浮点帧率。"""
    if not isinstance(value, str) or "/" not in value:
        return _parse_float(value)
    num, _, den = value.partition("/")
    try:
        num_f, den_f = float(num), float(den)
    except ValueError:
        return None
    if den_f == 0:
        return None
    return num_f / den_f


def _fmt_time(seconds: float) -> str:
    """ffmpeg -ss/-t 接受的秒数字符串（6 位小数，避免精度丢失导致定位偏移）。"""
    return f"{seconds:.6f}"


class FFmpegBackend(MediaBackend):
    """封装全部 ffmpeg/ffprobe 子进程调用（本项目唯一接触二进制的层）。"""

    name = "ffmpeg"

    def __init__(
        self,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
        extra_args: list[str] | None = None,
        verbose: bool = False,
    ):
        self._ffmpeg = ffmpeg_bin
        self._ffprobe = ffprobe_bin
        self._extra = extra_args or []
        self._verbose = verbose

    # ---------- 内部工具 ----------
    def _log_cmd(self, cmd: list[str]) -> None:
        if self._verbose:
            sys.stderr.write(f"$ {' '.join(shlex.quote(str(c)) for c in cmd)}\n")

    def _run(self, cmd: list[str], timeout: float | None = 3600) -> subprocess.CompletedProcess:
        self._log_cmd(cmd)
        try:
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise MediaBackendError(
                f"找不到可执行文件 {cmd[0]!r}，请确认已安装并加入 PATH（conda 环境已含 ffmpeg）"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise MediaBackendError(
                f"{cmd[0]} 执行超过 {timeout}s 仍未完成，已终止（可能是文件过大或已损坏）:\n{exc}"
            ) from exc

    def _run_ok(self, cmd: list[str], action: str, timeout: float | None = 3600) -> subprocess.CompletedProcess:
        proc = self._run(cmd, timeout=timeout)
        if proc.returncode != 0:
            raise MediaBackendError(f"{action}失败:\n{proc.stderr.strip()}")
        return proc

    def _ffprobe_json(self, cmd: list[str], timeout: float | None = 3600) -> dict:
        proc = self._run_ok(cmd, "ffprobe", timeout=timeout)
        try:
            return json.loads(proc.stdout or "{}")
        except json.JSONDecodeError as exc:
            raise MediaBackendError(f"ffprobe 输出解析失败:\n{proc.stdout[:500]}") from exc

    def _map_args(self, map_spec: list[str] | None) -> list[str]:
        if map_spec:
            return [arg for spec in map_spec for arg in ("-map", spec)]
        return ["-map", "0"]

    def _run_ffmpeg(
        self,
        cmd: list[str],
        action: str,
        *,
        progress=None,
        total: float | None = None,
    ) -> None:
        """执行 ffmpeg 并实时解析 ``-progress pipe:1`` 输出。

        ``progress`` 为可调用对象 ``f(out_seconds, total)``，用于更新进度条。
        进度行走 stdout，stderr 由后台线程持续排空（防止管道填满阻塞）。
        """
        full_cmd = cmd + ["-progress", "pipe:1"]
        self._log_cmd(full_cmd)
        try:
            proc = subprocess.Popen(
                full_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            raise MediaBackendError(
                f"找不到可执行文件 {cmd[0]!r}，请确认已安装并加入 PATH（conda 环境已含 ffmpeg）"
            ) from exc

        stderr_lines: deque[str] = deque(maxlen=200)

        def _drain_stderr() -> None:
            try:
                for line in proc.stderr:
                    stderr_lines.append(line)
            except (ValueError, OSError):
                pass

        drain = threading.Thread(target=_drain_stderr, daemon=True)
        drain.start()

        try:
            for raw in proc.stdout:
                line = raw.strip()
                if progress is None or not line:
                    continue
                if line.startswith("out_time_us="):
                    value = line.split("=", 1)[1]
                    try:
                        progress(int(value) / 1_000_000, total)
                    except ValueError:
                        pass
                elif line.startswith("out_time_ms="):
                    value = line.split("=", 1)[1]
                    try:
                        progress(int(value) / 1_000, total)
                    except ValueError:
                        pass
        finally:
            proc.wait()
        drain.join(timeout=5)

        if proc.returncode != 0:
            err = "".join(stderr_lines)[-2000:]
            raise MediaBackendError(f"{action}失败:\n{err}")

    # ---------- 接口实现 ----------
    def probe(self, path: Path) -> MediaInfo:
        data = self._ffprobe_json(
            [self._ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            timeout=60,
        )
        fmt = data.get("format", {})
        streams: list[StreamInfo] = []
        for s in data.get("streams", []):
            streams.append(
                StreamInfo(
                    index=int(s.get("index", 0)),
                    codec_type=str(s.get("codec_type", "?")),
                    codec_name=str(s.get("codec_name", "?")),
                    width=_parse_int(s.get("width")),
                    height=_parse_int(s.get("height")),
                    fps=_parse_fraction(s.get("r_frame_rate")),
                    bitrate=_parse_int(s.get("bit_rate")),
                    sample_rate=_parse_int(s.get("sample_rate")),
                    channels=_parse_int(s.get("channels")),
                )
            )
        duration = _parse_float(fmt.get("duration")) or max(
            (_parse_float(s.get("duration")) for s in data.get("streams", []) if s.get("duration")), default=0.0
        )
        return MediaInfo(
            path=Path(path),
            format_name=str(fmt.get("format_name", "?")),
            duration=float(duration),
            size_bytes=_parse_int(fmt.get("size")) or 0,
            streams=streams,
        )

    def _video_start_offset(self, path: Path) -> float:
        """视频流起始时间偏移（秒）。MP4 的 edit list / 起始 PTS 可能非 0，
        快速解析器按媒体时间轴从 0 起算，需加上该偏移才与 ffprobe 容器 PTS 一致（-ss 依赖）。"""
        data = self._ffprobe_json(
            [
                self._ffprobe, "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=start_time",
                "-of", "json",
                str(path),
            ],
            timeout=60,
        )
        streams = data.get("streams", [])
        if streams:
            return _parse_float(streams[0].get("start_time")) or 0.0
        return 0.0

    def list_keyframes(self, path: Path, use_fast: bool = True) -> list[Keyframe]:
        # 快速路径：只读 MP4 moov（毫秒级）；失败（非 MP4/解析异常）回退 ffprobe 全量扫描
        if use_fast:
            fast = parse_mp4_keyframes(Path(path))
            if fast is not None:
                offset = self._video_start_offset(path)
                if offset:
                    fast = [Keyframe(pts_time=k.pts_time + offset, pkt_pos=k.pkt_pos) for k in fast]
                return fast
        data = self._ffprobe_json(
            [
                self._ffprobe,
                "-v", "error",
                "-select_streams", "v:0",
                "-skip_frame", "nokey",
                "-show_frames",
                "-show_entries", "frame=pts_time,pkt_pos",
                "-of", "json",
                str(path),
            ],
            timeout=3600,
        )
        keyframes: list[Keyframe] = []
        for f in data.get("frames", []):
            pts = _parse_float(f.get("pts_time"))
            if pts is None:
                continue
            keyframes.append(Keyframe(pts_time=float(pts), pkt_pos=_parse_int(f.get("pkt_pos")) or 0))
        return keyframes

    def cut(
        self,
        src: Path,
        a: float,
        b: float | None,
        dst: Path,
        map_spec: list[str] | None = None,
        progress=None,
        total: float | None = None,
    ) -> Path:
        # `-ss` 输入定位会落到"不超过该时间的最近关键帧"。切点本身是关键帧时，
        # 加 1ms 偏移确保精确命中（否则微小浮点误差可能落到前一关键帧造成重叠）。
        seek = a if a <= 0 else a + 0.001
        cmd = [
            self._ffmpeg, "-y",
            "-ss", _fmt_time(seek),
            "-i", str(src),
            *self._map_args(map_spec),
            "-c", "copy",
            "-avoid_negative_ts", "make_zero",
        ]
        if b is not None:
            cmd += ["-t", _fmt_time(b - a)]
        cmd += self._extra + [str(dst)]
        self._run_ffmpeg(
            cmd,
            f"切割 {src.name} [{a:.3f}, {b if b is not None else 'end'}) -> {dst.name}",
            progress=progress,
            total=total,
        )
        return dst

    def concat(
        self,
        files: list[Path],
        dst: Path,
        map_spec: list[str] | None = None,
        progress=None,
        total: float | None = None,
    ) -> Path:
        if not files:
            raise MediaBackendError("concat 输入为空")
        list_file = dst.with_suffix(".concat.txt")
        lines = "\n".join(f"file '{p.resolve().as_posix()}'" for p in files)
        list_file.write_text(lines + "\n", encoding="utf-8")
        try:
            cmd = [
                self._ffmpeg, "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_file),
                *self._map_args(map_spec),
                "-c", "copy",
                "-avoid_negative_ts", "make_zero",
                *self._extra,
                str(dst),
            ]
            self._run_ffmpeg(
                cmd,
                f"拼接 {len(files)} 个文件 -> {dst.name}",
                progress=progress,
                total=total,
            )
        finally:
            list_file.unlink(missing_ok=True)
        return dst

    def remux(self, src: Path, dst: Path, map_spec: list[str] | None = None) -> Path:
        cmd = [
            self._ffmpeg, "-y",
            "-i", str(src),
            *self._map_args(map_spec),
            "-c", "copy",
            "-movflags", "+faststart",
            *self._extra,
            str(dst),
        ]
        self._run_ffmpeg(cmd, f"重封装 {src.name} -> {dst.name}")
        return dst

    def hash_stream(self, path: Path, stream: str, algo: str = "md5") -> str:
        proc = self._run_ok(
            [
                self._ffmpeg, "-v", "error",
                "-i", str(path),
                "-map", stream,
                "-c", "copy",
                "-f", "hash", "-hash", algo,
                "-",
            ],
            f"计算 {stream} 流哈希",
        )
        # 输出形如 "MD5=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
        for line in proc.stdout.splitlines():
            if "=" in line:
                return line.split("=", 1)[1].strip()
        return proc.stdout.strip()

    def count_frames(self, path: Path, stream: str = "v:0") -> int:
        data = self._ffprobe_json(
            [
                self._ffprobe,
                "-v", "error",
                "-select_streams", stream,
                "-count_frames",
                "-show_entries", "stream=nb_read_frames",
                "-of", "json",
                str(path),
            ]
        )
        streams = data.get("streams", [])
        if not streams:
            raise MediaBackendError(f"count_frames: 未找到流 {stream} in {path}")
        frames = _parse_int(streams[0].get("nb_read_frames"))
        if frames is None:
            raise MediaBackendError(f"count_frames: 无法统计帧数 in {path}")
        return frames
