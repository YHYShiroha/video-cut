"""配置解析与校验单元测试。"""

from __future__ import annotations

import pydantic
import pytest

from videocut.config import VideoConfig, load_config, parse_time
from videocut.errors import ConfigError

# ---------- parse_time ----------

def test_parse_time_basic():
    assert parse_time("0:05:00") == 300.0
    assert parse_time("1:10:00.500") == 4200.5
    assert parse_time("1:30") == 90.0
    assert parse_time("90") == 90.0
    assert parse_time(90) == 90.0
    assert parse_time(90.5) == 90.5


def test_parse_time_invalid():
    for bad in ["", "  ", "abc", "1:2:3:4", "-5", "1:xx", "0:00:-1"]:
        with pytest.raises(ConfigError):
            parse_time(bad)


# ---------- 结构校验（model_validate 抛 ValidationError） ----------

def test_valid_split_config():
    cfg = VideoConfig.model_validate(
        {"input": {"path": "D:/a.mp4"}, "pipeline": [{"op": "split", "cut_points": ["0:00:01"]}]}
    )
    assert cfg.pipeline[0].op == "split"
    assert cfg.pipeline[0].cut_points == [1.0]


def test_valid_remove_config():
    cfg = VideoConfig.model_validate(
        {
            "input": {"path": "D:/a.mp4"},
            "pipeline": [{"op": "remove", "ranges": [{"start": "0:00:01", "end": "0:00:02"}]}],
        }
    )
    assert cfg.pipeline[0].op == "remove"


def test_unknown_op():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate({"input": {"path": "x"}, "pipeline": [{"op": "nope"}]})


def test_empty_pipeline():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate({"input": {"path": "x"}, "pipeline": []})


def test_split_points_and_parts_mutually_exclusive():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate(
            {
                "input": {"path": "x"},
                "pipeline": [{"op": "split", "cut_points": ["0:00:01"], "parts": 2}],
            }
        )


def test_split_parts_min():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate({"input": {"path": "x"}, "pipeline": [{"op": "split", "parts": 1}]})


def test_split_cut_points_must_increase():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate(
            {
                "input": {"path": "x"},
                "pipeline": [{"op": "split", "cut_points": ["0:00:05", "0:00:03"]}],
            }
        )


def test_remove_range_must_increase():
    with pytest.raises(pydantic.ValidationError):
        VideoConfig.model_validate(
            {
                "input": {"path": "x"},
                "pipeline": [{"op": "remove", "ranges": [{"start": "0:00:10", "end": "0:00:05"}]}],
            }
        )


# ---------- load_config（抛 ConfigError） ----------

def test_load_config_ok(tmp_path):
    src = tmp_path / "video.mp4"
    src.write_bytes(b"x")
    cfg_file = tmp_path / "cfg.yml"
    cfg_file.write_text(
        f"input:\n  path: {src.as_posix()}\npipeline:\n  - op: split\n    parts: 2\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert cfg.input.path == src
    assert cfg.pipeline[0].parts == 2


def test_load_config_missing_file(tmp_path):
    with pytest.raises(ConfigError):
        load_config(tmp_path / "no_such.yml")


def test_load_config_missing_input(tmp_path):
    cfg_file = tmp_path / "cfg.yml"
    cfg_file.write_text("input:\n  path: D:/no/such.mp4\npipeline:\n  - op: split\n    parts: 2\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(cfg_file)


def test_load_config_bad_yaml(tmp_path):
    cfg_file = tmp_path / "cfg.yml"
    cfg_file.write_text("input: [unclosed\n  path: x\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(cfg_file)
