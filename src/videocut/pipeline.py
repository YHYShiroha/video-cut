"""操作管线编排：按序执行配置中的操作，上一步输出作为下一步输入。"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from videocut.config import VideoConfig
from videocut.errors import ConfigError
from videocut.media import get_backend
from videocut.media.base import MediaBackend
from videocut.ops import build_operation
from videocut.utils import is_mp4_format


@dataclass
class PipelineContext:
    """贯穿一次运行的操作上下文（操作只依赖此上下文，不直接接触全局）。"""

    cfg: VideoConfig
    backend: MediaBackend
    output_dir: Path
    work_dir: Path
    verbose: bool = False
    keep_temp: bool = False


def run_pipeline(
    cfg: VideoConfig,
    *,
    dry_run: bool = False,
    verbose: bool | None = None,
    keep_temp: bool = False,
) -> list[Path]:
    """执行整条管线，返回最终输出文件列表。"""
    resolved_verbose = cfg.logging.verbose if verbose is None else verbose
    backend = get_backend(cfg, verbose=resolved_verbose)
    output_dir = _prepare_output_dir(cfg.output.dir, cfg.output.overwrite)
    work_dir = output_dir / ".work"
    work_dir.mkdir(parents=True, exist_ok=True)

    ctx = PipelineContext(
        cfg=cfg,
        backend=backend,
        output_dir=output_dir,
        work_dir=work_dir,
        verbose=cfg.logging.verbose if verbose is None else verbose,
        keep_temp=keep_temp,
    )

    inputs: list[Path] = [cfg.input.path]
    outputs: list[Path] = []
    try:
        # 非 MP4 源（如 MKV）先无损重封装为 MP4：修复 Matroska -ss 定位不精确的问题，
        # 并让后续操作走已验证的 MP4 精确路径（含快速关键帧解析）。
        # dry-run 不执行 ffmpeg，保持源文件原样（仅探测/预览）。
        if not dry_run:
            inputs = _normalize_input(backend, cfg, inputs[0], work_dir)
        total = len(cfg.pipeline)
        for idx, entry in enumerate(cfg.pipeline):
            op = build_operation(entry, ctx)
            is_last = idx == total - 1
            if dry_run:
                print(f"[{op.name}]\n{op.plan(inputs)}\n")
                continue
            print(f">> 执行 [{op.name}] ...")
            outputs = op.run(inputs)
            if not is_last:
                # 中间产物移到 work_dir，输出目录只保留最终产物
                moved: list[Path] = []
                for p in outputs:
                    if p.parent == output_dir:
                        mp = work_dir / p.name
                        p.replace(mp)
                        moved.append(mp)
                    else:
                        moved.append(p)
                outputs = moved
            inputs = outputs
    finally:
        if not keep_temp:
            shutil.rmtree(work_dir, ignore_errors=True)
    return outputs


def _normalize_input(backend: MediaBackend, cfg: VideoConfig, src: Path, work_dir: Path) -> list[Path]:
    """源容器非 MP4/MOV 时，无损重封装（-c copy）为 MP4；已是 MP4 则原样返回。"""
    meta = backend.probe(src)
    if is_mp4_format(meta.format_name):
        return [src]
    norm = work_dir / f"{Path(src).stem}.mp4"
    print(f"  [i] 源容器为 {meta.format_name}（非 MP4），先无损重封装为 MP4（-c copy）…")
    backend.remux(src, norm, map_spec=cfg.streams.map or None)
    return [norm]


def _prepare_output_dir(d: Path, overwrite: bool) -> Path:
    d = Path(d)
    if d.exists():
        if not overwrite:
            non_hidden = [p for p in d.iterdir() if not p.name.startswith(".")]
            if non_hidden:
                raise ConfigError(f"输出目录非空且 output.overwrite=false: {d}")
    else:
        d.mkdir(parents=True, exist_ok=True)
    return d
