"""videocut —— B站大视频无损处理工具。

基于 ffmpeg 流复制（-c copy）与关键帧对齐，实现：
  - split   分P分割：按时间点切为 N+1 段（每段 <16GB，供 B 站多P投稿）
  - remove  时间段剪切：删除一个或多个指定时间段，输出拼接后的单个视频
可组合管线执行，架构可插拔（操作注册表 + 媒体后端抽象）。
"""

from videocut.errors import (
    ConfigError,
    MediaBackendError,
    VerifyError,
    VideoCutError,
)

__version__ = "0.1.0"

__all__ = ["VideoCutError", "ConfigError", "MediaBackendError", "VerifyError", "__version__"]
