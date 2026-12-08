import datetime as dt
import hashlib
import json
import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config():
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_cast():
    with open(ROOT / "characters.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def fmt_cfg(cfg, kind):
    """Format settings for 'short'/'long'. KT_QUICK=1 shrinks everything for fast pipeline tests."""
    f = dict(cfg["formats"][kind])
    if os.environ.get("KT_QUICK"):
        scale = float(os.environ.get("KT_SCALE", 0.5))
        f.update(width=int(f["width"] * scale) // 2 * 2, height=int(f["height"] * scale) // 2 * 2,
                 samples=int(os.environ.get("KT_SAMPLES", 4)), step=int(os.environ.get("KT_STEP", 24)), shards=2)
    return f


def run(cmd, **kw):
    """Run a command, raise with readable output on failure."""
    print("+", " ".join(str(c) for c in cmd), flush=True)
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if r.returncode != 0:
        raise RuntimeError(f"Command failed ({r.returncode}): {' '.join(map(str, cmd))}\n{r.stderr[-3000:]}")
    return r


def read_json(p, default=None):
    p = Path(p)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def stable_seed(text):
    """Deterministic across processes (Python's hash() is randomised per run)."""
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utcnow():
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def find_font():
    """Path to a usable bold TTF font, or None."""
    for c in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
        if os.path.exists(c):
            return c
    try:
        out = subprocess.run(["fc-match", "-f", "%{file}", "sans:bold"], capture_output=True, text=True).stdout
        if out and os.path.exists(out):
            return out
    except Exception:
        pass
    return None
