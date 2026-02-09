# FFmpeg Montage Maker - Claude Code Skill

## Project Overview

Python CLI tool packaged as a Claude Code skill. Concatenates video clips from directories into a single montage using ffmpeg. Supports hard cut, crossfade, and fade-to-black transitions.

## Structure

```
SKILL.md                    # Skill definition (YAML frontmatter + docs)
scripts/montage_maker.py    # Python CLI (argparse + subprocess, no deps)
```

## Key Architecture Decisions

- **No external Python dependencies** - uses only stdlib (subprocess, argparse, json, dataclasses, pathlib, tempfile)
- **Two concat paths**: fast (stream copy via concat demuxer) when clips are homogeneous, slow (filter_complex re-encode) when mixed
- **Windows-first**: `CREATE_NO_WINDOW` flag, `Path.as_posix()` for ffmpeg paths
- **Error dicts**: all errors returned as `{"error": "..."}` dicts, consistent with other skills in the ecosystem

## Development

- Python 3.10+ (dataclass, `list[str]` generics)
- ffmpeg + ffprobe must be in PATH
- Test with synthetic clips: `ffmpeg -f lavfi -i "color=c=red:s=640x360:d=3" -f lavfi -i "sine=frequency=440:duration=3" -c:v libx264 -c:a aac clip.mp4`

## Installation

Copy `SKILL.md` and `scripts/` to `~/.claude/skills/ffmpeg-montage-maker/`.
