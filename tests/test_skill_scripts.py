#!/usr/bin/env python3
"""Pure-function and CLI-help tests for the bundled scripts."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


TRANSCRIBE = load("transcribe_local")
RENDER = load("render_transcript")
CLIPS = load("extract_review_clips")


class QualityTests(unittest.TestCase):
    def test_good_transcript(self):
        segments = [
            {"start": index * 2.5, "end": (index + 1) * 2.5, "text": f"第 {index} 段内容"}
            for index in range(10)
        ]
        report = TRANSCRIBE.quality_check(segments, 25, [])
        self.assertEqual(report["status"], "good")
        self.assertEqual(report["coverage_ratio"], 1.0)

    def test_poor_coverage_is_not_complete(self):
        segments = [{"start": 0, "end": 50, "text": "只有一半"}]
        report = TRANSCRIBE.quality_check(segments, 100, [])
        self.assertEqual(report["status"], "poor")
        self.assertIn("覆盖不足", " ".join(report["warnings"]))

    def test_duplicate_segments_need_review(self):
        segments = [
            {"start": index * 10, "end": (index + 1) * 10, "text": f"第 {index} 段内容"}
            for index in range(9)
        ]
        segments.append({"start": 90, "end": 100, "text": segments[-1]["text"]})
        report = TRANSCRIBE.quality_check(segments, 100, [])
        self.assertEqual(report["status"], "review_required")
        self.assertIn("相邻重复", " ".join(report["warnings"]))

    def test_unmatched_terms_need_review(self):
        segments = [
            {"start": index * 5, "end": (index + 1) * 5, "text": f"第 {index} 段内容"}
            for index in range(20)
        ]
        report = TRANSCRIBE.quality_check(segments, 100, ["不存在的术语"])
        self.assertEqual(report["status"], "review_required")


class RenderTests(unittest.TestCase):
    def test_timestamp(self):
        self.assertEqual(RENDER.timestamp(0), "00:00:00")
        self.assertEqual(RENDER.timestamp(3661), "01:01:01")
        self.assertEqual(RENDER.timestamp(1.2, round_up=True), "00:00:02")

    def test_render_good_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "clip.mp4"
            source.write_bytes(b"")
            data = {
                "source": str(source),
                "source_duration": 10,
                "quality": {"status": "good"},
                "segments": [{"start": 0, "end": 5, "text": "开头内容"}],
            }
            input_json = tmp_path / "segments.json"
            input_json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            output = tmp_path / "transcript.md"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "render_transcript.py"),
                 str(input_json), str(output)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
            self.assertIn("完整转录", text)
            self.assertIn("00:00:00", text)


class ClipsTests(unittest.TestCase):
    def test_parse_range(self):
        self.assertEqual(CLIPS.parse_range("0-20"), (0.0, 20.0))

    def test_parse_range_rejects_invalid(self):
        with self.assertRaises(Exception):
            CLIPS.parse_range("20-0")


class HelpTests(unittest.TestCase):
    def test_all_scripts_have_help_without_mlx(self):
        for script in ("transcribe_local.py", "render_transcript.py", "extract_review_clips.py"):
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / script), "--help"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, f"{script}: {result.stderr}")
            self.assertIn("usage:", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
