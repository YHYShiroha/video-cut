"""时间段剪切移除操作：删除一个或多个时间段，保留区间 ``-c copy`` 抽出后 concat 拼接。"""

from __future__ import annotations

from pathlib import Path

from videocut.errors import ConfigError
from videocut.ops.base import Operation, register
from videocut.utils import EPS, fmt_ts, progress_bar, snap
from videocut.verify import check_duration_approx, check_streams_match, warn_audio_for_bilibili


@register("remove")
class RemoveOp(Operation):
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

        # 每个区间两端吸附到关键帧，保证边界干净（默认宁可多删一个 GOP）。
        # 起点<=0 → 取 0；终点>=时长 → 取时长（视频结尾无需关键帧）。
        removed: list[tuple[float, float]] = []
        for r in self.params.ranges:
            if float(r.start) <= EPS:
                a = 0.0
            else:
                a = max(0.0, snap(float(r.start), kf_times, self.params.keyframe_snap_start))
            if float(r.end) >= duration - EPS:
                b = duration
            else:
                b = min(duration, snap(float(r.end), kf_times, self.params.keyframe_snap_end))
            if b - a <= EPS:
                print(f"[!] 区间 [{fmt_ts(r.start)}, {fmt_ts(r.end)}] 吸附后长度过小，已跳过")
                continue
            removed.append((a, b))
        if not removed:
            raise ConfigError("remove: 没有有效移除区间")

        # 排序 + 合并重叠区间
        removed.sort()
        merged: list[tuple[float, float]] = []
        for a, b in removed:
            if merged and a <= merged[-1][1] + EPS:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))

        # 计算保留区间（补集）
        kept: list[tuple[float, float | None]] = []
        cursor = 0.0
        for a, b in merged:
            if a > cursor + EPS:
                kept.append((cursor, a))
            cursor = max(cursor, b)
        if cursor < duration - EPS:
            kept.append((cursor, None))
        if not kept:
            raise ConfigError("remove: 移除区间覆盖了整个视频，无可保留内容")
        return src, meta, merged, kept

    def _output_path(self, src: Path) -> Path:
        pattern = self.ctx.cfg.output.name_pattern_remove
        name = pattern.format(stem=src.stem)
        return self.ctx.output_dir / name

    def run(self, inputs: list[Path]) -> list[Path]:
        src, meta, merged, kept = self._resolve(inputs)
        backend = self.ctx.backend
        map_spec = self.ctx.cfg.streams.map or None
        tmp_files: list[Path] = []
        n = len(kept)
        for i, (a, b) in enumerate(kept, start=1):
            out = self.ctx.work_dir / f"keep_{i:02d}.mp4"
            total = (b if b is not None else meta.duration) - a
            bar = progress_bar(total, f"[{i}/{n}] 保留段 keep_{i:02d}.mp4")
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
            tmp_files.append(out)

        dst = self._output_path(src)
        concat_total = sum((b if b is not None else meta.duration) - a for a, b in kept)
        bar = progress_bar(concat_total, f"拼接 {n} 段 -> {dst.name}")
        last2 = {"t": 0.0}

        def _cb2(out_t: float, _total) -> None:
            delta = out_t - last2["t"]
            last2["t"] = out_t
            if delta > 0:
                bar.update(delta)

        try:
            backend.concat(tmp_files, dst, map_spec=map_spec, progress=_cb2, total=concat_total)
        finally:
            bar.close()

        # 校验：流一致 + 时长 ≈ 源时长 − 移除时长
        out_meta = backend.probe(dst)
        check_streams_match(out_meta, meta, dst.name)
        removed_total = sum(b - a for a, b in merged)
        check_duration_approx(dst, backend, meta.duration - removed_total, dst.name)
        # 临时段由 pipeline 统一清理（keep_temp 时保留在 output/.work/）
        return [dst]

    def plan(self, inputs: list[Path]) -> str:
        src, meta, merged, kept = self._resolve(inputs)
        lines = [f"remove: {src.name}（源时长 {fmt_ts(meta.duration)}）"]
        for a, b in merged:
            lines.append(f"  移除  {fmt_ts(a)} ~ {fmt_ts(b)}")
        lines.append(f"  保留  {len(kept)} 段  ->  {self._output_path(src).name}")
        for i, (a, b) in enumerate(kept, start=1):
            end = fmt_ts(b) if b is not None else "END"
            lines.append(f"    keep_{i:02d}  {fmt_ts(a)} ~ {end}")
        return "\n".join(lines)
