"""领域异常定义与进程退出码映射。

退出码约定：
  0 = 成功
  1 = 配置 / 参数错误
  2 = 媒体后端（ffmpeg/ffprobe）执行失败
  3 = 输出校验失败
"""

from __future__ import annotations

EXIT_OK = 0
EXIT_CONFIG = 1
EXIT_MEDIA = 2
EXIT_VERIFY = 3


class VideoCutError(Exception):
    """项目异常基类，CLI 层按 exit_code 退出。"""

    exit_code = EXIT_CONFIG

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ConfigError(VideoCutError):
    """配置或参数错误（文件缺失、时间非法、切点越界等）。"""

    exit_code = EXIT_CONFIG


class MediaBackendError(VideoCutError):
    """ffmpeg/ffprobe 调用失败。"""

    exit_code = EXIT_MEDIA


class VerifyError(VideoCutError):
    """输出文件校验失败（流不匹配、时长不吻合等）。"""

    exit_code = EXIT_VERIFY
