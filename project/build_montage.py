#!/usr/bin/env python3
"""
Build a ~1-minute vertical montage with mixed transitions.
- N clips x 3s, trimmed and cropped to 1080x1920
- Per-pair transitions: mix of hard cuts and xfade effects
- No audio (ready for music overlay)
"""

import json
import random
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

CF = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
TARGET_W, TARGET_H = 1080, 1920
CLIP_DUR = 3.0
FPS = 30

SOURCE_DIRS = [
    Path(r"C:\Users\Tony Baloney\Downloads\midjourney.com\2026-02-08\__Vids"),
    Path(r"C:\Users\Tony Baloney\Downloads\grok.com\2026-02-08\__Vids"),
]

OUT_DIR = Path(r"E:\Workspace.Dev.ClaudeCode.Skills\ffmepgMontageMaker\project\firstmontage")
OUTPUT_NAME = "montage2.mp4"
RANDOM_SEED = 777

# Files used in montage.mp4 - exclude from selection
EXCLUDE_FILES = {
    "0cfd2137-5691-mlenibsx.mp4", "65925212-7ede-mlenenbx.mp4",
    "90f45b03-b5bf-mlenakkt.mp4", "bb5f65a3-6fb3-mleeviuf.mp4",
    "65b186de-8f4c-mlengdyg.mp4", "f6922c4d-9dc9-mlencbrk.mp4",
    "8cf1eb51-7d10-mleewwsg.mp4", "111b7e34-71e3-mlemlgki.mp4",
    "d2a94988-702f-mleew240.mp4", "4c1e79e5-9397-mlemn79j.mp4",
    "ca4098a2-6890-mlenencu.mp4", "f9995d76-d759-mlemn9o5.mp4",
    "82f8a5e1-464f-mlendbtf.mp4", "04e0e950-cf66-mleevgrg.mp4",
    "68ced283-bf78-mleneb39.mp4", "2cc259c0-bc46-mlenibr3.mp4",
    "f847ea50-e586-mleew3u7.mp4", "c38e2a77-585c-mlengx9y.mp4",
    "84b5b447-903a-mlenakkt.mp4", "b6c4b49d-f465-mleeujqj.mp4",
    "2f9c24c3-e475-mlemn76m.mp4",
}

# --- Transition plan for montage2 ---
# 19 pairs for 20 clips. Different rhythm from montage.mp4:
# opens with a transition (contrast), mixes in new xfade types,
# uses rapid-fire triple hard cuts for crescendo.
TRANSITION_PLAN = [
    ("slideright", 0.3),                 # 1->2  open with motion (surprise)
    None,                                # 2->3  hard cut
    ("fadeblack", 0.35),                 # 3->4  breath through black
    None,                                # 4->5  hard cut
    None,                                # 5->6  hard cut (double punch)
    ("horzopen", 0.4),                   # 6->7  horizontal reveal
    ("wipedown", 0.3),                   # 7->8  consecutive: wipe down
    None,                                # 8->9  hard cut
    ("radial", 0.35),                    # 9->10 radial sweep
    None,                                # 10->11 hard cut
    ("vertopen", 0.3),                    # 11->12 vertical reveal
    None,                                # 12->13 hard cut (mid-montage reset)
    None,                                # 13->14 hard cut
    None,                                # 14->15 triple hard cut crescendo
    ("dissolve", 0.3),                   # 15->16 dissolve release
    ("smoothdown", 0.3),                 # 16->17 consecutive flow
    None,                                # 17->18 hard cut
    ("circleopen", 0.35),               # 18->19 circle open
    None,                                # 19->20 hard cut (end strong)
]

NUM_CLIPS = len(TRANSITION_PLAN) + 1  # 20


@dataclass
class VideoInfo:
    path: Path
    w: int
    h: int
    dur: float
    src: str


def probe_video(f: Path, src: str) -> VideoInfo | None:
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", f.as_posix()],
        capture_output=True, text=True, creationflags=CF,
    )
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout)
        vs = next(s for s in data["streams"] if s["codec_type"] == "video")
        dur = float(data["format"]["duration"])
        return VideoInfo(f, int(vs["width"]), int(vs["height"]), dur, src)
    except Exception:
        return None


def discover_and_select() -> list[VideoInfo]:
    """Find all vertical clips >= 3s, select NUM_CLIPS mixed from both sources."""
    vertical: dict[str, list[VideoInfo]] = {}

    for d in SOURCE_DIRS:
        src = d.parent.parent.name
        vertical[src] = []
        print(f"Scanning {src}...", flush=True)
        for f in sorted(d.glob("*.mp4")):
            if f.name in EXCLUDE_FILES:
                continue
            info = probe_video(f, src)
            if info and info.dur >= CLIP_DUR and info.h > info.w:
                vertical[src].append(info)
        print(f"  {len(vertical[src])} vertical clips >= {CLIP_DUR}s (after excluding {len(EXCLUDE_FILES)} used)")

    sources = list(vertical.keys())
    per_source = NUM_CLIPS // len(sources)
    remainder = NUM_CLIPS % len(sources)

    random.seed(RANDOM_SEED)
    selected: list[VideoInfo] = []
    for i, src in enumerate(sources):
        count = per_source + (1 if i < remainder else 0)
        pool = vertical[src]
        random.shuffle(pool)
        selected.extend(pool[:count])

    random.shuffle(selected)
    return selected[:NUM_CLIPS]


def process_clips(clips: list[VideoInfo]) -> list[Path]:
    """Trim to 3s, strip audio, crop-to-fill 1080x1920."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    processed: list[Path] = []

    vf = (
        f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_W}:{TARGET_H},fps={FPS}"
    )

    for i, c in enumerate(clips, 1):
        dst = OUT_DIR / f"clip_{i:02d}.mp4"
        cmd = [
            "ffmpeg", "-y", "-i", c.path.as_posix(),
            "-t", str(CLIP_DUR), "-an",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "23",
            dst.as_posix(),
        ]
        label = f"[{c.src[:2].upper()}] {c.w}x{c.h}"
        print(f"  [{i:2d}/{NUM_CLIPS}] {label} {c.path.name} -> {dst.name}", end=" ... ", flush=True)
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=CF)
        if r.returncode == 0:
            print(f"OK ({dst.stat().st_size // 1024} KB)")
            processed.append(dst)
        else:
            print(f"FAILED")
            sys.exit(1)

    return processed


def build_montage(clips: list[Path]) -> Path:
    """Build montage with mixed transitions via xfade chain."""
    output = OUT_DIR / OUTPUT_NAME
    n = len(clips)

    # Build ffmpeg command
    cmd = ["ffmpeg", "-y"]
    for c in clips:
        cmd.extend(["-i", c.as_posix()])

    filter_parts: list[str] = []

    # No scaling needed - clips are already 1080x1920@30fps
    # Just label each input
    for i in range(n):
        filter_parts.append(f"[{i}:v]null[v{i}]")

    # Chain xfade filters
    prev_label = "v0"
    running_dur = CLIP_DUR

    for i in range(1, n):
        trans = TRANSITION_PLAN[i - 1]
        out_label = "outv" if i == n - 1 else f"xf{i}"

        if trans is None:
            # Hard cut: 1-frame xfade (imperceptible)
            xfade_dur = 1.0 / FPS
            xfade_type = "fade"
        else:
            xfade_type, xfade_dur = trans

        offset = running_dur - xfade_dur
        filter_parts.append(
            f"[{prev_label}][v{i}]xfade=transition={xfade_type}"
            f":duration={xfade_dur:.6f}:offset={offset:.6f}[{out_label}]"
        )
        running_dur = offset + CLIP_DUR
        prev_label = out_label

    filter_str = ";\n".join(filter_parts)
    cmd.extend(["-filter_complex", filter_str])
    cmd.extend(["-map", "[outv]"])
    cmd.extend(["-an"])
    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
    cmd.append(output.as_posix())

    print(f"\nRendering montage ({running_dur:.1f}s estimated)...", flush=True)
    start = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=CF)
    elapsed = time.time() - start

    if r.returncode != 0:
        print(f"FAILED: {r.stderr[-1000:]}")
        sys.exit(1)

    print(f"Done in {elapsed:.1f}s")
    return output


def print_plan(clips: list[VideoInfo]):
    """Print the transition plan."""
    print(f"\n{'='*60}")
    print(f"MONTAGE PLAN: {NUM_CLIPS} clips, ~60s")
    print(f"{'='*60}")

    total_transition_time = 0.0
    for i, c in enumerate(clips, 1):
        src_tag = c.src[:2].upper()
        print(f"  {i:2d}. [{src_tag}] {c.path.name}")
        if i <= len(TRANSITION_PLAN):
            trans = TRANSITION_PLAN[i - 1]
            if trans is None:
                print(f"      --- HARD CUT ---")
            else:
                name, dur = trans
                total_transition_time += dur
                print(f"      ~~~ {name} ({dur}s) ~~~")

    est_duration = NUM_CLIPS * CLIP_DUR - total_transition_time
    print(f"\nTransitions: {sum(1 for t in TRANSITION_PLAN if t is not None)} effects, "
          f"{sum(1 for t in TRANSITION_PLAN if t is None)} hard cuts")
    print(f"Transition time: {total_transition_time:.1f}s")
    print(f"Estimated duration: {est_duration:.1f}s")


def verify_output(output: Path):
    """Probe and display final output info."""
    r = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_format", "-show_streams", str(output)],
        capture_output=True, text=True, creationflags=CF,
    )
    data = json.loads(r.stdout)
    vs = next(s for s in data["streams"] if s["codec_type"] == "video")
    dur = float(data["format"]["duration"])
    size_mb = int(data["format"]["size"]) / (1024 * 1024)
    audio = [s for s in data["streams"] if s["codec_type"] == "audio"]

    print(f"\n{'='*60}")
    print(f"OUTPUT: {output.name}")
    print(f"{'='*60}")
    print(f"  Resolution: {vs['width']}x{vs['height']}")
    print(f"  Duration:   {dur:.1f}s")
    print(f"  FPS:        {vs['r_frame_rate']}")
    print(f"  Audio:      {'none' if not audio else audio[0]['codec_name']}")
    print(f"  Size:       {size_mb:.1f} MB")


def main():
    print("=== FFmpeg Montage Builder (Mixed Transitions) ===\n")

    print("Step 1: Discovering clips...")
    clips = discover_and_select()
    print_plan(clips)

    print(f"\nStep 2: Processing {NUM_CLIPS} clips (trim 3s, crop 1080x1920, strip audio)...")
    processed = process_clips(clips)

    print(f"\nStep 3: Building montage with mixed transitions...")
    output = build_montage(processed)

    verify_output(output)
    print(f"\nMontage ready at: {output}")


if __name__ == "__main__":
    main()
