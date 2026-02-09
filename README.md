# FFmpeg Montage Maker

A Claude Code skill that concatenates video clips from one or more directories into a single sequential montage using ffmpeg.

## Features

- **Three transition modes**: hard cut, crossfade, fade-to-black
- **Smart concat**: stream-copy (no re-encode) when all clips share codec and resolution
- **Resolution normalization**: auto-detects most common resolution, scales and letterboxes mismatched clips
- **Audio handling**: generates silent audio for clips missing it, skips audio chain when none have it
- **Multiple sort orders**: alphabetical, modification time, random
- **Dry-run mode**: preview the ffmpeg command without executing
- **JSON output**: structured output for pipeline integration
- **Cross-platform**: Windows, macOS, Linux (Windows-optimized with `CREATE_NO_WINDOW`)

## Prerequisites

- **Python** 3.10+
- **ffmpeg** and **ffprobe** in PATH

```bash
# Windows
winget install Gyan.FFmpeg

# macOS
brew install ffmpeg

# Linux
sudo apt install ffmpeg
```

## Installation

Copy the skill into your Claude Code skills directory:

```bash
# Unix/macOS
mkdir -p ~/.claude/skills/ffmpeg-montage-maker/scripts
cp SKILL.md ~/.claude/skills/ffmpeg-montage-maker/
cp scripts/montage_maker.py ~/.claude/skills/ffmpeg-montage-maker/scripts/

# Windows (PowerShell)
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.claude\skills\ffmpeg-montage-maker\scripts"
Copy-Item SKILL.md "$env:USERPROFILE\.claude\skills\ffmpeg-montage-maker\"
Copy-Item scripts\montage_maker.py "$env:USERPROFILE\.claude\skills\ffmpeg-montage-maker\scripts\"
```

## Quick Start

```bash
# Hard cut montage (default)
python scripts/montage_maker.py ./clips

# Crossfade between clips
python scripts/montage_maker.py ./clips -t crossfade -d 1.0 -o montage.mp4

# Fade-to-black transitions
python scripts/montage_maker.py ./clips -t fade-to-black -d 0.5

# Multiple source directories
python scripts/montage_maker.py ./intro ./main ./outro -t crossfade -d 1.0

# Preview command without running
python scripts/montage_maker.py ./clips -t crossfade --dry-run

# JSON output
python scripts/montage_maker.py ./clips -j
```

## CLI Reference

```
python scripts/montage_maker.py DIRECTORIES... [OPTIONS]

Positional:
  directories              One or more directories containing video files

Options:
  -o, --output FILE        Output file path (default: ./montage.mp4)
  -t, --transition TYPE    none|crossfade|fade-to-black (default: none)
  -d, --duration SECS      Transition duration in seconds (default: 1.0)
  -r, --resolution WxH     Force output resolution (default: auto-detect)
  --sort ORDER             alphabetical|modified|random (default: alphabetical)
  -j, --json               Output result as JSON
  -q, --quiet              Suppress progress output
  --dry-run                Show ffmpeg command without executing
```

## Supported Video Formats

`.mp4` `.mkv` `.avi` `.mov` `.webm` `.flv` `.wmv` `.m4v`

## How It Works

1. **Discover** - Scans directories for video files, sorts by chosen order
2. **Probe** - Runs `ffprobe` on each clip to get duration, resolution, codec, audio presence
3. **Resolve** - Determines target resolution (most common, or user-specified)
4. **Build** - Constructs the ffmpeg command based on transition type:
   - `none` + homogeneous clips = concat demuxer with `-c copy` (fast, no re-encode)
   - `none` + mixed clips = `filter_complex` with scale/pad + concat filter
   - `crossfade` = chained `xfade` + `acrossfade` filters
   - `fade-to-black` = per-clip `fade` filters + standard concat
5. **Execute** - Runs ffmpeg, captures output, reports result

## License

MIT
