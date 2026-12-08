"""Pipeline test for the LONG (16:9, sharded) format without Gemini.

Builds a long-style storyboard out of the built-in stories, runs voices -> music -> sfx -> subtitles ->
Blender shards -> segments -> concat -> validation in tiny-render mode. It proves the long path, the
3-character scenes and the shard/segment merge work. It is NOT a real 4-8 minute episode (that needs Gemini).

  KT_QUICK=1 KT_SCALE=0.375 KT_STEP=24 PIPER_PYTHON=... python tests/e2e_long_synthetic.py
"""
import copy
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("KT_QUICK", "1")
os.environ["UPLOAD_MODE"] = "dry"
from pipeline import assemble, metadata, music, run as R, sfx, subtitles, thumbnail, validate, voice  # noqa: E402
from pipeline import story  # noqa: E402
from pipeline.common import ROOT, fmt_cfg, load_cast, load_config, read_json, write_json  # noqa: E402

cfg, cast = load_config(), load_cast()
fmt = fmt_cfg(cfg, "long")
bank = read_json(ROOT / "pipeline" / "fallback_stories.json")
scenes = []
for s in bank[:3]:
    scenes += copy.deepcopy(s["scenes"])
scenes = scenes[:8]
# a 3-character scene to exercise the long layout
scenes[1]["present"] = ["bobo", "pip", "finn"]
sb = {"title": "Wonder Tots Test Adventure", "lesson": "Friends help each other.", "category": "adventure",
      "characters": ["bobo", "pip", "mimi", "finn"], "scenes": scenes, "youtube": {}}
relaxed = dict(fmt, lines=[30, 40], scenes=[6, 8])
sb = story.validate(sb, relaxed, cast)
sb["source"], sb["kind"] = "synthetic-test", "long"

W = R.WORK
if W.exists():
    shutil.rmtree(W)
W.mkdir()
tl = voice.build(cfg, sb, W, fmt["fps"])
write_json(W / "storyboard.json", sb)
music.build(tl["duration"], 5, W / "music.wav")
sfx.build(tl, W / "sfx.wav")
subtitles.build(cfg, sb, tl, W, fmt["width"], fmt["height"])
write_json(W / "episode.json", {"episode_id": "ep-test-long", "kind": "long", "title": sb["title"], "source": "synthetic",
                                "category": "adventure", "cast": ["bobo", "pip", "mimi", "finn"]})
n = fmt["shards"]
for i in range(n):
    R.cmd_render(cfg, "long", f"{i}/{n}")
R.cmd_thumb(cfg, "long")
assemble.build(cfg, fmt, tl, W)
thumbnail.build(cfg, sb, W)
meta = metadata.build(cfg, sb, tl, "long")
write_json(W / "metadata.json", meta)
problems = validate.check(W, dict(fmt, hard_seconds=[30, 600]), tl)     # length limit relaxed: this is a short test script
print("duration:", tl["duration"], "shards:", n, "segments:", sorted(p.name for p in (W / "segments").glob("*.mp4")))
print("PROBLEMS:", problems or "none")
sys.exit(1 if problems else 0)
