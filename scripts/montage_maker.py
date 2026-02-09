#!/usr/bin/env python3
"""
FFmpeg Montage Maker - Concatenate video clips into a sequential montage.

Usage:
    python montage_maker.py DIRECTORIES... [OPTIONS]
"""

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".m4v"}

CREATION_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass
class VideoInfo:
    path: Path
    duration: float
    width: int
    height: int
    codec: str
    has_audio: bool


def find_executable(name: str) -> str:
    """Find ffmpeg or ffprobe executable."""
    candidates = [name]
    if sys.platform == "win32":
        candidates.extend([
            rf"C:\Program Files\ffmpeg\bin\{name}.exe",
            rf"C:\ffmpeg\bin\{name}.exe",
            rf"C:\ProgramData\chocolatey\bin\{name}.exe",
        ])

    for path in candidates:
        try:
            result = subprocess.run(
                [path, "-version"],
                capture_output=True,
                creationflags=CREATION_FLAGS,
            )
            if result.returncode == 0:
                return path
        except FileNotFoundError:
            continue

    return ""


def find_ffmpeg() -> str:
    path = find_executable("ffmpeg")
    if not path:
        raise FileNotFoundError(
            "ffmpeg not found. Install ffmpeg and ensure it's in PATH.\n"
            "  Windows: winget install Gyan.FFmpeg\n"
            "  macOS:   brew install ffmpeg\n"
            "  Linux:   sudo apt install ffmpeg"
        )
    return path


def find_ffprobe() -> str:
    path = find_executable("ffprobe")
    if not path:
        raise FileNotFoundError(
            "ffprobe not found. Install ffmpeg (includes ffprobe) and ensure it's in PATH."
        )
    return path


def discover_videos(directories: list[str], sort: str, quiet: bool) -> list[Path]:
    """Scan directories for video files and sort them."""
    videos: list[Path] = []
    for dir_path in directories:
        d = Path(dir_path)
        if not d.is_dir():
            if not quiet:
                print(f"Warning: {dir_path} is not a directory, skipping", file=sys.stderr)
            continue
        for f in d.iterdir():
            if f.is_file() and f.suffix.lower() in VIDEO_EXTENSIONS:
                videos.append(f)

    if sort == "alphabetical":
        videos.sort(key=lambda p: p.name.lower())
    elif sort == "modified":
        videos.sort(key=lambda p: p.stat().st_mtime)
    elif sort == "random":
        random.shuffle(videos)

    return videos


def probe_video(path: Path, ffprobe: str) -> Optional[VideoInfo]:
    """Run ffprobe to get video metadata."""
    cmd = [
        ffprobe, "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        path.as_posix() if sys.platform == "win32" else str(path),
    ]

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, creationflags=CREATION_FLAGS,
        )
        if result.returncode != 0:
            return None

        data = json.loads(result.stdout)
    except (json.JSONDecodeError, Exception):
        return None

    video_stream = None
    has_audio = False
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "video" and video_stream is None:
            video_stream = stream
        if stream.get("codec_type") == "audio":
            has_audio = True

    if not video_stream:
        return None

    duration = float(data.get("format", {}).get("duration", 0))
    if duration == 0:
        duration = float(video_stream.get("duration", 0))

    return VideoInfo(
        path=path,
        duration=duration,
        width=int(video_stream.get("width", 0)),
        height=int(video_stream.get("height", 0)),
        codec=video_stream.get("codec_name", "unknown"),
        has_audio=has_audio,
    )


def probe_videos(video_paths: list[Path], ffprobe: str, quiet: bool) -> list[VideoInfo]:
    """Probe all videos, skipping failures."""
    videos: list[VideoInfo] = []
    for p in video_paths:
        info = probe_video(p, ffprobe)
        if info is None:
            if not quiet:
                print(f"Warning: Could not probe {p.name}, skipping", file=sys.stderr)
            continue
        if info.duration <= 0:
            if not quiet:
                print(f"Warning: {p.name} has zero duration, skipping", file=sys.stderr)
            continue
        videos.append(info)
    return videos


def resolve_target_resolution(
    videos: list[VideoInfo], override: Optional[str]
) -> tuple[int, int]:
    """Determine target resolution."""
    if override:
        parts = override.lower().split("x")
        return int(parts[0]), int(parts[1])

    # Find most common resolution
    res_counts: dict[tuple[int, int], int] = {}
    for v in videos:
        key = (v.width, v.height)
        res_counts[key] = res_counts.get(key, 0) + 1

    if not res_counts:
        return 1920, 1080

    return max(res_counts, key=lambda k: res_counts[k])


def can_use_fast_concat(videos: list[VideoInfo]) -> bool:
    """Check if all clips share codec and resolution for stream-copy concat."""
    if len(videos) <= 1:
        return True

    first = videos[0]
    return all(
        v.codec == first.codec
        and v.width == first.width
        and v.height == first.height
        for v in videos[1:]
    )


def build_scale_filter(label: str, w: int, h: int) -> str:
    """Build a reusable scale+pad+fps filter chain for a labeled stream."""
    return (
        f"[{label}]scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,"
        f"setsar=1,fps=30"
    )


def video_path_for_ffmpeg(path: Path) -> str:
    """Return path string suitable for ffmpeg input."""
    if sys.platform == "win32":
        return path.as_posix()
    return str(path)


def build_concat_hard_cut(
    videos: list[VideoInfo],
    output: str,
    target_w: int,
    target_h: int,
    ffmpeg: str,
) -> list[str]:
    """Build ffmpeg command for hard-cut concatenation."""
    if can_use_fast_concat(videos):
        # Fast path: concat demuxer with stream copy
        # We'll write the concat file at execution time
        return _build_fast_concat_cmd(videos, output, ffmpeg)

    # Slow path: filter_complex with scaling
    return _build_filter_concat_cmd(videos, output, target_w, target_h, ffmpeg, "none")


def _build_fast_concat_cmd(
    videos: list[VideoInfo], output: str, ffmpeg: str
) -> list[str]:
    """Build fast concat demuxer command (no re-encode)."""
    # Create concat list content - will be written to temp file at execution
    lines = ["ffconcat version 1.0"]
    for v in videos:
        safe_path = video_path_for_ffmpeg(v.path.resolve())
        lines.append(f"file '{safe_path}'")

    # Store concat list content for later use
    _build_fast_concat_cmd.concat_content = "\n".join(lines)

    # Placeholder - actual command built in run_ffmpeg
    return ["__FAST_CONCAT__", ffmpeg, output]


def _build_filter_concat_cmd(
    videos: list[VideoInfo],
    output: str,
    target_w: int,
    target_h: int,
    ffmpeg: str,
    transition_type: str,
) -> list[str]:
    """Build filter_complex concat command with scaling."""
    cmd = [ffmpeg, "-y"]

    for v in videos:
        cmd.extend(["-i", video_path_for_ffmpeg(v.path.resolve())])

    any_audio = any(v.has_audio for v in videos)
    n = len(videos)

    filter_parts: list[str] = []
    video_labels: list[str] = []
    audio_labels: list[str] = []

    for i, v in enumerate(videos):
        vlabel = f"v{i}"
        filter_parts.append(f"{build_scale_filter(str(i) + ':v', target_w, target_h)}[{vlabel}]")
        video_labels.append(f"[{vlabel}]")

        if any_audio:
            alabel = f"a{i}"
            if v.has_audio:
                filter_parts.append(f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo[{alabel}]")
            else:
                filter_parts.append(
                    f"anullsrc=r=44100:cl=stereo:d={v.duration}[{alabel}]"
                )
            audio_labels.append(f"[{alabel}]")

    # Interleave video/audio labels for concat filter: [v0][a0][v1][a1]...
    a_flag = 1 if any_audio else 0
    if any_audio:
        concat_inputs = "".join(video_labels[i] + audio_labels[i] for i in range(n))
    else:
        concat_inputs = "".join(video_labels)

    filter_parts.append(
        f"{concat_inputs}concat=n={n}:v=1:a={a_flag}[outv]" +
        ("[outa]" if any_audio else "")
    )

    filter_str = ";\n".join(filter_parts)
    cmd.extend(["-filter_complex", filter_str])
    cmd.extend(["-map", "[outv]"])
    if any_audio:
        cmd.extend(["-map", "[outa]"])
    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
    if any_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    cmd.append(output)

    return cmd


def build_crossfade(
    videos: list[VideoInfo],
    output: str,
    target_w: int,
    target_h: int,
    transition_dur: float,
    ffmpeg: str,
) -> list[str]:
    """Build ffmpeg command for crossfade transitions."""
    cmd = [ffmpeg, "-y"]

    for v in videos:
        cmd.extend(["-i", video_path_for_ffmpeg(v.path.resolve())])

    any_audio = any(v.has_audio for v in videos)
    n = len(videos)

    filter_parts: list[str] = []

    # Scale all inputs
    for i in range(n):
        filter_parts.append(
            f"{build_scale_filter(str(i) + ':v', target_w, target_h)}[v{i}]"
        )

    # Normalize audio
    if any_audio:
        for i, v in enumerate(videos):
            if v.has_audio:
                filter_parts.append(
                    f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo[a{i}]"
                )
            else:
                filter_parts.append(
                    f"anullsrc=r=44100:cl=stereo:d={v.duration}[a{i}]"
                )

    # Chain xfade filters
    if n == 1:
        filter_parts.append(f"[v0]null[outv]")
        if any_audio:
            filter_parts.append(f"[a0]anull[outa]")
    else:
        # Video crossfade chain
        prev_label = "v0"
        running_offset = videos[0].duration - transition_dur

        for i in range(1, n):
            out_label = "outv" if i == n - 1 else f"xf{i}"
            filter_parts.append(
                f"[{prev_label}][v{i}]xfade=transition=fade:duration={transition_dur}:offset={running_offset:.6f}[{out_label}]"
            )
            if i < n - 1:
                running_offset += videos[i].duration - transition_dur
            prev_label = out_label

        # Audio crossfade chain
        if any_audio:
            prev_alabel = "a0"
            a_running_offset = videos[0].duration - transition_dur

            for i in range(1, n):
                out_alabel = "outa" if i == n - 1 else f"xa{i}"
                filter_parts.append(
                    f"[{prev_alabel}][a{i}]acrossfade=d={transition_dur}:c1=tri:c2=tri[{out_alabel}]"
                )
                if i < n - 1:
                    a_running_offset += videos[i].duration - transition_dur
                prev_alabel = out_alabel

    filter_str = ";\n".join(filter_parts)
    cmd.extend(["-filter_complex", filter_str])
    cmd.extend(["-map", "[outv]"])
    if any_audio:
        cmd.extend(["-map", "[outa]"])
    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
    if any_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    cmd.append(output)

    return cmd


def build_fade_to_black(
    videos: list[VideoInfo],
    output: str,
    target_w: int,
    target_h: int,
    transition_dur: float,
    ffmpeg: str,
) -> list[str]:
    """Build ffmpeg command for fade-to-black transitions."""
    cmd = [ffmpeg, "-y"]

    for v in videos:
        cmd.extend(["-i", video_path_for_ffmpeg(v.path.resolve())])

    any_audio = any(v.has_audio for v in videos)
    n = len(videos)
    half_dur = transition_dur / 2.0

    filter_parts: list[str] = []
    video_labels: list[str] = []
    audio_labels: list[str] = []

    for i, v in enumerate(videos):
        # Scale
        filter_parts.append(
            f"{build_scale_filter(str(i) + ':v', target_w, target_h)}[sv{i}]"
        )

        # Apply fade-in at start (not first clip) and fade-out at end (not last clip)
        fade_out_start = max(0, v.duration - half_dur)
        fade_filters: list[str] = []
        if i > 0:
            fade_filters.append(f"fade=t=in:st=0:d={half_dur}")
        if i < n - 1:
            fade_filters.append(f"fade=t=out:st={fade_out_start:.6f}:d={half_dur}")
        if not fade_filters:
            fade_filters.append("null")

        vlabel = f"fv{i}"
        fade_chain = ",".join(fade_filters)
        filter_parts.append(f"[sv{i}]{fade_chain}[{vlabel}]")
        video_labels.append(f"[{vlabel}]")

        # Audio
        if any_audio:
            alabel = f"fa{i}"
            if v.has_audio:
                afade = f"[{i}:a]aformat=sample_rates=44100:channel_layouts=stereo"
                if i > 0:
                    afade += f",afade=t=in:st=0:d={half_dur}"
                if i < n - 1:
                    afade += f",afade=t=out:st={fade_out_start:.6f}:d={half_dur}"
                filter_parts.append(f"{afade}[{alabel}]")
            else:
                filter_parts.append(
                    f"anullsrc=r=44100:cl=stereo:d={v.duration}[{alabel}]"
                )
            audio_labels.append(f"[{alabel}]")

    # Concat
    a_flag = 1 if any_audio else 0
    concat_inputs = ""
    if any_audio:
        for i in range(n):
            concat_inputs += video_labels[i] + audio_labels[i]
    else:
        concat_inputs = "".join(video_labels)

    filter_parts.append(
        f"{concat_inputs}concat=n={n}:v=1:a={a_flag}[outv]" +
        ("[outa]" if any_audio else "")
    )

    filter_str = ";\n".join(filter_parts)
    cmd.extend(["-filter_complex", filter_str])
    cmd.extend(["-map", "[outv]"])
    if any_audio:
        cmd.extend(["-map", "[outa]"])
    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
    if any_audio:
        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    cmd.append(output)

    return cmd


def run_ffmpeg(cmd: list[str], quiet: bool) -> dict:
    """Execute ffmpeg command and return result."""
    start_time = time.time()

    # Handle fast concat special case
    if cmd[0] == "__FAST_CONCAT__":
        ffmpeg = cmd[1]
        output = cmd[2]
        concat_content = _build_fast_concat_cmd.concat_content

        # Write concat file to temp
        tmp = tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8"
        )
        try:
            tmp.write(concat_content)
            tmp.close()

            actual_cmd = [
                ffmpeg, "-y", "-f", "concat", "-safe", "0",
                "-i", tmp.name, "-c", "copy", output,
            ]

            if not quiet:
                print("Running ffmpeg (fast concat, no re-encode)...", file=sys.stderr)

            result = subprocess.run(
                actual_cmd, capture_output=True, text=True, creationflags=CREATION_FLAGS,
            )
        finally:
            os.unlink(tmp.name)
    else:
        if not quiet:
            print("Running ffmpeg (re-encoding)...", file=sys.stderr)

        result = subprocess.run(
            cmd, capture_output=True, text=True, creationflags=CREATION_FLAGS,
        )

    elapsed = time.time() - start_time

    if result.returncode != 0:
        return {
            "error": f"ffmpeg failed (exit code {result.returncode})",
            "stderr": result.stderr.strip()[-2000:] if result.stderr else "",
        }

    return {"status": "success", "elapsed": round(elapsed, 1)}


def format_dry_run(cmd: list[str], videos: list[VideoInfo]) -> str:
    """Format command for dry-run display."""
    if cmd[0] == "__FAST_CONCAT__":
        ffmpeg = cmd[1]
        output = cmd[2]
        lines = [
            "Fast concat (stream copy, no re-encode)",
            "",
            "Concat file contents:",
            _build_fast_concat_cmd.concat_content,
            "",
            f"Command: {ffmpeg} -y -f concat -safe 0 -i <concat_file> -c copy {output}",
        ]
        return "\n".join(lines)

    # Format the filter_complex nicely
    formatted_parts: list[str] = []
    i = 0
    while i < len(cmd):
        if cmd[i] == "-filter_complex" and i + 1 < len(cmd):
            formatted_parts.append("-filter_complex")
            formatted_parts.append(f'"{cmd[i + 1]}"')
            i += 2
        else:
            formatted_parts.append(cmd[i])
            i += 1

    return " \\\n  ".join(formatted_parts)


def format_human_readable(
    result: dict,
    videos: list[VideoInfo],
    transition: str,
    transition_dur: float,
    target_w: int,
    target_h: int,
    output: str,
) -> str:
    """Format result for human consumption."""
    if "error" in result:
        lines = [f"Error: {result['error']}"]
        if "stderr" in result:
            lines.append(f"Details: {result['stderr'][:500]}")
        return "\n".join(lines)

    lines = [
        "Montage Maker",
        "=============",
        f"Clips: {len(videos)}",
    ]

    for i, v in enumerate(videos, 1):
        lines.append(f"  {i}. {v.path.name} ({v.duration:.1f}s, {v.width}x{v.height})")

    lines.append("")
    lines.append(f"Transition: {transition}" + (f" ({transition_dur}s)" if transition != "none" else ""))
    lines.append(f"Resolution: {target_w}x{target_h}")

    output_path = Path(output)
    if output_path.exists():
        size = output_path.stat().st_size
        size_str = f"{size / (1024 * 1024):.1f} MB" if size > 1024 * 1024 else f"{size / 1024:.1f} KB"
        # Probe output duration
        total_dur = sum(v.duration for v in videos)
        if transition == "crossfade" and len(videos) > 1:
            total_dur -= transition_dur * (len(videos) - 1)
        lines.append(f"Output: {output} (~{total_dur:.1f}s, {size_str})")
    else:
        lines.append(f"Output: {output}")

    if "elapsed" in result:
        lines.append(f"Completed in {result['elapsed']}s")

    return "\n".join(lines)


def build_json_result(
    result: dict,
    videos: list[VideoInfo],
    transition: str,
    transition_dur: float,
    target_w: int,
    target_h: int,
    output: str,
) -> dict:
    """Build JSON output dict."""
    if "error" in result:
        return result

    total_dur = sum(v.duration for v in videos)
    if transition == "crossfade" and len(videos) > 1:
        total_dur -= transition_dur * (len(videos) - 1)

    output_path = Path(output)
    file_size = output_path.stat().st_size if output_path.exists() else 0

    return {
        "status": "success",
        "output": output,
        "clip_count": len(videos),
        "duration": round(total_dur, 1),
        "file_size": file_size,
        "transition": transition,
        "transition_duration": transition_dur,
        "resolution": f"{target_w}x{target_h}",
        "clips": [
            {"path": str(v.path), "duration": round(v.duration, 1)}
            for v in videos
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="FFmpeg Montage Maker - Concatenate video clips into a montage"
    )
    parser.add_argument(
        "directories", nargs="*", help="Directories containing video files"
    )
    parser.add_argument(
        "-o", "--output", default="./montage.mp4", help="Output file path"
    )
    parser.add_argument(
        "-t", "--transition", default="none",
        choices=["none", "crossfade", "fade-to-black"],
        help="Transition type",
    )
    parser.add_argument(
        "-d", "--duration", type=float, default=1.0,
        help="Transition duration in seconds",
    )
    parser.add_argument(
        "-r", "--resolution", help="Force output resolution (e.g. 1920x1080)"
    )
    parser.add_argument(
        "--sort", default="alphabetical",
        choices=["alphabetical", "modified", "random"],
        help="Sort order for clips",
    )
    parser.add_argument(
        "-j", "--json", action="store_true", dest="json_output",
        help="Output as JSON",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="Suppress progress output"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Show command without executing"
    )

    args = parser.parse_args()

    if not args.directories:
        parser.print_help()
        return 1

    # Find tools
    try:
        ffmpeg = find_ffmpeg()
        ffprobe = find_ffprobe()
    except FileNotFoundError as e:
        error = {"error": str(e)}
        if args.json_output:
            print(json.dumps(error, indent=2))
        else:
            print(f"Error: {e}", file=sys.stderr)
        return 1

    # Discover videos
    if not args.quiet:
        print(f"Scanning {len(args.directories)} director{'y' if len(args.directories) == 1 else 'ies'}...", file=sys.stderr)

    video_paths = discover_videos(args.directories, args.sort, args.quiet)

    if not video_paths:
        error = {
            "error": "No video files found",
            "searched": args.directories,
            "supported_extensions": sorted(VIDEO_EXTENSIONS),
        }
        if args.json_output:
            print(json.dumps(error, indent=2))
        else:
            print(f"Error: No video files found in: {', '.join(args.directories)}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(f"Found {len(video_paths)} video clip{'s' if len(video_paths) != 1 else ''}", file=sys.stderr)

    # Probe videos
    videos = probe_videos(video_paths, ffprobe, args.quiet)

    if not videos:
        error = {"error": "No valid video files after probing"}
        if args.json_output:
            print(json.dumps(error, indent=2))
        else:
            print("Error: No valid video files found after probing", file=sys.stderr)
        return 1

    # Validate transition duration
    if args.transition != "none" and len(videos) > 1:
        min_dur = min(v.duration for v in videos)
        if args.duration >= min_dur:
            error = {
                "error": f"Transition duration ({args.duration}s) must be shorter than shortest clip ({min_dur:.1f}s)",
            }
            if args.json_output:
                print(json.dumps(error, indent=2))
            else:
                print(f"Error: {error['error']}", file=sys.stderr)
            return 1

    # Resolve resolution
    target_w, target_h = resolve_target_resolution(videos, args.resolution)

    if not args.quiet:
        print(f"Target resolution: {target_w}x{target_h}", file=sys.stderr)

    # Handle single video
    if len(videos) == 1:
        v = videos[0]
        if v.width == target_w and v.height == target_h and not args.resolution:
            # Simple copy
            cmd = [ffmpeg, "-y", "-i", video_path_for_ffmpeg(v.path.resolve()), "-c", "copy", args.output]
        else:
            # Re-encode with scaling
            scale = build_scale_filter("0:v", target_w, target_h)
            cmd = [
                ffmpeg, "-y", "-i", video_path_for_ffmpeg(v.path.resolve()),
                "-filter_complex", f"{scale}[outv]",
                "-map", "[outv]",
            ]
            if v.has_audio:
                cmd.extend(["-map", "0:a", "-c:a", "aac", "-b:a", "192k"])
            cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
            cmd.append(args.output)
    elif args.transition == "none":
        cmd = build_concat_hard_cut(videos, args.output, target_w, target_h, ffmpeg)
    elif args.transition == "crossfade":
        cmd = build_crossfade(videos, args.output, target_w, target_h, args.duration, ffmpeg)
    elif args.transition == "fade-to-black":
        cmd = build_fade_to_black(videos, args.output, target_w, target_h, args.duration, ffmpeg)
    else:
        error = {"error": f"Unknown transition: {args.transition}"}
        if args.json_output:
            print(json.dumps(error, indent=2))
        else:
            print(f"Error: {error['error']}", file=sys.stderr)
        return 1

    # Dry run
    if args.dry_run:
        dry_output = format_dry_run(cmd, videos)
        if args.json_output:
            print(json.dumps({
                "dry_run": True,
                "command": dry_output,
                "clip_count": len(videos),
                "clips": [{"path": str(v.path), "duration": round(v.duration, 1)} for v in videos],
            }, indent=2))
        else:
            print(dry_output)
        return 0

    # Execute
    result = run_ffmpeg(cmd, args.quiet)

    # Output
    if args.json_output:
        json_result = build_json_result(
            result, videos, args.transition, args.duration, target_w, target_h, args.output
        )
        print(json.dumps(json_result, indent=2))
    else:
        print(format_human_readable(
            result, videos, args.transition, args.duration, target_w, target_h, args.output
        ))

    return 0 if result.get("status") == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
