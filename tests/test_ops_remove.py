"""remove 操作集成测试（真实 ffmpeg，合成样片）。"""

from __future__ import annotations

from conftest import make_cfg, make_ctx

from videocut.errors import ConfigError
from videocut.ops import build_operation


def test_remove_one_range(sample_clip, tmp_path):
    # 移除 2s ~ 4s（关键帧在整数秒，吸附后仍为 2~4）
    cfg = make_cfg(sample_clip, [{"op": "remove", "ranges": [{"start": "0:00:02", "end": "0:00:04"}]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    outputs = op.run([sample_clip])

    assert len(outputs) == 1
    dur = ctx.backend.probe(outputs[0]).duration
    assert abs(dur - 6.0) < 0.4
    src_meta = ctx.backend.probe(sample_clip)
    out_meta = ctx.backend.probe(outputs[0])
    assert out_meta.video.codec_name == src_meta.video.codec_name
    assert (out_meta.video.width, out_meta.video.height) == (src_meta.video.width, src_meta.video.height)


def test_remove_multiple_ranges(sample_clip, tmp_path):
    # 移除 1~2 和 5~6 → 保留 [0,1] [2,5] [6,8] → 总时长 6s
    cfg = make_cfg(
        sample_clip,
        [{"op": "remove", "ranges": [{"start": "0:00:01", "end": "0:00:02"}, {"start": "0:00:05", "end": "0:00:06"}]}],
        tmp_path,
    )
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    outputs = op.run([sample_clip])

    assert len(outputs) == 1
    dur = ctx.backend.probe(outputs[0]).duration
    assert abs(dur - 6.0) < 0.4


def test_remove_overlapping_ranges(sample_clip, tmp_path):
    # 重叠区间应合并：移除 1~4 和 3~5 → 合并为 1~5 → 保留 [0,1]+[5,8] = 4s
    cfg = make_cfg(
        sample_clip,
        [{"op": "remove", "ranges": [{"start": "0:00:01", "end": "0:00:04"}, {"start": "0:00:03", "end": "0:00:05"}]}],
        tmp_path,
    )
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    outputs = op.run([sample_clip])
    dur = ctx.backend.probe(outputs[0]).duration
    assert abs(dur - 4.0) < 0.4


def test_remove_cover_whole_video(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "remove", "ranges": [{"start": "0:00:00", "end": "0:00:10"}]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    try:
        op.run([sample_clip])
        assert False, "应抛出 ConfigError"
    except ConfigError:
        pass


def test_remove_dry_run_plan(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "remove", "ranges": [{"start": "0:00:02", "end": "0:00:04"}]}], tmp_path)
    ctx = make_ctx(cfg, tmp_path)
    op = build_operation(cfg.pipeline[0], ctx)

    plan_text = op.plan([sample_clip])
    assert "remove:" in plan_text
    assert "sample_edited.mp4" in plan_text
