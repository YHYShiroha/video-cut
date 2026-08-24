"""操作注册表与基类（扩展核心）。

新增一个操作：
  1. 新建 ``ops/<name>.py``，定义 ``@register("<name>")`` 的 ``Operation`` 子类；
  2. 在 ``ops/__init__.py`` import 该模块（自动注册）；
  3. 在 ``config.py`` 的 ``OpConfig`` 判别联合中加入其参数模型；
  4. 完成——管线 / CLI / 校验零改动。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import TYPE_CHECKING

from videocut.errors import ConfigError

if TYPE_CHECKING:
    from pydantic import BaseModel

    from videocut.pipeline import PipelineContext

_REGISTRY: dict[str, type["Operation"]] = {}


def register(name: str):
    """类装饰器：把操作登记到全局注册表。"""

    def deco(cls: type["Operation"]) -> type["Operation"]:
        cls.name = name
        _REGISTRY[name] = cls
        return cls

    return deco


class Operation(ABC):
    """操作基类。子类须实现 ``run`` 与 ``plan``。"""

    name: str = ""

    def __init__(self, params: "BaseModel", ctx: "PipelineContext"):
        self.params = params
        self.ctx = ctx

    @abstractmethod
    def run(self, inputs: list[Path]) -> list[Path]:
        """执行操作，返回输出文件列表（作为下一步输入）。"""

    @abstractmethod
    def plan(self, inputs: list[Path]) -> str:
        """dry-run：探测 + 计算切点/区间，返回可读计划文本（不执行 ffmpeg）。"""


def build_operation(params: "BaseModel", ctx: "PipelineContext") -> Operation:
    """按参数模型里的 ``op`` 字段实例化操作。"""
    op_name = getattr(params, "op", None)
    op_cls = _REGISTRY.get(op_name)
    if op_cls is None:
        raise ConfigError(f"未知操作 {op_name!r}，可用: {sorted(_REGISTRY)}")
    return op_cls(params, ctx)


__all__ = ["Operation", "register", "build_operation"]
