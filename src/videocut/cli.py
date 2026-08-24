"""命令行入口（console script: videocut）。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from videocut.config import load_config
from videocut.errors import EXIT_OK, VideoCutError
from videocut.pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="videocut",
        description="B站大视频无损处理工具：分P分割 + 时间段剪切（ffmpeg -c copy 零重编码）",
    )
    parser.add_argument("-c", "--config", required=True, metavar="FILE", help="YAML 配置文件路径")
    parser.add_argument("-n", "--dry-run", action="store_true", help="只解析配置 + 探测 + 打印各操作计划，不执行")
    parser.add_argument("--verbose", action="store_true", help="覆盖 logging.verbose，打印详细日志")
    parser.add_argument("--keep-temp", action="store_true", help="保留 output/.work/ 中间文件（调试）")
    return parser


def _print_summary(outputs: list[Path]) -> None:
    print("\n" + "=" * 56)
    print("完成！输出文件：")
    for p in outputs:
        gb = p.stat().st_size / 1e9
        print(f"  {p}  ({gb:.2f} GB)")
    print("=" * 56)


def main(argv: list[str] | None = None) -> int:
    # Windows 控制台默认 GBK：任何无法编码的字符都会崩，errors="replace" 兜底
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
        outputs = run_pipeline(
            cfg,
            dry_run=args.dry_run,
            verbose=args.verbose,
            keep_temp=args.keep_temp,
        )
        if not args.dry_run:
            _print_summary(outputs)
        return EXIT_OK
    except VideoCutError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
