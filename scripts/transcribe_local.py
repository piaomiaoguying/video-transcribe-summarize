#!/usr/bin/env python3
"""本地 MLX Whisper 转录：单进程完成验证、音频提取、转录和质量检查。"""

import argparse
import contextlib
import io
import os
import json
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path


def command_output(command: list[str]) -> str:
    return subprocess.check_output(command, text=True, stderr=subprocess.PIPE)


def probe_duration(ffprobe: str, media: Path) -> float:
    output = command_output([
        ffprobe, "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(media),
    ]).strip()
    return float(output)


def find_tool(name: str, preferred: str | None) -> str:
    if preferred and Path(preferred).is_file() and Path(preferred).stat().st_mode & 0o111:
        return preferred
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"未找到可用的 {name}")
    return found


def quality_check(segments: list[dict], source_duration: float, terms: list[str]) -> dict:
    last_end = max((item["end"] for item in segments), default=0.0)
    coverage = last_end / source_duration if source_duration else 0.0
    texts = [item["text"] for item in segments]
    durations = [max(0.0, item["end"] - item["start"]) for item in segments]
    duplicates = sum(1 for left, right in zip(texts, texts[1:]) if left == right)
    short_text_count = sum(1 for text in texts if len(text) <= 2)
    short_duration_count = sum(1 for duration in durations if duration < 1.2)
    average_duration = sum(durations) / len(durations) if durations else 0.0
    segments_per_minute = len(segments) * 60 / source_duration if source_duration else 0.0
    joined = " ".join(texts).lower()
    matched_terms = [term for term in terms if term.lower() in joined]
    fragmentation_ratio = short_duration_count / len(segments) if segments else 0.0
    semantic_risk = (
        len(segments) >= 20
        and fragmentation_ratio >= 0.4
        and average_duration < 1.6
        and segments_per_minute > 35
    )
    warnings = []
    if coverage < 0.98:
        warnings.append("转录覆盖不足 98%，不能视为完整转录")
    if duplicates:
        warnings.append(f"发现 {duplicates} 组相邻重复分段")
    if segments and short_text_count / len(segments) > 0.35:
        warnings.append("短文本分段比例偏高，建议抽查音频与断句质量")
    if segments and short_duration_count / len(segments) > 0.35:
        warnings.append("短时长分段比例偏高，文本可能过度碎片化")
    if len(segments) >= 12 and average_duration < 2.0 and segments_per_minute > 30:
        warnings.append("平均分段时长过短且分段密度偏高，建议人工抽查语义可信度")
    if semantic_risk:
        warnings.append("分段高度碎片化，自动转录文本可能存在语义失真；需回听抽查或改用更高精度的本地模型")
    if (
        len(segments) >= 20
        and fragmentation_ratio >= 0.3
        and average_duration < 1.6
        and segments_per_minute > 40
    ):
        warnings.append("分段密度极高且平均时长过短，结构指标已不足以证明文本可信度")
    unmatched = [term for term in terms if term not in matched_terms]
    if unmatched:
        warnings.append("未识别到部分指定术语：" + "、".join(unmatched))
    if coverage < 0.98 or semantic_risk:
        quality_status = "poor"
    elif warnings:
        quality_status = "review_required"
    else:
        quality_status = "good"
    return {
        "status": quality_status,
        "last_segment_end": last_end,
        "coverage_ratio": coverage,
        "tail_gap_seconds": max(0.0, source_duration - last_end),
        "duplicate_adjacent_segments": duplicates,
        "short_text_segment_count": short_text_count,
        "short_duration_segment_count": short_duration_count,
        "short_duration_segment_ratio": round(fragmentation_ratio, 3),
        "average_segment_duration_seconds": round(average_duration, 3),
        "segments_per_minute": round(segments_per_minute, 3),
        "term_matches": matched_terms,
        "summary_requires_audio_review": quality_status == "review_required",
        "summary_allowed_without_audio_review": quality_status == "good",
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-json", required=True, type=Path)
    model_env = os.environ.get("CLAUDE_TRANSCRIBE_MODEL")
    parser.add_argument(
        "--model",
        type=Path,
        default=Path(model_env) if model_env else None,
        help="本地 MLX 模型目录；也可用 CLAUDE_TRANSCRIBE_MODEL 指定",
    )
    parser.add_argument("--python-info-only", action="store_true", help="仅验证环境，不执行转录")
    parser.add_argument("--language", default="zh")
    parser.add_argument("--terms", default="", help="逗号分隔的业务术语提示")
    parser.add_argument("--initial-prompt", default="")
    parser.add_argument("--ffmpeg", default=os.environ.get("CLAUDE_TRANSCRIBE_FFMPEG"), help="默认从 PATH 查找")
    parser.add_argument("--ffprobe", default=os.environ.get("CLAUDE_TRANSCRIBE_FFPROBE"), help="默认从 PATH 查找")
    parser.add_argument("--keep-audio", type=Path)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    started = time.monotonic()

    if not args.source.is_file() or not args.source.stat().st_size:
        raise RuntimeError(f"媒体文件不存在、为空或不可读：{args.source}")
    if not args.model:
        raise RuntimeError("缺少 --model 或 CLAUDE_TRANSCRIBE_MODEL（本地 MLX 模型目录）")
    if not (args.model / "config.json").is_file() or not (args.model / "weights.npz").is_file():
        raise RuntimeError(f"本地 MLX 模型不完整：{args.model}")

    ffmpeg = find_tool("ffmpeg", args.ffmpeg)
    ffprobe = find_tool("ffprobe", args.ffprobe)
    source_duration = probe_duration(ffprobe, args.source)

    import mlx.core as mx
    import mlx_whisper
    if not mx.metal.is_available():
        raise RuntimeError("MLX Metal 不可用")
    if args.python_info_only:
        print(json.dumps({"status": "ready", "model": str(args.model)}, ensure_ascii=False))
        return 0

    extraction_started = time.monotonic()
    temp_dir = tempfile.TemporaryDirectory(prefix="video-transcribe-")
    audio = Path(temp_dir.name) / "audio.wav"
    try:
        subprocess.run([
            ffmpeg, "-y", "-i", str(args.source), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(audio),
        ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        audio_duration = probe_duration(ffprobe, audio)
        if abs(audio_duration - source_duration) > 2:
            raise RuntimeError("提取音频时长与源媒体差异超过 2 秒")
        extraction_seconds = time.monotonic() - extraction_started

        terms = [item.strip() for item in args.terms.split(",") if item.strip()]
        prompt = args.initial_prompt or ("、".join(terms) if terms else None)
        transcribe_started = time.monotonic()
        with contextlib.redirect_stderr(sys.stderr if args.verbose else io.StringIO()):
            result = mlx_whisper.transcribe(
                str(audio), path_or_hf_repo=str(args.model.resolve()), language=args.language,
                initial_prompt=prompt, verbose=args.verbose,
            )
        transcribe_seconds = time.monotonic() - transcribe_started
        segments = [
            {"start": float(item["start"]), "end": float(item["end"]), "text": item["text"].strip()}
            for item in result.get("segments", []) if item.get("text", "").strip()
        ]
        if not segments:
            raise RuntimeError("转录未产生有效分段")
        if args.keep_audio:
            args.keep_audio.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(audio, args.keep_audio)

        report = {
            "source": str(args.source.resolve()), "engine": "mlx-whisper", "model": str(args.model.resolve()),
            "language": args.language, "source_duration": source_duration, "audio_duration": audio_duration,
            "segments": segments, "quality": quality_check(segments, source_duration, terms),
            "timing_seconds": {
                "audio_extraction": round(extraction_seconds, 3),
                "transcription": round(transcribe_seconds, 3),
                "total": round(time.monotonic() - started, 3),
            },
        }
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "complete", "output": str(args.output_json), "timing_seconds": report["timing_seconds"]}, ensure_ascii=False))
    finally:
        temp_dir.cleanup()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, subprocess.CalledProcessError) as error:
        print(f"错误：{error}", file=sys.stderr)
        raise SystemExit(1)
