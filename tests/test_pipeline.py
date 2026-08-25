"""管线编排集成测试（真实 ffmpeg）。"""

from __future__ import annotations

from conftest import make_cfg

from videocut.media import get_backend
from videocut.pipeline import run_pipeline


def test_pipeline_split_mkv_input(sample_clip_mkv, tmp_path):
    """非 MP4（MKV）源应自动无损重封装为 MP4 后正确分割（时长校验通过）。"""
    cfg = make_cfg(
        sample_clip_mkv,
        [{"op": "split", "cut_points": ["0:00:03"]}],
        tmp_path,
    )
    outputs = run_pipeline(cfg)

    assert len(outputs) == 2
    assert all(p.exists() for p in outputs)
    backend = get_backend(cfg)
    total = sum(backend.probe(p).duration for p in outputs)
    src_dur = backend.probe(sample_clip_mkv).duration
    assert abs(total - src_dur) < 0.6


def test_pipeline_remove_then_split(sample_clip, tmp_path):
    # 先移除 2~4，再均分 2 段 → 每段约 3s
    cfg = make_cfg(
        sample_clip,
        [
            {"op": "remove", "ranges": [{"start": "0:00:02", "end": "0:00:04"}]},
            {"op": "split", "parts": 2},
        ],
        tmp_path,
    )
    outputs = run_pipeline(cfg)

    assert len(outputs) == 2
    assert all(p.exists() for p in outputs)
    # 中间文件（.work）已被清理
    work_dir = tmp_path / "out" / ".work"
    assert not work_dir.exists() or not any(work_dir.iterdir())


def test_pipeline_dry_run_no_files(sample_clip, tmp_path):
    cfg = make_cfg(
        sample_clip,
        [{"op": "split", "cut_points": ["0:00:04"]}],
        tmp_path,
    )
    outputs = run_pipeline(cfg, dry_run=True)
    assert outputs == []
    # 不产出输出文件
    out_dir = tmp_path / "out"
    assert not out_dir.exists() or not [p for p in out_dir.rglob("*.mp4")]


def test_pipeline_keep_temp(sample_clip, tmp_path):
    cfg = make_cfg(sample_clip, [{"op": "remove", "ranges": [{"start": "0:00:02", "end": "0:00:04"}]}], tmp_path)
    outputs = run_pipeline(cfg, keep_temp=True)

    assert len(outputs) == 1
    work_dir = tmp_path / "out" / ".work"
    assert work_dir.exists()
    assert len(list(work_dir.glob("keep_*.mp4"))) == 2
