"""Orchestrator.

  python -m pipeline.run plan                 # decide: run now? short or long? how many shards?
  python -m pipeline.run prep                 # story, voices, music, sfx, subtitles, timeline
  python -m pipeline.run render --shard 0/4   # Blender frames for one shard -> video segment
  python -m pipeline.run thumb                # Blender hero still for the thumbnail
  python -m pipeline.run finish               # MP4, thumbnail, metadata, validation, upload, state
  python -m pipeline.run all                  # everything on one machine (slow)

Env: KIND=short|long|auto  GEMINI_API_KEY  YT_CLIENT_ID YT_CLIENT_SECRET YT_REFRESH_TOKEN
     UPLOAD_MODE=dry|private|schedule   FORCE=1 (ignore the 2-day gate)   EPISODE_ID
     KT_QUICK=1 (tiny low-quality render, pipeline testing only)   TTS_BACKEND=fake (testing only)
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys

from . import assemble, metadata, music, sfx, state, story, subtitles, thumbnail, upload, validate, voice
from .common import (ROOT, fmt_cfg, load_config, parse_ts, read_json, run, sha256_file, stable_seed,
                     utcnow, write_json)

WORK = ROOT / "work"


def out(key, value):
    line = f"{key}={value}"
    print(line)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(line + "\n")


# ------------------------------------------------------------------ plan
def cmd_plan(cfg):
    force = bool(os.environ.get("FORCE"))
    eps = state.episodes()
    if state.failures_in_a_row() >= 3 and not force:
        print("STOP: the last 3 runs failed in a row. Read state/upload_log.jsonl and the failed run's logs, fix the "
              "cause, then start 'Produce and schedule a kids episode' manually (Run workflow).", file=sys.stderr)
        sys.exit(1)
    go = True
    ups = state.uploaded()
    if not force and ups:
        last = max(parse_ts(e["created"]) for e in ups)
        need = dt.timedelta(days=cfg["schedule"]["min_days_between_videos"]) - dt.timedelta(hours=8)
        if utcnow() - last < need:
            go = False
            print(f"Skipping: last video made {last:%Y-%m-%d %H:%M} UTC, next one is not due yet.")
    kind = (os.environ.get("KIND") or "auto").lower()
    if kind not in ("short", "long"):
        rot = cfg["rotation"]
        kind = rot[len(ups) % len(rot)]
    if kind == "long" and not os.environ.get("GEMINI_API_KEY", "").strip():
        print("No GEMINI_API_KEY: long videos need it, making a Short instead.")
        kind = "short"
    n = fmt_cfg(cfg, kind)["shards"]
    out("go", str(go).lower())
    out("kind", kind)
    out("n", n)
    out("shards", json.dumps(list(range(n))))


# ------------------------------------------------------------------ prep
def cmd_prep(cfg, kind):
    fmt = fmt_cfg(cfg, kind)
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir()
    # stable across "Re-run failed jobs" (same GitHub run id), which is what makes retries safe
    eid = os.environ.get("EPISODE_ID") or f"ep-{utcnow():%Y%m%d}-{os.environ.get('GITHUB_RUN_ID') or utcnow().strftime('%H%M%S')}"
    history = story.history_titles()
    sb = tl = None
    for attempt in range(4):
        sb = story.generate(cfg, kind, fmt, history)
        if (WORK / "lines").exists():
            shutil.rmtree(WORK / "lines")
        tl = voice.build(cfg, sb, WORK, fmt["fps"])
        hard_lo, hard_hi = fmt["hard_seconds"]
        tgt_lo, tgt_hi = fmt["target_seconds"]
        d = tl["duration"]
        if sb["source"] == "gemini" and attempt < 3:
            good = tgt_lo <= d <= tgt_hi          # ask again until the length is on target
        else:
            good = hard_lo <= d <= hard_hi        # last try / built-in story: accept anything within hard limits
        if good:
            break
        print(f"[prep] '{sb['title']}' is {d:.0f}s, wanted {tgt_lo}-{tgt_hi}s (hard {hard_lo}-{hard_hi}s)")
        if sb["source"] == "fallback":
            raise RuntimeError(f"built-in story '{sb['title']}' has a bad length")
        history = history + [sb["title"]]
    else:
        raise RuntimeError("could not produce a script of an acceptable length in 4 tries")
    write_json(WORK / "storyboard.json", sb)
    music.build(tl["duration"], stable_seed(sb["title"]), WORK / "music.wav")
    sfx.build(tl, WORK / "sfx.wav")
    subtitles.build(cfg, sb, tl, WORK, fmt["width"], fmt["height"])
    write_json(WORK / "episode.json", {"episode_id": eid, "kind": kind, "title": sb["title"],
                                       "source": sb["source"], "category": sb.get("category"),
                                       "cast": [c["id"] for c in sb["characters"]]})
    lo, hi = fmt["target_seconds"]
    note = "" if lo <= tl["duration"] <= hi else f" (outside the {lo}-{hi}s target but within limits)"
    print(f"[prep] {eid}: '{sb['title']}' ({sb['source']}, {kind}) {tl['duration']:.0f}s{note}, "
          f"{tl['total_frames']} frames, voices={tl['tts_backend']}")


# ------------------------------------------------------------------ render
def blender(fmt, extra):
    run([sys.executable, ROOT / "pipeline" / "animate_blender.py", "--", WORK / "timeline.json", WORK / "frames",
         "--width", fmt["width"], "--height", fmt["height"], "--samples", fmt["samples"], "--step", fmt["step"], *extra])


def cmd_render(cfg, kind, shard):
    fmt = fmt_cfg(cfg, kind)
    i, n = (int(v) for v in shard.split("/"))
    frames = WORK / "frames"
    if frames.exists():
        shutil.rmtree(frames)
    blender(fmt, ["--shard", shard])
    assemble.encode_segment(cfg, fmt, WORK, i)


def cmd_thumb(cfg, kind):
    blender(fmt_cfg(cfg, kind), ["--thumb", WORK / "thumb_base.png"])


# ------------------------------------------------------------------ finish
def cmd_finish(cfg, kind):
    fmt = fmt_cfg(cfg, kind)
    ep = read_json(WORK / "episode.json")
    sb, tl = read_json(WORK / "storyboard.json"), read_json(WORK / "timeline.json")
    eid = ep["episode_id"]
    mode = upload.resolve_mode(cfg)
    record = mode != "dry"
    base = {"episode_id": eid, "kind": kind, "title": sb["title"], "category": sb.get("category"),
            "cast": ep["cast"], "source": sb["source"], "created": utcnow().isoformat(timespec="seconds")}
    try:
        if record and (state.get(eid) or {}).get("video_id"):
            state.log(eid, "skip", reason="episode already uploaded (safe retry)")
            return
        video = assemble.build(cfg, fmt, tl, WORK)
        thumb = thumbnail.build(cfg, sb, WORK)
        meta = metadata.build(cfg, sb, tl, kind)
        write_json(WORK / "metadata.json", meta)
        problems = validate.check(WORK, fmt, tl)
        if problems:
            raise RuntimeError("validation failed: " + "; ".join(problems))
        state.log(eid, "validated", video=str(video.name), seconds=tl["duration"], mode=mode)
        if mode == "dry":
            print(f"[finish] DRY RUN - validated, nothing uploaded. Video: {video}")
            return
        sha = sha256_file(video)
        for e in state.uploaded():
            if e.get("sha256") == sha or e["title"].lower() == sb["title"].lower():
                state.log(eid, "skip", reason=f"duplicate of {e['episode_id']}")
                return
        slot = upload.next_slot(cfg, state.episodes())
        state.log(eid, "upload_start", mode=mode, publish_at=slot.isoformat() if mode == "schedule" else None)

        def inserted(vid, publish_at):
            state.upsert({**base, "status": "uploaded", "video_id": vid, "publish_at": publish_at, "mode": mode,
                          "sha256": sha, "meta_title": meta["title"]})
            state.log(eid, "video_inserted", video_id=vid)

        res = upload.upload(cfg, meta, video, thumb, WORK / "subtitles.srt", slot, mode, inserted)
        if res.get("duplicate"):
            state.log(eid, "skip", reason="same title already on the channel", video_id=res["video_id"])
            return
        state.upsert({**base, "status": "uploaded", "video_id": res["video_id"], "publish_at": res["publish_at"],
                      "mode": mode, "sha256": sha, "meta_title": meta["title"], "warnings": res["warnings"]})
        state.log(eid, "upload_done", video_id=res["video_id"], mode=mode, warnings=res["warnings"])
    except Exception as e:
        msg = e.args[0] if isinstance(e, (upload.UploadError, RuntimeError)) and e.args else upload.explain(e)
        if record and not (state.get(eid) or {}).get("video_id"):
            state.upsert({**base, "status": "failed", "error": str(msg)[:600]})
        state.log(eid, "failed", error=str(msg)[:600])
        print(f"[finish] FAILED: {msg}", file=sys.stderr)
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["plan", "prep", "render", "thumb", "finish", "all"])
    ap.add_argument("--kind", default=os.environ.get("KIND_RESOLVED") or os.environ.get("KIND") or "short")
    ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    cfg = load_config()
    kind = a.kind if a.kind in ("short", "long") else "short"
    if a.command == "plan":
        cmd_plan(cfg)
    elif a.command == "prep":
        cmd_prep(cfg, kind)
    elif a.command == "render":
        cmd_render(cfg, kind, a.shard)
    elif a.command == "thumb":
        cmd_thumb(cfg, kind)
    elif a.command == "finish":
        cmd_finish(cfg, kind)
    else:
        cmd_prep(cfg, kind)
        n = fmt_cfg(cfg, kind)["shards"]
        for i in range(n):
            cmd_render(cfg, kind, f"{i}/{n}")
        cmd_thumb(cfg, kind)
        cmd_finish(cfg, kind)


if __name__ == "__main__":
    main()
