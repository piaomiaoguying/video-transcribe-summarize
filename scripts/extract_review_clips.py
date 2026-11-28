#!/usr/bin/env python3
"""提取转录质量复核所需的头、中、尾音频片段。"""

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path


def parse_range(value: str) -> tuple[float, float]:
    try:
        start_text, end_text = value.split("-", 1)
        start, end = float(start_text), float(end_text)
    except ValueError as error:
        raise argparse.ArgumentTypeError("时间范围应为秒数，例如 0-20") from error
    if start < 0 or end <= start:
        raise argparse.ArgumentTypeError("时间范围必须满足 0 <= 开始 < 结束")
    return start, end


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--range", dest="ranges", action="append", type=parse_range, required=True)
    parser.add_argument(
        "--ffmpeg",
        default=os.environ.get("CLAUDE_TRANSCRIBE_FFMPEG"),
        help="默认从 PATH 查找",
    )
    args = parser.parse_args()

    if not args.source.is_file():
        raise SystemExit(f"媒体文件不存在：{args.source}")
    ffmpeg = args.ffmpeg or shutil.which("ffmpeg")
    if not ffmpeg or (not Path(ffmpeg).is_file() and not shutil.which(ffmpeg)):
        raise SystemExit(f"未找到 FFmpeg：{args.ffmpeg or 'ffmpeg'}")
    ffmpeg = str(Path(ffmpeg)) if Path(ffmpeg).is_file() else shutil.which(ffmpeg)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for index, (start, end) in enumerate(args.ranges, start=1):
        output = args.output_dir / f"review_{index:02d}_{start:g}-{end:g}.m4a"
        subprocess.run([
            ffmpeg, "-y", "-ss", str(start), "-to", str(end), "-i", str(args.source),
            "-vn", "-ac", "1", "-c:a", "aac", str(output),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        clips.append({"start": start, "end": end, "path": str(output)})
    print(json.dumps({"clips": clips}, ensure_ascii=False))


if __name__ == "__main__":
    main()
