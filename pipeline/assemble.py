"""Stage 6: assemble the finished MP4 with FFmpeg.

Each render shard is first encoded into a video segment (so only small files travel between
GitHub jobs, not thousands of PNGs). The final step concatenates the segments, burns in the
subtitles / title / cards, mixes voice + sound effects + ducked music, normalises loudness, adds
fades and exports H.264 + AAC (YouTube-friendly, faststart).
"""
from pathlib import Path

from .common import run


def encode_segment(cfg, fmt, work, shard):
    """Frames in work/frames -> work/segments/seg_XXX.mp4 (blended up to the output fps)."""
    work = Path(work)
    frames = sorted((work / "frames").glob("frame_*.png"))
    if not frames:
        raise RuntimeError("no rendered frames found in work/frames")
    fps, step = fmt["fps"], fmt["step"]
    seg_dur = len(frames) * step / fps
    (work / "segments").mkdir(exist_ok=True)
    out = work / "segments" / f"seg_{shard:03d}.mp4"
    smooth = "format=yuv420p,framerate=fps={fps}," if (cfg.get("interpolate") == "blend" and step > 1) else \
        f"format=yuv420p,fps={fps},"
    vf = smooth.format(fps=fps) + "tpad=stop_mode=clone:stop_duration=2"
    run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{fps / step:g}", "-pattern_type", "glob",
         "-i", "frames/frame_*.png", "-vf", vf, "-t", f"{seg_dur:.4f}", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "14", "-pix_fmt", "yuv420p", "-r", fps, out.relative_to(work)], cwd=work)
    for f in frames:
        f.unlink()
    return out


def build(cfg, fmt, timeline, work):
    work = Path(work)
    segs = sorted((work / "segments").glob("seg_*.mp4"))
    if not segs:
        raise RuntimeError("no video segments found")
    (work / "segments.txt").write_text("".join(f"file '{s.relative_to(work).as_posix()}'\n" for s in segs))
    fps, dur = fmt["fps"], timeline["duration"]
    fade_out = max(0.0, dur - 1.0)
    vf = (f"[0:v]subtitles=subtitles.ass,fade=t=in:st=0:d=0.6,fade=t=out:st={fade_out:.2f}:d=1.0[v]")
    af = ("[1:a]aresample=48000,asplit=2[vo1][vo2];"
          "[2:a]aresample=48000,volume=0.9[fx];"
          "[3:a]aresample=48000,volume=0.55[mu];"
          "[mu][vo1]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=450[duck];"
          "[vo2][fx][duck]amix=inputs=3:duration=longest:normalize=0,"
          f"loudnorm=I=-16:TP=-1.5:LRA=11,afade=t=in:d=0.4,afade=t=out:st={max(0.0, dur - 1.4):.2f}:d=1.4[a]")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", "segments.txt",
         "-i", "voice.wav", "-i", "sfx.wav", "-i", "music.wav",
         "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", fps, "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-movflags", "+faststart", "final.mp4"], cwd=work)
    out = work / "final.mp4"
    if not out.exists() or out.stat().st_size < 50_000:
        raise RuntimeError("final.mp4 missing or too small")
    return out
