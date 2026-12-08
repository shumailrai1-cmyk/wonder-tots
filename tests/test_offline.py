"""Offline checks (no network, no Blender):  python tests/test_offline.py"""
import copy
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import metadata, state, story, subtitles, upload  # noqa: E402
from pipeline.common import ROOT, load_cast, load_config, read_json, stable_seed  # noqa: E402

cfg, cast = load_config(), load_cast()
SHORT, LONG = cfg["formats"]["short"], cfg["formats"]["long"]
bank = read_json(ROOT / "pipeline" / "fallback_stories.json")
passed = 0


def ok(name):
    global passed
    passed += 1
    print(f"  ok  {name}")


def raises(fn, exc, name):
    try:
        fn()
    except exc:
        ok(name)
        return
    raise SystemExit(f"FAIL: {name}: no {exc.__name__} raised")


# ---- config and cast ------------------------------------------------------------------
assert cfg["channel"]["name"] == "Wonder Tots World" and cfg["channel"]["expected_channel_title"] == "Wonder Tots World"
assert cfg["channel"]["made_for_kids"] is True
ok("branding and made-for-kids flag")
assert set(cast["cast"]) >= {"bobo", "pip", "mimi", "finn"}
for k, c in cast["cast"].items():
    assert c["voice"]["model"] and c["color"].startswith("#") and c["accessory"]
voices = {(c["voice"]["model"], c["voice"]["pitch"]) for c in cast["cast"].values()}
assert len(voices) == len(cast["cast"]), "two characters share an identical voice"
ok("recurring cast has fixed looks and distinct voices")
assert stable_seed("abc") == stable_seed("abc") != stable_seed("abd")
ok("stable seeds")

# ---- stories ---------------------------------------------------------------------------
for s in bank:
    sb = story.validate(copy.deepcopy(s), SHORT, cast)
    assert all(c["color"] == cast["cast"][c["id"]]["color"] for c in sb["characters"])   # cast looks override story
ok(f"all {len(bank)} built-in stories validate and use the fixed cast")

bad = copy.deepcopy(bank[0]); bad["scenes"][0]["lines"][0]["speaker"] = "ghost"
raises(lambda: story.validate(bad, SHORT, cast), ValueError, "unknown speaker rejected")
bad = copy.deepcopy(bank[0]); bad["characters"] = ["bobo", "dragon"]
raises(lambda: story.validate(bad, SHORT, cast), ValueError, "character outside the cast rejected")
bad = copy.deepcopy(bank[0]); bad["scenes"][1]["lines"][1]["text"] = "The scary monster will kill them."
raises(lambda: story.validate(bad, SHORT, cast), ValueError, "unsuitable words rejected")
bad = copy.deepcopy(bank[0]); bad["scenes"][0]["present"] = ["bobo", "pip", "mimi"]
bad["characters"] = ["bobo", "pip", "mimi"]
raises(lambda: story.validate(bad, SHORT, cast), ValueError, "3 characters on screen rejected for 9:16 Shorts")
raises(lambda: story.validate(copy.deepcopy(bank[0]), SHORT, cast, history=[bank[0]["title"]]), ValueError, "repeat title rejected")

# no Gemini key: long videos impossible, shorts use unused fallbacks, exhausted fallbacks stop the run
os.environ.pop("GEMINI_API_KEY", None)
raises(lambda: story.generate(cfg, "long", LONG, []), story.NoFreshStory, "long video without Gemini key refused")
assert story.generate(cfg, "short", SHORT, [])["source"] == "fallback"
raises(lambda: story.generate(cfg, "short", SHORT, [s["title"] for s in bank]), story.NoFreshStory, "no repeats when fallbacks are used up")

# ---- subtitles -------------------------------------------------------------------------
assert subtitles._srt_ts(3725.5) == "01:02:05,500"
Lh, Lv = subtitles.layout(1280, 720), subtitles.layout(720, 1280)
assert Lv["vertical"] and Lv["max_chars"] < Lh["max_chars"] and Lv["mv"] > Lh["mv"]
assert all(len(r) <= Lv["max_chars"] for c in subtitles._chunks("word " * 40, Lv["max_chars"]) for r in c.split("\n"))
ok("subtitles: timestamps, aspect-aware wrapping, Shorts-safe bottom margin")

# ---- metadata --------------------------------------------------------------------------
tl = {"duration": 95.0, "scenes": [{"start": 3, "title": "A"}, {"start": 30, "title": "Berries"},
                                   {"start": 60, "title": "Sharing"}, {"start": 80, "title": "Home"}]}
sbm = story.validate(copy.deepcopy(bank[3]), SHORT, cast)
ms = metadata.build(cfg, sbm, tl, "short")
ml = metadata.build(cfg, sbm, tl, "long")
assert ms["title"].endswith("#Shorts") and "Wonder Tots World" in ms["title"] and "#Shorts" in ms["hashtags"]
assert "Wonder Tots World" in ml["title"] and "Chapters:" in ml["description"] and "0:00 Intro" in ml["description"]
for m in (ms, ml):
    assert len(m["title"]) <= 100 and len(m["description"]) < 5000 and sum(len(t) + 1 for t in m["tags"]) < 500
assert ms["category_id"] == "27"          # numbers lesson -> Education
ok("metadata: Shorts/long titles, hashtags, chapters, limits, category")

# ---- scheduling and state ---------------------------------------------------------------
slot = upload.next_slot(cfg, [])
assert slot > dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1) and slot.hour == cfg["schedule"]["publish_hour_utc"]
eps = [{"video_id": "x", "publish_at": slot.strftime("%Y-%m-%dT%H:%M:%SZ")}]
assert (upload.next_slot(cfg, eps) - slot).days >= cfg["schedule"]["min_days_between_videos"]
ok("scheduling: future, configured hour, spaced")

with tempfile.TemporaryDirectory() as d:
    state.EPISODES, state.LOG = Path(d) / "e.json", Path(d) / "l.jsonl"
    assert state.episodes() == []
    state.upsert({"episode_id": "a", "title": "T1", "status": "failed"})
    state.upsert({"episode_id": "b", "title": "T2", "status": "failed"})
    assert state.failures_in_a_row() == 2
    state.upsert({"episode_id": "a", "title": "T1", "status": "uploaded", "video_id": "v1"})
    assert state.get("a")["video_id"] == "v1" and len(state.episodes()) == 2    # upsert, not duplicate
    state.upsert({"episode_id": "c", "title": "T3", "status": "uploaded", "video_id": "v3"})
    assert state.failures_in_a_row() == 0
    state.log("a", "test", x=1)
    assert json.loads(state.LOG.read_text().splitlines()[0])["event"] == "test"
ok("state: upsert, retry-safe records, failure counter, log")

# ---- YouTube logic against a fake client (the real API needs your login) -----------------
class Exec:
    def __init__(self, v): self.v = v
    def execute(self): return self.v


class FakeYT:
    def __init__(self, channels, uploads): self.c, self.u = channels, uploads
    def channels(self): return SimpleNamespace(list=lambda **kw: Exec({"items": self.c}))
    def playlistItems(self): return SimpleNamespace(list=lambda **kw: Exec({"items": self.u}))


def chan(title): return {"id": "UC1", "snippet": {"title": title}, "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}


cid, title, pl = upload.verify_channel(FakeYT([chan("WONDER TOTS WORLD")], []), "Wonder Tots World")
assert (cid, pl) == ("UC1", "UU1")
raises(lambda: upload.verify_channel(FakeYT([chan("My Personal Channel")], []), "Wonder Tots World"), upload.UploadError, "wrong channel refused")
raises(lambda: upload.verify_channel(FakeYT([], []), "Wonder Tots World"), upload.UploadError, "login without a channel refused")
up = [{"snippet": {"title": "Pip Says Sorry | Wonder Tots World #Shorts", "resourceId": {"videoId": "vid9"}}}]
assert upload.find_existing(FakeYT([], up), "UU1", "pip says sorry | wonder tots world #shorts") == "vid9"
assert upload.find_existing(FakeYT([], up), "UU1", "Another title") is None
ok("YouTube: channel check, duplicate-on-channel guard")

RefreshError = type("RefreshError", (Exception,), {})
assert "Testing" in upload.explain(RefreshError("invalid_grant: Token has been expired or revoked."))
HttpError = type("HttpError", (Exception,), {})
he = HttpError("x"); he.content = json.dumps({"error": {"message": "m", "errors": [{"reason": "quotaExceeded"}]}}).encode()
assert "quota" in upload.explain(he).lower()
ok("YouTube: plain-language error explanations")

os.environ["UPLOAD_MODE"] = "banana"
raises(lambda: upload.resolve_mode(cfg), upload.UploadError, "invalid upload mode rejected")
os.environ.pop("UPLOAD_MODE")
assert upload.resolve_mode(cfg) == "private"
ok("default upload mode is private, never public")

# ---- regression: trimming silence must never cut a sentence at its first pause ---------------
import subprocess, wave, numpy as np  # noqa: E402
from pipeline import voice  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    raw, out = Path(d) / "raw.wav", Path(d) / "out.wav"
    sr, tone, gap = voice.SR, None, None
    t = np.arange(int(sr * 0.8)) / sr
    tone = 0.4 * np.sin(2 * np.pi * 220 * t)
    sig = np.concatenate([np.zeros(int(sr * 0.3)), tone, np.zeros(int(sr * 0.4)), tone, np.zeros(int(sr * 0.5))])
    voice.write_wav(raw, sig, sr)             # speech - pause(comma) - speech, with silent ends
    voice._shape(raw, 1.0, out)
    dur = len(voice.read_wav(out)[0]) / sr
    assert 1.95 <= dur <= 2.15, f"expected both phrases kept (~2.0 s), got {dur:.2f} s"
ok("silence trimming keeps speech after a mid-sentence pause")

print(f"\nall {passed} offline checks passed")
