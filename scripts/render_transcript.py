#!/usr/bin/env python3
"""将标准转录 JSON 渲染为含时间索引的 Markdown 文字稿。"""

import argparse
import json
import math
from pathlib import Path


def timestamp(seconds: float, *, round_up: bool = False) -> str:
    total = math.ceil(seconds) if round_up else math.floor(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input_json", type=Path)
    parser.add_argument("output_markdown", type=Path)
    parser.add_argument("--title")
    parser.add_argument("--section-minutes", type=int, default=5)
    args = parser.parse_args()

    data = json.loads(args.input_json.read_text(encoding="utf-8"))
    source = Path(data["source"])
    title = args.title or source.stem
    section_seconds = args.section_minutes * 60
    quality = data.get("quality", {})
    is_low_confidence = quality.get("status") in {"review_required", "poor"}
    reconstruction_mode = data.get("processing_mode") == "context_reconstruction"
    heading = "上下文重建稿（低置信）" if reconstruction_mode else ("自动转录初稿" if is_low_confidence else "完整转录")
    notice = (
        "基于低质量自动转录的上下文重建，仅供理解主题与按时间回看；不是逐字引述，也不构成对人名、数字、缩写或具体功能的事实确认。"
        if reconstruction_mode
        else (
            "自动质量检查发现分段或文本可信度异常；此稿仅供按时间索引回看原媒体，"
            "不得将专有名词、数字、缩写或具体功能表述视为已核实事实。"
            if is_low_confidence
            else "人名、产品名、数字、英文缩写及听不清内容建议结合原媒体核对。"
        )
    )
    lines = [
        f"# {title}｜{heading}", "",
        f"> 来源：{source.name}；自动语音转录。{notice}", "",
    ]
    current_section = None
    for segment in data["segments"]:
        section = int(segment["start"] // section_seconds) * section_seconds
        if section != current_section:
            current_section = section
            end = min(section + section_seconds, data["source_duration"])
            lines.extend([f"## {timestamp(section)}–{timestamp(end)}", ""])
        segment_text = segment['text']
        if reconstruction_mode and segment.get('confidence') == 'low':
            segment_text = f"【低置信重建】{segment_text}"
        lines.extend([
            f"`{timestamp(segment['start'])}–{timestamp(segment['end'], round_up=True)}` {segment_text}", ""
        ])
    args.output_markdown.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
