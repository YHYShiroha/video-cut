"""分P分割操作：按切点（关键帧对齐）切成 N+1 段，每段 ``-c copy`` 无损。"""

from __future__ import annotations

from pathlib import Path

from videocut.errors import ConfigError
from videocut.ops.base import Operation, register
from videocut.utils import EPS, fmt_ts, progress_bar, snap
from videocut.verify import check_duration_sum, check_streams_match, warn_audio_for_bilibili, warn_size


@register("split")
class SplitOp(Operation):
    def _resolve(self, inputs: list[Path]):
        src = Path(inputs[0])
        backend = self.ctx.backend
        meta = backend.probe(src)
        duration = meta.duration
        warn_audio_for_bilibili(meta)
        if self.ctx.verbose:
            print(f"  源文件: {src}  时长 {fmt_ts(duration)}  {meta.size_bytes / 1e9:.1f} GB")
        is_mp4 = "mp4" in meta.format_name or "mov" in meta.format_name
        if is_mp4:
            print("  [i] 正在读取关键帧索引…")
        else:
            print("  [i] 正在分析视频关键帧…（非 MP4，大文件可能需要较长时间）")
        kf_times = [k.pts_time for k in backend.list_keyframes(src)]

        params = self.params
        if params.cut_points is not None:
            desired = [float(t) for t in params.cut_points]
        else:
            desired = [duration * i / params.parts for i in range(1, params.parts)]

        # 期望切点必须在 (0, duration) 开区间内，否则会产生空段
        for t in desired:
            if t <= EPS or t >= duration - EPS:
                raise ConfigError(f"split 切点 {t:.3f}s 超出输入时长 {fmt_ts(duration)}（切点须在开区间内）")

        # 吸附到关键帧
        snapped = [snap(t, kf_times, params.keyframe_snap) for t in desired]

        # 去重：多个期望切点吸附到同一关键帧 → 会产出空段，合并
        unique: list[float] = []
        for c in snapped:
            if unique and abs(c - unique[-1]) <= EPS:
                print(f"[!] 切点 {c:.3f}s 与前一切点吸附到同一关键帧，已合并")
                continue
            unique.append(c)
        unique.sort()

        # 构造段区间 [0,c1], [c1,c2], ..., [cn,end]
        segments: list[tuple[float, float | None]] = []
        cursor = 0.0
        for c in unique:
            segments.append((cursor, c))
            cursor = c
        segments.append((cursor, None))
        return src, meta, segments

    def _output_path(self, index: int, a: float, b: float | None) -> Path:
        pattern = self.ctx.cfg.output.name_pattern_split
        name = pattern.format(
            prefix=self.ctx.cfg.output.prefix,
            index=index,
            start=fmt_ts(a),
            end=fmt_ts(b) if b is not None else "end",
        )
        return self.ctx.output_dir / name

    def run(self, inputs: list[Path]) -> list[Path]:
        src, meta, segments = self._resolve(inputs)
        backend = self.ctx.backend
        map_spec = self.ctx.cfg.streams.map or None
        outputs: list[Path] = []
        n = len(segments)
        for i, (a, b) in enumerate(segments, start=1):
            out = self._output_path(i, a, b)
            total = (b if b is not None else meta.duration) - a
            bar = progress_bar(total, f"[{i}/{n}] {out.name}")
            last = {"t": 0.0}

            def _cb(out_t: float, _total) -> None:
                delta = out_t - last["t"]
                last["t"] = out_t
                if delta > 0:
                    bar.update(delta)

            try:
                backend.cut(src, a, b, out, map_spec=map_spec, progress=_cb, total=total)
            finally:
                bar.close()
            out_meta = backend.probe(out)
            check_streams_match(out_meta, meta, out.name)
            warn_size(out, self.params.size_limit_gb, out.name)
            outputs.append(out)
        check_duration_sum(outputs, backend, meta.duration, "split")
        return outputs

    def plan(self, inputs: list[Path]) -> str:
        src, meta, segments = self._resolve(inputs)
        lines = [f"split: {src.name} -> {len(segments)} 段（源时长 {fmt_ts(meta.duration)}）"]
        for i, (a, b) in enumerate(segments, start=1):
            end = fmt_ts(b) if b is not None else "END"
            lines.append(f"  P{i:02d}  {fmt_ts(a)} ~ {end}  ->  {self._output_path(i, a, b).name}")
        return "\n".join(lines)
