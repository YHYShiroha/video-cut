"""split 操作集成测试（真实 ffmpeg，合成样片）。"""

from __future__ import annotations

import pytest
from conftest import make_cfg, make_ctx

from videocut.errors import ConfigError
from videocut.ops import build_operation


def test_split_by_cut_points(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "split", "cut_points": ["0:00:02", "0:00:05"]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    outputs = op.run([sample_clip])

    assert len(outputs) == 3
    names = [p.name for p in outputs]
    assert names == ["part_01.mp4", "part_02.mp4", "part_03.mp4"]  # 补零命名
    total = sum(ctx.backend.probe(p).duration for p in outputs)
    assert abs(total - 8.0) < 0.6
    # 每个输出与源流一致（编码/分辨率）
    src_meta = ctx.backend.probe(sample_clip)
    for p in outputs:
        m = ctx.backend.probe(p)
        assert m.video.codec_name == src_meta.video.codec_name
        assert (m.video.width, m.video.height) == (src_meta.video.width, src_meta.video.height)
        assert m.audio.codec_name == src_meta.audio.codec_name


def test_split_equal_parts(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "split", "parts": 4}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    outputs = op.run([sample_clip])

    assert len(outputs) == 4
    total = sum(ctx.backend.probe(p).duration for p in outputs)
    assert abs(total - 8.0) < 0.8


def test_split_cut_point_out_of_range(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "split", "cut_points": ["0:00:20"]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    with pytest.raises(ConfigError):
        op.run([sample_clip])


def test_split_dry_run_plan(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "split", "cut_points": ["0:00:04"]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    plan_text = op.plan([sample_clip])
    assert "split:" in plan_text
    assert "part_01.mp4" in plan_text and "part_02.mp4" in plan_text
    # plan() 不产出输出文件
    assert not list((tmp_path / "out").glob("part_*.mp4"))


def test_split_no_overwrite_guard(sample_clip, tmp_path):
    # overwrite=false 时目录已有内容 → run_pipeline 应报 ConfigError（通过 _prepare_output_dir）
    from videocut.errors import ConfigError
    from videocut.pipeline import run_pipeline

    cfg = make_cfg(
        sample_clip,
        [{"op": "split", "parts": 2}],
        tmp_path,
        **{"output": {"dir": str(tmp_path / "out"), "overwrite": False}},
    )
    # 预置一个输出文件制造非空
    (tmp_path / "out").mkdir(parents=True, exist_ok=True)
    (tmp_path / "out" / "existing.mp4").write_bytes(b"x")

    with pytest.raises(ConfigError):
        run_pipeline(cfg)
