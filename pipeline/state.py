"""Persistent record of episodes (prevents duplicates, drives scheduling) and an append-only upload log.

Files live in state/ and are committed back to the repository by the workflow.
  state/episodes.json    one record per episode (status, video id, hashes, errors)
  state/upload_log.jsonl one JSON line per event, for debugging
"""
import json

from .common import ROOT, read_json, write_json, utcnow

EPISODES = ROOT / "state" / "episodes.json"
LOG = ROOT / "state" / "upload_log.jsonl"


def episodes():
    return read_json(EPISODES, [])


def get(episode_id):
    return next((e for e in episodes() if e["episode_id"] == episode_id), None)


def upsert(rec):
    eps = episodes()
    for i, e in enumerate(eps):
        if e["episode_id"] == rec["episode_id"]:
            eps[i] = {**e, **rec}
            break
    else:
        eps.append(rec)
    write_json(EPISODES, eps)


def uploaded():
    return [e for e in episodes() if e.get("video_id")]


def failures_in_a_row():
    n = 0
    for e in reversed(episodes()):
        if e.get("video_id"):
            break
        if e.get("status") == "failed":
            n += 1
    return n


def log(episode_id, event, **detail):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    line = {"ts": utcnow().isoformat(timespec="seconds"), "episode": episode_id, "event": event, **detail}
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")
    print(f"[log] {event} {detail if detail else ''}", flush=True)
