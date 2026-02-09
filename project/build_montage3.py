#!/usr/bin/env python3
"""
Build montage3: morph transitions synced to detected beats.
- Every clip morphs (dissolve) into the next
- Transitions land on detected beats
- Each clip gets >= 3s of uninterrupted (non-morphing) playback
- Audio from the song is muxed into the final output
"""

import json
import math
import random
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

CF = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
TARGET_W, TARGET_H = 1080, 1920
FPS = 30
MORPH_DUR = 0.5  # dissolve duration in seconds
MIN_CLEAN_PLAY = 3.0  # minimum uninterrupted playback per clip
MIN_BEAT_SPACING = MIN_CLEAN_PLAY + MORPH_DUR  # 3.5s between transition offsets

SOURCE_DIRS = [
    Path(r"C:\Users\Tony Baloney\Downloads\midjourney.com\2026-02-08\__Vids"),
    Path(r"C:\Users\Tony Baloney\Downloads\grok.com\2026-02-08\__Vids"),
]

AUDIO_PATH = Path(r"E:\Workspace.Dev.ClaudeCode.Skills\ffmepgMontageMaker\project\firstmontage\Lo-Fi House Mix_edited.wav")
OUT_DIR = Path(r"E:\Workspace.Dev.ClaudeCode.Skills\ffmepgMontageMaker\project\firstmontage")
OUTPUT_NAME = "montage3.mp4"
RANDOM_SEED = 2026

# All clips used in montage.mp4 and montage2.mp4
EXCLUDE_FILES = {
    # montage.mp4 (21 clips)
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
    # montage2.mp4 (20 clips)
    "2b7d6605-4a77-mleeulpr.mp4", "d9e544cb-f3fa-mleeuwxf.mp4",
    "0a697a69-7dd2-mlend8ef.mp4", "086e308b-4022-mleetcxi.mp4",
    "0065a7d0-db22-mleetbnw.mp4", "f0d6672f-f424-mleet2ld.mp4",
    "7d0fb65a-c349-mlenbfro.mp4", "63a6f7b3-b913-mlenb96n.mp4",
    "7e7bcbc5-43e5-mlendo0z.mp4", "b257e53d-859a-mlenfcaq.mp4",
    "76b05b8c-5ee3-mlenh9qq.mp4", "8f529076-bfff-mlenh3m7.mp4",
    "c35e0093-f5e4-mleetg4x.mp4", "65f715f7-865f-mlenh9ke.mp4",
    "726a9cda-85c1-mlene2di.mp4", "b5615196-a8db-mleet7wr.mp4",
    "bd6c66c9-0301-mleeuwxr.mp4", "5218d514-0915-mleni1bt.mp4",
    "82ef49f6-927a-mleeu5dz.mp4", "95b37d6a-a4aa-mleex1bn.mp4",
}


@dataclass
class VideoInfo:
    path: Path
    w: int
    h: int
    dur: float
    src: str


# ── Beat Detection ───────────────────────────────────────────


def detect_beats(audio_path: Path) -> list[float]:
    """Detect beats via low-frequency energy onset detection."""
    print("  Decoding bass band (40-200Hz)...", flush=True)

    # Decode to mono, bandpass for kick drum, downsample to 11025Hz
    cmd = [
        "ffmpeg", "-i", str(audio_path),
        "-af", "highpass=f=40,lowpass=f=200",
        "-ac", "1", "-ar", "11025",
        "-f", "s16le", "-acodec", "pcm_s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=CF)
    if proc.returncode != 0:
        print(f"  ERROR decoding audio: {proc.stderr[-200:]}")
        sys.exit(1)

    raw = proc.stdout
    n_samples = len(raw) // 2
    samples = struct.unpack(f"<{n_samples}h", raw)
    sr = 11025

    print(f"  {n_samples} samples ({n_samples / sr:.1f}s at {sr}Hz)", flush=True)

    # Compute energy envelope in 20ms windows with 10ms hop
    win_samples = int(sr * 0.02)  # 220 samples
    hop_samples = int(sr * 0.01)  # 110 samples
    hop_sec = hop_samples / sr

    energies: list[float] = []
    for start in range(0, n_samples - win_samples, hop_samples):
        window = samples[start : start + win_samples]
        energy = sum(s * s for s in window) / win_samples
        energies.append(energy)

    # Compute onset strength (positive energy difference)
    onset: list[float] = [0.0]
    for i in range(1, len(energies)):
        diff = energies[i] - energies[i - 1]
        onset.append(max(0.0, diff))

    # Adaptive peak picking
    # Compare each frame against local average in a ~300ms window
    local_window = int(0.3 / hop_sec)  # frames in 300ms
    beats: list[float] = []

    for i in range(local_window, len(onset) - local_window):
        region = onset[i - local_window : i + local_window + 1]
        local_mean = sum(region) / len(region)
        local_max = max(region)

        # Must be above threshold AND be a local peak
        if onset[i] < local_mean * 3.0:
            continue
        if onset[i] < local_max * 0.8:
            continue

        # Check it's a local maximum in a ~40ms window
        peak_win = int(0.04 / hop_sec)
        neighborhood = onset[max(0, i - peak_win) : i + peak_win + 1]
        if onset[i] < max(neighborhood):
            continue

        t = i * hop_sec
        # Deduplicate: skip if too close to previous beat
        if beats and t - beats[-1] < 0.2:
            continue

        beats.append(t)

    print(f"  Detected {len(beats)} raw beat candidates", flush=True)
    return beats


def estimate_bpm(beats: list[float]) -> float:
    """Estimate BPM from beat intervals."""
    if len(beats) < 3:
        return 120.0

    intervals: list[float] = []
    for i in range(1, len(beats)):
        interval = beats[i] - beats[i - 1]
        if 0.3 < interval < 1.5:  # reasonable beat interval range
            intervals.append(interval)

    if not intervals:
        return 120.0

    # Use median interval
    intervals.sort()
    median = intervals[len(intervals) // 2]
    bpm = 60.0 / median
    return bpm


def snap_to_grid(beats: list[float], bpm: float, song_dur: float) -> list[float]:
    """Generate a clean beat grid from detected BPM and phase."""
    beat_interval = 60.0 / bpm

    # Find best phase offset by scoring against detected beats
    best_phase = 0.0
    best_score = 0.0
    # Try 100 phase offsets within one beat interval
    for step in range(100):
        phase = step * beat_interval / 100
        score = 0.0
        t = phase
        while t < song_dur:
            # Score: sum of closeness to any detected beat
            for b in beats:
                dist = abs(t - b)
                if dist < 0.1:
                    score += 1.0 - dist / 0.1
            t += beat_interval
        if score > best_score:
            best_score = score
            best_phase = phase

    # Generate grid
    grid: list[float] = []
    t = best_phase
    while t < song_dur:
        grid.append(round(t, 4))
        t += beat_interval

    return grid


def select_transition_beats(
    beat_grid: list[float], song_dur: float
) -> list[float]:
    """Select beats for transitions: >= MIN_BEAT_SPACING apart,
    first beat >= MIN_CLEAN_PLAY, last beat allows MIN_CLEAN_PLAY + MORPH_DUR at end."""
    max_last_beat = song_dur - MIN_CLEAN_PLAY - MORPH_DUR

    selected: list[float] = []
    for b in beat_grid:
        if b < MIN_CLEAN_PLAY:
            continue
        if b > max_last_beat:
            break
        if not selected or (b - selected[-1]) >= MIN_BEAT_SPACING:
            selected.append(b)

    return selected


# ── Video Discovery & Processing ─────────────────────────────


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


def discover_clips(needed: int) -> list[VideoInfo]:
    """Find vertical clips, excluding previously used, select needed count."""
    vertical: dict[str, list[VideoInfo]] = {}

    for d in SOURCE_DIRS:
        src = d.parent.parent.name
        vertical[src] = []
        print(f"  Scanning {src}...", flush=True)
        for f in sorted(d.glob("*.mp4")):
            if f.name in EXCLUDE_FILES:
                continue
            info = probe_video(f, src)
            if info and info.dur >= MIN_CLEAN_PLAY and info.h > info.w:
                vertical[src].append(info)
        print(f"    {len(vertical[src])} available vertical clips")

    random.seed(RANDOM_SEED)
    sources = list(vertical.keys())
    per_source = needed // len(sources)
    remainder = needed % len(sources)

    selected: list[VideoInfo] = []
    for i, src in enumerate(sources):
        count = per_source + (1 if i < remainder else 0)
        pool = vertical[src]
        random.shuffle(pool)
        selected.extend(pool[:count])

    random.shuffle(selected)
    return selected[:needed]


def process_clips(
    clips: list[VideoInfo], clip_durations: list[float]
) -> list[Path]:
    """Trim each clip to its required duration, crop to 1080x1920, strip audio."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    processed: list[Path] = []

    vf = (
        f"scale={TARGET_W}:{TARGET_H}:force_original_aspect_ratio=increase,"
        f"crop={TARGET_W}:{TARGET_H},fps={FPS}"
    )

    n = len(clips)
    for i, (c, dur) in enumerate(zip(clips, clip_durations), 1):
        dst = OUT_DIR / f"clip_{i:02d}.mp4"
        # Ensure we don't exceed source duration
        trim_dur = min(dur, c.dur)
        cmd = [
            "ffmpeg", "-y", "-i", c.path.as_posix(),
            "-t", f"{trim_dur:.3f}", "-an",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "23",
            dst.as_posix(),
        ]
        tag = c.src[:2].upper()
        print(
            f"  [{i:2d}/{n}] [{tag}] {c.path.name} -> {dst.name} ({trim_dur:.2f}s)",
            end=" ... ", flush=True,
        )
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=CF)
        if r.returncode == 0:
            print(f"OK ({dst.stat().st_size // 1024} KB)")
            processed.append(dst)
        else:
            print("FAILED")
            print(f"    {r.stderr[-300:]}", file=sys.stderr)
            sys.exit(1)

    return processed


# ── Montage Assembly ─────────────────────────────────────────


def build_montage(
    clips: list[Path],
    transition_offsets: list[float],
    song_dur: float,
) -> Path:
    """Build xfade chain with dissolve transitions at beat-synced offsets, mux audio."""
    output = OUT_DIR / OUTPUT_NAME
    n = len(clips)

    cmd = ["ffmpeg", "-y"]

    # Video inputs
    for c in clips:
        cmd.extend(["-i", c.as_posix()])

    # Audio input (last input index = n)
    cmd.extend(["-i", str(AUDIO_PATH)])

    filter_parts: list[str] = []

    # Label each video input
    for i in range(n):
        filter_parts.append(f"[{i}:v]null[v{i}]")

    # Chain dissolve xfade at each transition offset
    prev_label = "v0"
    for i in range(1, n):
        out_label = "outv" if i == n - 1 else f"xf{i}"
        offset = transition_offsets[i - 1]
        filter_parts.append(
            f"[{prev_label}][v{i}]xfade=transition=dissolve"
            f":duration={MORPH_DUR:.6f}:offset={offset:.6f}[{out_label}]"
        )
        prev_label = out_label

    filter_str = ";\n".join(filter_parts)
    cmd.extend(["-filter_complex", filter_str])
    cmd.extend(["-map", "[outv]"])
    cmd.extend(["-map", f"{n}:a"])  # audio from last input
    cmd.extend(["-c:v", "libx264", "-preset", "medium", "-crf", "23"])
    cmd.extend(["-c:a", "aac", "-b:a", "192k"])
    cmd.extend(["-shortest"])
    cmd.append(output.as_posix())

    # Estimate output duration
    last_offset = transition_offsets[-1]
    last_clip_dur = clips[-1]  # we'll compute from clip durations
    est_dur = last_offset + 5  # rough estimate

    print(f"\n  Rendering montage ({n} clips, {len(transition_offsets)} morph transitions)...", flush=True)
    start = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=CF)
    elapsed = time.time() - start

    if r.returncode != 0:
        print(f"  FAILED: {r.stderr[-1500:]}")
        sys.exit(1)

    print(f"  Done in {elapsed:.1f}s")
    return output


def verify_output(output: Path):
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

    print(f"\n{'=' * 60}")
    print(f"OUTPUT: {output.name}")
    print(f"{'=' * 60}")
    print(f"  Resolution: {vs['width']}x{vs['height']}")
    print(f"  Duration:   {dur:.1f}s")
    print(f"  FPS:        {vs['r_frame_rate']}")
    print(f"  Audio:      {'none' if not audio else audio[0]['codec_name']}")
    print(f"  Size:       {size_mb:.1f} MB")


# ── Main ─────────────────────────────────────────────────────


def main():
    print("=" * 60)
    print("MONTAGE 3: Beat-Synced Morph Transitions")
    print("=" * 60)

    # Step 1: Analyze audio
    print(f"\nStep 1: Analyzing audio ({AUDIO_PATH.name})...")
    song_dur = 122.671  # from probe

    raw_beats = detect_beats(AUDIO_PATH)
    bpm = estimate_bpm(raw_beats)
    print(f"  Estimated BPM: {bpm:.1f}")

    beat_grid = snap_to_grid(raw_beats, bpm, song_dur)
    print(f"  Beat grid: {len(beat_grid)} beats at {bpm:.1f} BPM")

    # Step 2: Select transition beats
    print(f"\nStep 2: Selecting transition beats (>= {MIN_BEAT_SPACING}s apart)...")
    transition_beats = select_transition_beats(beat_grid, song_dur)
    num_clips = len(transition_beats) + 1

    print(f"  {len(transition_beats)} transitions -> {num_clips} clips needed")
    print(f"  First transition at: {transition_beats[0]:.2f}s")
    print(f"  Last transition at:  {transition_beats[-1]:.2f}s")

    # Show beat spacing
    spacings = [transition_beats[0]]
    for i in range(1, len(transition_beats)):
        spacings.append(transition_beats[i] - transition_beats[i - 1])
    spacings.append(song_dur - transition_beats[-1])
    print(f"  Clip visible times: min={min(spacings):.2f}s, max={max(spacings):.2f}s, avg={sum(spacings)/len(spacings):.2f}s")

    # Step 3: Calculate clip durations for xfade chain
    # clip[0].dur = transition_beats[0] + MORPH_DUR
    # clip[i].dur = transition_beats[i] - transition_beats[i-1] + MORPH_DUR
    # clip[last].dur = song_dur - transition_beats[-1]
    print(f"\nStep 3: Computing clip durations...")
    clip_durations: list[float] = []
    clip_durations.append(transition_beats[0] + MORPH_DUR)
    for i in range(1, len(transition_beats)):
        clip_durations.append(transition_beats[i] - transition_beats[i - 1] + MORPH_DUR)
    clip_durations.append(song_dur - transition_beats[-1])

    print(f"  Clip durations: {', '.join(f'{d:.2f}s' for d in clip_durations)}")

    # Check no clip exceeds source video length (~5.2s min)
    max_dur = max(clip_durations)
    print(f"  Longest clip needed: {max_dur:.2f}s")
    if max_dur > 6.0:
        print(f"  WARNING: Some clips need > 6s, may exceed source video length")

    # Step 4: Discover and select clips
    print(f"\nStep 4: Selecting {num_clips} fresh clips (excluding {len(EXCLUDE_FILES)} used)...")
    clips = discover_clips(num_clips)
    if len(clips) < num_clips:
        print(f"  ERROR: Only found {len(clips)} clips, need {num_clips}")
        sys.exit(1)

    # Verify each clip's source duration covers what we need
    for i, (c, needed_dur) in enumerate(zip(clips, clip_durations)):
        if c.dur < needed_dur:
            print(f"  WARNING: clip {i+1} ({c.path.name}) is {c.dur:.1f}s, need {needed_dur:.2f}s - will use available")

    # Step 5: Process clips
    print(f"\nStep 5: Processing {num_clips} clips...")
    processed = process_clips(clips, clip_durations)

    # Step 6: Build montage
    print(f"\nStep 6: Building montage with beat-synced dissolve morphs...")
    output = build_montage(processed, transition_beats, song_dur)

    # Step 7: Verify
    verify_output(output)

    # Print transition summary
    print(f"\nTransition timeline:")
    print(f"  {'Beat':>8s}  {'Clip':>6s}  {'Clean':>7s}")
    print(f"  {'0.00s':>8s}  {'#1':>6s}  {transition_beats[0]:.2f}s")
    for i, b in enumerate(transition_beats):
        clean = (transition_beats[i + 1] - b - MORPH_DUR) if i + 1 < len(transition_beats) else (song_dur - b - MORPH_DUR)
        print(f"  {b:>7.2f}s  {'#' + str(i + 2):>6s}  {clean:.2f}s")

    print(f"\nMontage ready at: {output}")


if __name__ == "__main__":
    main()
