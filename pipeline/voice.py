"""Stage 2: text-to-speech for every line (Piper: free, open-source, offline) and the master timeline.

Outputs (in work dir): voice.wav, timeline.json (per-line timing, per-frame mouth envelope, scenes).
TTS_BACKEND=fake produces speech-like blips instead of speech - ONLY for offline testing; the
upload step refuses videos made with it.
"""
import io
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import wave
from pathlib import Path

import numpy as np

from .common import ROOT, load_cast, run, stable_seed, write_json

SR = 24000
LEAD_IN = 2.0        # title card time before the first line
LINE_GAP = 0.3
SCENE_GAP = 0.9
OUTRO = 2.8          # end card time after the last line

# Legacy GitHub-release builds of the same Piper voices; used only if the main download route
# (python -m piper.download_voices, from Hugging Face) is unreachable. Quality of the fallback can be lower.
GH_LEGACY = {
    "en_US-lessac-medium": "en-us-lessac-medium",
    "en_US-ryan-medium": "en-us-ryan-medium",
    "en_US-amy-medium": "en-us-amy-low",
}
GH_URL = "https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-{name}.tar.gz"


def piper_python():
    return os.environ.get("PIPER_PYTHON", sys.executable)


def ensure_voice(model, vdir):
    onnx, cfg = vdir / f"{model}.onnx", vdir / f"{model}.onnx.json"
    if onnx.exists() and cfg.exists():
        return onnx
    vdir.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([piper_python(), "-m", "piper.download_voices", model, "--download-dir", str(vdir)],
                       capture_output=True, text=True)
    if onnx.exists() and cfg.exists():
        return onnx
    print(f"[voice] main download failed for {model}: {(r.stderr or r.stdout)[-300:]}")
    legacy = GH_LEGACY.get(model)
    if legacy:
        print(f"[voice] trying GitHub release build '{legacy}'")
        with urllib.request.urlopen(GH_URL.format(name=legacy), timeout=300) as resp:
            data = resp.read()
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            members = [m for m in tf.getmembers() if m.name.endswith((".onnx", ".onnx.json"))]
            for m in members:
                dest = onnx if m.name.endswith(".onnx") else cfg
                with tf.extractfile(m) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)
        if onnx.exists() and cfg.exists():
            return onnx
    raise RuntimeError(f"Could not obtain Piper voice {model}")


def _piper(text, voice, out_wav, vdir):
    onnx = ensure_voice(voice["model"], vdir)
    cmd = [piper_python(), "-m", "piper", "-m", str(onnx), "-f", str(out_wav),
           "--length-scale", f"{1.0 / max(0.5, voice.get('speed', 1.0)):.3f}"]
    r = subprocess.run(cmd, input=text, capture_output=True, text=True)
    if r.returncode != 0 or not Path(out_wav).exists():
        raise RuntimeError(f"piper failed: {r.stderr[-1500:]}")


def _fake(text, out_wav, pitch, seed):
    words = max(1, len(text.split()))
    rng = np.random.default_rng(seed)
    parts = []
    for _ in range(words):
        n = int(SR * rng.uniform(0.16, 0.30))
        t = np.arange(n) / SR
        f0 = 170 * pitch * rng.uniform(0.9, 1.15)
        env = np.sin(np.pi * np.linspace(0, 1, n)) ** 1.5
        parts.append(0.4 * env * (np.sin(2 * np.pi * f0 * t) + 0.4 * np.sin(4 * np.pi * f0 * t)))
        parts.append(np.zeros(int(SR * 0.06)))
    write_wav(out_wav, np.concatenate(parts), SR)


def write_wav(path, x, sr):
    x = np.clip(x, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        sr, n, ch = w.getframerate(), w.getnframes(), w.getnchannels()
        x = np.frombuffer(w.readframes(n), dtype="<i2").astype(np.float32) / 32768
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def _shape(raw, pitch, out):
    """Pitch-shift (speed-neutral), trim silence at the ends, resample to the common format."""
    with wave.open(str(raw), "rb") as w:
        sr = w.getframerate()
    p = max(0.5, min(2.0, pitch))
    chain = []
    if abs(p - 1) > 0.005:
        chain.append(f"asetrate={sr * p:.0f},aresample={SR},atempo={1 / p:.4f}")
    else:
        chain.append(f"aresample={SR}")
    # trim leading silence, then trailing silence (via reverse). NOT stop_periods: that cuts the line at the first
    # pause (a comma), which silently dropped most of every sentence in an earlier version.
    chain.append("silenceremove=start_periods=1:start_threshold=-50dB,areverse,"
                 "silenceremove=start_periods=1:start_threshold=-50dB,areverse")
    run(["ffmpeg", "-y", "-loglevel", "error", "-i", raw, "-af", ",".join(chain), "-ac", "1", "-ar", SR, out])


def build(cfg, sb, work, fps):
    work = Path(work)
    lines_dir = work / "lines"
    lines_dir.mkdir(parents=True, exist_ok=True)
    vdir = ROOT / "voices"
    backend = os.environ.get("TTS_BACKEND", "piper")
    cast = load_cast()
    voices = {c["id"]: c["voice"] for c in sb["characters"]}
    voices["narrator"] = cast["narrator"]["voice"]

    t = LEAD_IN
    audio_parts, lines, scenes = [], [], []
    idx = 0
    for si, scene in enumerate(sb["scenes"]):
        s_start = t
        for ln in scene["lines"]:
            v = voices[ln["speaker"]]
            raw, shaped = lines_dir / f"{idx:03d}_raw.wav", lines_dir / f"{idx:03d}.wav"
            if backend == "fake":
                _fake(ln["text"], raw, v["pitch"], stable_seed(ln["text"]))
                _shape(raw, 1.0, shaped)
            else:
                _piper(ln["text"], v, raw, vdir)
                _shape(raw, v["pitch"], shaped)
            x, _ = read_wav(shaped)
            if len(x) < SR * 0.15:
                raise RuntimeError(f"line {idx} produced almost no audio: {ln['text']!r}")
            dur = len(x) / SR
            win = SR // fps
            nfr = int(np.ceil(dur * fps))
            rms = np.array([np.sqrt(np.mean(x[i * win:(i + 1) * win] ** 2) + 1e-12) for i in range(nfr)])
            ref = np.percentile(rms, 95) or 1.0
            env = np.convolve(np.clip(rms / ref, 0, 1), [0.25, 0.5, 0.25], mode="same")
            rec = {"idx": idx, "scene": si, "speaker": ln["speaker"], "text": ln["text"],
                   "emotion": ln["emotion"], "action": ln["action"],
                   "start": round(t, 3), "end": round(t + dur, 3),
                   "start_frame": int(round(t * fps)), "end_frame": int(round((t + dur) * fps)),
                   "env": [round(float(e), 3) for e in env]}
            if ln.get("card"):
                rec["card"] = ln["card"]
            lines.append(rec)
            audio_parts.append((t, x))
            t += dur + LINE_GAP
            idx += 1
        scenes.append({"title": scene.get("title", ""), "setting": scene["setting"], "present": scene["present"],
                       "props": scene.get("props", []), "start": round(s_start, 3),
                       "start_frame": int(round(s_start * fps)), "end_frame": int(round((t + 0.5) * fps))})
        t += SCENE_GAP
    outro_start = t - SCENE_GAP + 0.5
    total = outro_start + OUTRO
    master = np.zeros(int(total * SR) + SR)
    for start, x in audio_parts:
        i = int(start * SR)
        master[i:i + len(x)] += x
    write_wav(work / "voice.wav", master * 0.95, SR)
    timeline = {"fps": fps, "duration": round(total, 3), "total_frames": int(round(total * fps)),
                "outro_start": round(outro_start, 3), "outro_start_frame": int(round(outro_start * fps)),
                "lead_in": LEAD_IN, "tts_backend": backend, "characters": sb["characters"],
                "scenes": scenes, "lines": lines}
    write_json(work / "timeline.json", timeline)
    return timeline
