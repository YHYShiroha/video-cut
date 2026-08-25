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
