# Video Transcribe Summarize

[![tests](https://github.com/piaomiaoguying/video-transcribe-summarize/actions/workflows/test.yml/badge.svg)](https://github.com/piaomiaoguying/video-transcribe-summarize/actions/workflows/test.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

一个 Claude Code skill：把**本地视频或音频**转成带时间戳的文字稿，再由当前 Agent 生成中文 Markdown 总结（含 Mermaid 图）。

它不负责下载视频网站的视频、不提取网站字幕，也不绑定任何视频网站。先把有权处理的媒体文件放到本地，再让 Agent 按这个流程处理。

## 工作方式

```text
本地视频/音频
   │
   ├─ ffprobe 预检（流、时长、磁盘空间）
   ├─ ffmpeg 提取 16 kHz 单声道 WAV
   ├─ mlx-whisper 本地转录（带时间戳）
   ├─ 完整性 / 碎片化 / 术语命中质量检查
   ├─ 低质量时抽取头、中、尾片段回听 + 上下文校订
   ├─ render_transcript.py → transcript.md
   └─ 当前 Agent 阅读校订稿 → summary.md（含 Mermaid）
                              └─ mermaid-check-fix 校验图表
```

**转录**在本地完成；**总结**由当前运行 skill 的 Agent 直接生成，不调用额外的 OpenAI/DeepSeek 总结 API，也不需要配置额外 API key。严格说，Agent 本身仍运行在 Claude Code 的模型会话中；本 skill 不会额外把转录稿提交给另一个总结接口。

## 依赖

- Python 3.10+
- `ffmpeg` / `ffprobe`
- Apple Silicon Mac + [`mlx-whisper`](https://github.com/ml-explore/mlx-examples)（当前固化的转录脚本使用 MLX）
- 一个本地 MLX Whisper 模型目录（包含 `config.json` 和 `weights.npz`）
- 可选：`mermaid-check-fix` skill，用于校验总结里的 Mermaid 图

### 1. 安装 FFmpeg

macOS（Homebrew）：

```bash
brew install ffmpeg
ffmpeg -version
ffprobe -version
```

Debian / Ubuntu：

```bash
sudo apt-get update
sudo apt-get install -y ffmpeg
```

`transcribe_local.py` 需要的是同时带 `ffmpeg` 和 `ffprobe` 的完整版本；只装了裁剪版可能无法解码某些容器或音频。

### 2. 安装 Python 和 MLX Whisper

当前固化的转录脚本依赖 Apple Silicon 的 MLX，不能只在 Intel Mac 或 Linux 上直接运行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install mlx-whisper huggingface_hub
python -c "import mlx.core as mx; assert mx.metal.is_available(); print('MLX ready')"
```

把 `.venv/bin/python` 作为 `CLAUDE_TRANSCRIBE_PYTHON`。

### 3. 下载本地模型

模型不会自动下载，需要你明确选择并占用本地磁盘：

```bash
source .venv/bin/activate
python - <<'PY'
import os
from huggingface_hub import snapshot_download

snapshot_download(
    repo_id="mlx-community/whisper-base-mlx",
    local_dir=os.path.expanduser("~/models/whisper-base-mlx"),
)
PY
```

模型目录必须包含 `config.json` 和 `weights.npz`。`base` 速度快、精度有限；可以按同样方式换成 `small`、`medium` 或 `large-v3` 的 `mlx-community` 模型，模型越大通常越准但越慢、越占磁盘。模型卡和许可证以 Hugging Face 页面为准。

### 4. 可选：安装 mermaid-check-fix

总结里需要 Mermaid 图表时：

```bash
git clone https://github.com/piaomiaoguying/mermaid-check-fix.git ~/.claude/skills/mermaid-check-fix
npm install -g mermaid-validate
```

它负责校验图表，不参与视频转录。

### 5. 验证依赖

```bash
"$CLAUDE_TRANSCRIBE_PYTHON" -c 'import mlx.core as mx, mlx_whisper; assert mx.metal.is_available()'
test -f "$CLAUDE_TRANSCRIBE_MODEL/config.json" && test -f "$CLAUDE_TRANSCRIBE_MODEL/weights.npz"
"$CLAUDE_TRANSCRIBE_FFMPEG" -version >/dev/null
"$CLAUDE_TRANSCRIBE_FFPROBE" -version >/dev/null
```

本仓库不自带模型，也不会在模型缺失时静默联网下载。模型下载、安装依赖和选择其他转录后端，都需要用户明确同意。

## 环境变量

```bash
export CLAUDE_TRANSCRIBE_PYTHON=/path/to/venv/bin/python
export CLAUDE_TRANSCRIBE_MODEL=/path/to/mlx-community/whisper-base-mlx
export CLAUDE_TRANSCRIBE_FFMPEG=/path/to/ffmpeg
export CLAUDE_TRANSCRIBE_FFPROBE=/path/to/ffprobe
```

未设置 `CLAUDE_TRANSCRIBE_FFMPEG` / `CLAUDE_TRANSCRIBE_FFPROBE` 时，脚本会从 `PATH` 查找；`--model` 可以覆盖 `CLAUDE_TRANSCRIBE_MODEL`。

## 安装为 Claude Code skill

```bash
git clone https://github.com/piaomiaoguying/video-transcribe-summarize.git
mkdir -p ~/.claude/skills
ln -s "$PWD/video-transcribe-summarize" ~/.claude/skills/video-transcribe-summarize
```

`<SKILLS_DIR>` 指你的 skill 安装目录；Claude Code 默认是 `~/.claude/skills`，使用 cc-switch 时可能是 `~/.cc-switch/skills`。

## 常用命令

```bash
# 1. 预检
"${CLAUDE_TRANSCRIBE_FFPROBE:-ffprobe}" -v error \
  -show_entries format=format_name,duration,size \
  -show_entries stream=codec_type,codec_name,sample_rate,channels \
  -of json "<源媒体>"

# 2. 提取音频
"${CLAUDE_TRANSCRIBE_FFMPEG:-ffmpeg}" -y -i "<源媒体>" \
  -vn -ac 1 -ar 16000 -c:a pcm_s16le "<前缀>_audio.wav"

# 3. 本地转录
work_dir="${CLAUDE_JOB_DIR:-/private/tmp}/video-transcribe"
mkdir -p "$work_dir"
PATH="$(dirname "$CLAUDE_TRANSCRIBE_FFMPEG"):$PATH" \
"$CLAUDE_TRANSCRIBE_PYTHON" \
"<SKILLS_DIR>/video-transcribe-summarize/scripts/transcribe_local.py" \
"<源媒体>" --output-json "$work_dir/segments.json" \
--model "$CLAUDE_TRANSCRIBE_MODEL" \
--ffmpeg "$CLAUDE_TRANSCRIBE_FFMPEG" \
--ffprobe "$CLAUDE_TRANSCRIBE_FFPROBE" \
--language zh --terms "<术语1>,<术语2>"

# 4. 渲染文字稿
"$CLAUDE_TRANSCRIBE_PYTHON" \
"<SKILLS_DIR>/video-transcribe-summarize/scripts/render_transcript.py" \
"$work_dir/segments.json" "<前缀>_transcript.md"

# 5. 质量不足时抽取回听片段
python3 "<SKILLS_DIR>/video-transcribe-summarize/scripts/extract_review_clips.py" \
  "<源媒体>" --output-dir "$work_dir/review-clips" \
  --range "0-20" --range "<中段开始>-<中段结束>" --range "<尾段开始>-<媒体结束>"
```

详细的质量门槛、低置信总结规则、会议/课程/访谈模板和 Mermaid 校验流程见 [SKILL.md](SKILL.md)。

## 输出

默认：

- `<前缀>_transcript.md`：带时间戳的文字稿。
- `<前缀>_summary.md`：Agent 生成的结构化总结，至少包含一个 Mermaid 图。

按需保留：

- `<前缀>_audio.wav`
- `<前缀>_transcript.json`
- `<前缀>_summary_check.json`

质量状态为 `review_required` 或 `poor` 时，文字稿会标为“自动转录初稿”，总结会标为“低置信主题总结”；不会把不可靠文本包装成完整转录或事实确认。

## 限制

- 固化的 `transcribe_local.py` 走 MLX/Apple Silicon；whisper.cpp 和其他后端需要自行适配，脚本不会自动安装或下载。
- 需要本地模型；没有模型时不能转录。
- 不下载视频、不处理 DRM/登录/付费墙；只处理用户有权使用的本地媒体。
- 自动测试覆盖纯函数和 `--help` 行为，不运行真实音频/MLX/网络；完整转录需要在本机配置好模型后人工验收。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT，见 [LICENSE](LICENSE)。`mlx-whisper`、`ffmpeg` 和其他依赖分别遵循其自身许可证。
