"""Stage 7c: refuse to upload anything that is not a sound, complete video.

Checks the MP4 with ffprobe / ffmpeg: streams, resolution/aspect for the format, duration limits and
agreement with the timeline, audible audio, non-blank picture (sampled frames), captions and thumbnail.
"""
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageStat

from .common import run


def probe(path):
    r = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path])
    return json.loads(r.stdout)


def _mean_volume(path):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"],
                       capture_output=True, text=True)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr)
    return float(m.group(1)) if m else None


def check(work, fmt, timeline):
    """Return a list of problems (empty list = good to upload)."""
    work = Path(work)
    problems = []
    video = work / "final.mp4"
    if not video.exists():
        return ["final.mp4 is missing"]
    info = probe(video)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dur = float(info["format"]["duration"])
    if not v:
        problems.append("no video stream")
    else:
        if v["codec_name"] != "h264":
            problems.append(f"video codec is {v['codec_name']}, expected h264")
        if (v["width"], v["height"]) != (fmt["width"], fmt["height"]):
            problems.append(f"size {v['width']}x{v['height']} != expected {fmt['width']}x{fmt['height']}")
        num, den = (int(x) for x in v["r_frame_rate"].split("/"))
        if den and abs(num / den - fmt["fps"]) > 0.5:
            problems.append(f"frame rate {num / den:.2f} != {fmt['fps']}")
    if not a:
        problems.append("no audio stream")
    else:
        mv = _mean_volume(video)
        if mv is None or mv < -40:
            problems.append(f"audio is silent or far too quiet (mean {mv} dB)")
    lo, hi = fmt["hard_seconds"]
    if not lo <= dur <= hi:
        problems.append(f"duration {dur:.1f}s outside allowed {lo}-{hi}s")
    if abs(dur - timeline["duration"]) > 1.0:
        problems.append(f"duration {dur:.1f}s differs from the timeline {timeline['duration']:.1f}s (missing frames?)")
    if video.stat().st_size < 150_000:
        problems.append("file is suspiciously small")

    # picture: sample frames and make sure they are not blank / identical
    stds = []
    for frac in (0.15, 0.4, 0.65, 0.9):
        out = work / f"_check_{int(frac * 100)}.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{dur * frac:.2f}", "-i", str(video),
                        "-frames:v", "1", str(out)], capture_output=True)
        if out.exists():
            stds.append(sum(ImageStat.Stat(Image.open(out).convert("L")).stddev))
            out.unlink()
    if len(stds) < 4 or min(stds) < 8:
        problems.append(f"picture looks blank or broken (sampled contrast {stds})")

    srt = work / "subtitles.srt"
    if not srt.exists() or srt.read_text(encoding="utf-8").count("-->") < max(4, len(timeline["lines"]) // 2):
        problems.append("subtitles missing or too few")
    thumb = work / "thumbnail.jpg"
    if not thumb.exists():
        problems.append("thumbnail missing")
    else:
        if thumb.stat().st_size > 2_000_000:
            problems.append("thumbnail larger than YouTube's 2 MB limit")
        if Image.open(thumb).size != (1280, 720):
            problems.append("thumbnail is not 1280x720")
    if timeline.get("tts_backend") == "fake":
        problems.append("voices are the test stand-in (TTS_BACKEND=fake), not real Piper speech")
    return problems
