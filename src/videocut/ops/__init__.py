"""内置操作：import 即完成注册。"""

from videocut.ops import remove as _remove  # noqa: F401  (导入以注册)
from videocut.ops import split as _split  # noqa: F401  (导入以注册)
from videocut.ops.base import Operation, build_operation, register

__all__ = ["Operation", "register", "build_operation"]
