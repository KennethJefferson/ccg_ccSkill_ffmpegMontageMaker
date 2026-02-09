# Usage Guide

## Basic Usage

### Hard Cut (Default)

The simplest mode - clips are joined end-to-end with no transition effect.

```bash
python scripts/montage_maker.py ./my_clips
```

When all clips share the same codec and resolution, this uses ffmpeg's concat demuxer with stream copy (no re-encoding), which is near-instant.

When clips differ, it re-encodes with resolution normalization.

### Crossfade

Clips overlap by the transition duration, blending smoothly from one to the next.

```bash
python scripts/montage_maker.py ./clips -t crossfade -d 1.0
```

The output duration is shorter than the sum of clip durations:
`total = sum(durations) - (transition_duration * (clip_count - 1))`

Audio is crossfaded using triangular curves for smooth blending.

### Fade-to-Black

Each clip fades out to black, then the next clip fades in from black. Clips do not overlap.

```bash
python scripts/montage_maker.py ./clips -t fade-to-black -d 1.0
```

The transition duration is split in half: the first half is the fade-out, the second half is the fade-in. The first clip skips fade-in, the last clip skips fade-out.

## Multiple Source Directories

Combine clips from separate directories. Files are discovered from each directory and then sorted together.

```bash
python scripts/montage_maker.py ./intro ./main_content ./outro -t crossfade -d 0.5
```

## Sort Orders

### Alphabetical (default)

```bash
python scripts/montage_maker.py ./clips --sort alphabetical
```

Sorts by filename, case-insensitive.

### Modification Time

```bash
python scripts/montage_maker.py ./clips --sort modified
```

Sorts by file modification timestamp, oldest first.

### Random

```bash
python scripts/montage_maker.py ./clips --sort random
```

Shuffles clips randomly each run.

## Resolution Control

### Auto-Detection

By default, the most common resolution among input clips is used as the target. Clips with different resolutions are scaled with aspect ratio preservation and letterboxed/pillarboxed.

### Manual Override

```bash
python scripts/montage_maker.py ./clips -r 1920x1080
```

Forces all clips to be scaled to the specified resolution.

## Output Formats

### Human-Readable (default)

```
Montage Maker
=============
Clips: 4
  1. intro.mp4 (5.2s, 1920x1080)
  2. scene1.mp4 (12.4s, 1920x1080)
  3. scene2.mp4 (8.7s, 1920x1080)
  4. outro.mp4 (3.1s, 1920x1080)

Transition: crossfade (1.0s)
Resolution: 1920x1080
Output: ./montage.mp4 (~26.4s, 15.2 MB)
Completed in 14.3s
```

### JSON

```bash
python scripts/montage_maker.py ./clips -j
```

```json
{
  "status": "success",
  "output": "montage.mp4",
  "clip_count": 4,
  "duration": 26.4,
  "file_size": 15938470,
  "transition": "none",
  "transition_duration": 1.0,
  "resolution": "1920x1080",
  "clips": [
    {"path": "clips/intro.mp4", "duration": 5.2},
    {"path": "clips/scene1.mp4", "duration": 12.4}
  ]
}
```

### Dry Run

Preview the exact ffmpeg command that would be executed:

```bash
python scripts/montage_maker.py ./clips -t crossfade -d 1 --dry-run
```

Combine with `--json` for structured dry-run output:

```bash
python scripts/montage_maker.py ./clips -t crossfade --dry-run -j
```

## Error Handling

### ffmpeg Not Found

```
Error: ffmpeg not found. Install ffmpeg and ensure it's in PATH.
  Windows: winget install Gyan.FFmpeg
  macOS:   brew install ffmpeg
  Linux:   sudo apt install ffmpeg
```

### No Videos Found

```json
{
  "error": "No video files found",
  "searched": ["./empty_dir"],
  "supported_extensions": [".avi", ".flv", ".m4v", ".mkv", ".mov", ".mp4", ".webm", ".wmv"]
}
```

### Transition Too Long

If the transition duration is longer than or equal to the shortest clip, the tool exits with an error before running ffmpeg.

### Probe Failures

If ffprobe fails on a specific clip (corrupted file, unsupported codec), that clip is skipped with a warning. Remaining clips are still processed.

## Edge Cases

| Scenario | Behavior |
|----------|----------|
| Single video | Copied directly (or re-encoded if resolution override specified) |
| Empty directory | Error with list of supported extensions |
| Mixed resolutions | Most common resolution used, others scaled + letterboxed |
| Clips without audio | Silent audio generated via `anullsrc` |
| No audio in any clip | Video-only output (`concat=n=N:v=1:a=0`) |
| Non-directory argument | Warning printed, argument skipped |

## Encoding Defaults

| Parameter | Value |
|-----------|-------|
| Video codec | libx264 |
| Preset | medium |
| CRF | 23 |
| Frame rate | 30 fps |
| Audio codec | AAC |
| Audio bitrate | 192 kbps |
| Audio sample rate | 44100 Hz |
| Audio channels | Stereo |
