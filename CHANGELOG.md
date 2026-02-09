# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-02-09

### Added

- Per-clip-pair transition control via `build_montage.py` - mix hard cuts with any xfade effect within a single montage
- Beat-synced morph montage builder (`build_montage3.py`) with audio onset detection
- Low-frequency energy-based beat detection (bandpass 40-200Hz, adaptive peak picking)
- BPM estimation via median beat interval analysis
- Beat grid snapping with phase alignment scoring
- Transition beat selection with configurable minimum clean playback constraint
- Variable per-clip trim durations derived from beat spacing
- Audio muxing into final montage output (`-shortest` for sync)
- Crop-to-fill vertical video processing (1080x1920, no black bars)
- Clip exclusion lists to prevent reuse across multiple montages
- Dissolve morph xfade chain builder with beat-timed offsets

## [1.0.0] - 2026-02-08

### Added

- Initial release of FFmpeg Montage Maker Claude Code skill
- Python CLI tool (`scripts/montage_maker.py`) using argparse + subprocess
- Three transition modes: hard cut (`none`), `crossfade`, `fade-to-black`
- Fast concat path using concat demuxer with stream copy for homogeneous clips
- Filter-based concat with resolution normalization for mixed-format clips
- Crossfade via chained `xfade` + `acrossfade` ffmpeg filters
- Fade-to-black via per-clip `fade`/`afade` filters with standard concat
- Auto-detection of target resolution (most common among input clips)
- Manual resolution override via `-r WxH`
- Three sort orders: alphabetical, modification time, random
- Silent audio generation (`anullsrc`) for clips missing audio tracks
- Video-only output when no clips have audio
- Dry-run mode (`--dry-run`) to preview ffmpeg commands
- JSON output mode (`-j`) for pipeline integration
- Human-readable output with clip listing, timing, and file size
- Transition duration validation (must be shorter than shortest clip)
- ffmpeg/ffprobe auto-discovery with common Windows install locations
- Windows compatibility: `CREATE_NO_WINDOW`, `Path.as_posix()` for ffmpeg
- SKILL.md with YAML frontmatter for Claude Code skill registration
- Single-video edge case handling (direct copy, no concat logic)
- Graceful handling of probe failures (skip with warning, continue)
