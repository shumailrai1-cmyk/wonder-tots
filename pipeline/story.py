"""Stage 1: write an original, child-safe episode as a storyboard JSON.

Primary: Gemini API free tier (free key from aistudio.google.com, no card).
Fallback (Shorts only): the hand-written stories in fallback_stories.json. Each is used once; when
they run out the run STOPS instead of uploading a repeat. Long videos need Gemini.
"""
import json
import os
import random
import re
import urllib.error
import urllib.request

from .common import ROOT, load_cast, read_json
from . import state

SETTINGS = {"meadow", "forest", "village", "beach"}
ACTIONS = {"none", "wave", "jump", "walk"}
EMOTIONS = {"happy", "sad", "surprised", "calm"}
PROPS = {"apple", "star", "ball", "balloon", "cupcake", "block"}

# Words that must never appear in a children's script. Crude on purpose: a false alarm only
# costs one regeneration, a miss costs a bad video.
BLOCKLIST = re.compile(
    r"\b(kill|killed|die|dies|died|dead|death|blood|bloody|gun|knife|weapon|shoot|stupid|idiot|dumb|"
    r"hate|ugly|fat|monster|ghost|demon|devil|hell|damn|scary|terrified|nightmare|drunk|beer|wine|"
    r"cigarette|smoke|kidnap|hurt|cry for help|alone in the dark)\b", re.I)

CATEGORY_GUIDE = {
    "story": "A funny animal story with a gentle lesson (kindness, sharing, honesty, patience, saying sorry).",
    "friendship": "A friendship story: two friends have a small disagreement or help each other and end happier.",
    "adventure": "A cheerful adventure: the friends go on a short trip and overcome a harmless obstacle together.",
    "mystery": "A gentle mystery: something silly goes missing (a lost hat, a vanished cookie) and the friends solve it. Nothing scary.",
    "challenge": "A funny challenge or friendly competition (a hopping race, a tower-building contest). Winning is less important than fun and fair play.",
    "abc": "Learn the ABCs: teach 4-6 letters, each with a word and an on-screen 'card' such as \"A a\" (set the line's card field). Include silly jokes.",
    "numbers": "Learn to count: count objects 1 to 5 or 1 to 10 using scene props (set props with a type and a count) and the card field showing the number.",
    "colours": "Learn colours: find coloured things; use props with different colours and card fields naming the colour.",
}

PROMPT = """You write scripts for WONDER TOTS WORLD, a gentle, funny 3D cartoon channel for children aged 3-8.
Write ONE brand-new, original episode as JSON only (no markdown, no commentary).

Format: {fmt_name} video. {fmt_note}
Episode type: {category}. {guide}

The recurring cast (use ONLY these ids, never invent characters):
{cast_text}

Rules:
- Warm, simple, positive, funny. Nothing scary, violent, rude or sad for long. No real people, brands, songs or characters from other shows.
- Give each character their own personality and, once or twice, their catchphrase.
- Short natural lines, at most 14 words each. About {lines} dialogue lines in total, split over {scenes} scenes. {extra}
- A narrator ("narrator") opens and closes the story. The last line states the lesson simply.
- Settings allowed: meadow, forest, village, beach. Emotions: happy, sad, surprised, calm. Actions: none, wave, jump, walk.
- Do not reuse these earlier titles: {history}

JSON schema:
{{
 "title": "short catchy title, max 60 chars",
 "lesson": "one sentence",
 "category": "{category}",
 "characters": ["ids of the cast members used, 2 to 4"],
 "scenes": [{{
    "title": "2-4 word scene title",
    "setting": "meadow|forest|village|beach",
    "present": ["ids on screen in this scene, at most {max_present}"],
    "props": [{{"type": "apple|star|ball|balloon|cupcake|block", "count": 1, "color": "#RRGGBB (optional)"}}],
    "lines": [{{"speaker": "narrator or a cast id", "text": "...", "emotion": "happy|sad|surprised|calm",
               "action": "none|wave|jump|walk", "card": "optional big on-screen text, max 12 chars, e.g. 'A a' or '3'"}}]
 }}],
 "youtube": {{"description": "2-3 sentence parent-friendly description", "tags": ["8 to 12 keywords"]}}
}}"""


def cast_text(cast):
    return "\n".join(f'- {k}: {v["name"]} the {v["species"]}. {v["personality"]} Catchphrase: "{v["catchphrase"]}"'
                     for k, v in cast["cast"].items())


def _gemini(prompt, model, key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0},
    }).encode()
    # key goes in a header, not the URL, so it can never leak into logs
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=180) as r:
        data = json.load(r)
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _clean(text):
    text = re.sub(r"[^\x20-\x7EÀ-ɏ]", "", str(text))      # drop emoji / odd symbols
    return re.sub(r"\s+", " ", text).strip()


def validate(sb, fmt, cast, history=()):
    """Raise ValueError if the storyboard is unusable; normalise small issues in place."""
    if not isinstance(sb, dict):
        raise ValueError("storyboard is not an object")
    cast_map = cast["cast"]
    raw_ids = [c["id"] if isinstance(c, dict) else c for c in (sb.get("characters") or [])]
    ids = []
    for i in raw_ids:
        i = re.sub(r"[^a-z0-9_]", "", str(i).lower())
        if i not in cast_map:
            raise ValueError(f"unknown character '{i}' (not in characters.yaml)")
        if i not in ids:
            ids.append(i)
    if not 1 <= len(ids) <= 4:
        raise ValueError("need 1-4 characters")

    scenes = sb.get("scenes") or []
    lo, hi = fmt["scenes"]
    if not lo - 1 <= len(scenes) <= hi + 2:
        raise ValueError(f"{len(scenes)} scenes, expected about {lo}-{hi}")
    total = 0
    for s in scenes:
        s["setting"] = s.get("setting") if s.get("setting") in SETTINGS else "meadow"
        s["title"] = _clean(s.get("title", ""))[:40]
        lines = s.get("lines") or []
        if not lines:
            raise ValueError("scene without lines")
        present = [p for p in (s.get("present") or []) if p in ids]
        for ln in lines:
            sp = str(ln.get("speaker", "")).lower()
            ln["speaker"] = sp
            if sp != "narrator" and sp not in ids:
                raise ValueError(f"unknown speaker {sp}")
            ln["text"] = _clean(ln.get("text", ""))
            if not ln["text"] or len(ln["text"].split()) > 26:
                raise ValueError("empty or overlong line")
            if BLOCKLIST.search(ln["text"]):
                raise ValueError(f"unsuitable word in line: {ln['text']}")
            ln["emotion"] = ln.get("emotion") if ln.get("emotion") in EMOTIONS else "calm"
            ln["action"] = ln.get("action") if ln.get("action") in ACTIONS else "none"
            card = _clean(ln.get("card") or "")[:12]
            if card:
                ln["card"] = card
            else:
                ln.pop("card", None)
            if sp != "narrator" and sp not in present:
                present.append(sp)
            total += 1
        if not present:
            present = [ids[0]]
        if len(present) > fmt["max_present"]:
            raise ValueError(f"{len(present)} characters in one scene, max {fmt['max_present']} for this format")
        s["present"] = present
        props = []
        for p in s.get("props") or []:
            if isinstance(p, dict) and p.get("type") in PROPS:
                cnt = max(1, min(10, int(p.get("count", 1))))
                col = p.get("color") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(p.get("color", ""))) else None
                props.append({"type": p["type"], "count": cnt, "color": col})
        s["props"] = props[:3]
    nlo, nhi = fmt["lines"]
    if not nlo * 0.6 <= total <= nhi * 1.5:
        raise ValueError(f"{total} lines, expected about {nlo}-{nhi}")

    sb["characters"] = []
    for i in ids:
        c = dict(cast_map[i])
        c["id"] = i
        sb["characters"].append(c)
    sb["title"] = _clean(sb.get("title") or "A Little Story")[:80]
    if BLOCKLIST.search(sb["title"]):
        raise ValueError("unsuitable title")
    if sb["title"].lower() in {h.lower() for h in history}:
        raise ValueError("title already used")
    sb["lesson"] = _clean(sb.get("lesson", ""))[:200]
    sb["category"] = sb.get("category") if sb.get("category") in CATEGORY_GUIDE else "story"
    sb.setdefault("youtube", {})
    return sb


class NoFreshStory(RuntimeError):
    pass


def _fallback(history, cast, fmt):
    bank = read_json(ROOT / "pipeline" / "fallback_stories.json", [])
    used = {h.lower() for h in history}
    fresh = [s for s in bank if s["title"].lower() not in used]
    if not fresh:
        raise NoFreshStory("All built-in stories were already used. Add a free GEMINI_API_KEY so new "
                           "stories can be written - the pipeline will not upload repeats.")
    return validate(random.choice(fresh), fmt, cast)


def pick_category(cfg):
    cats = cfg["story"]["categories"]
    return random.choices(list(cats), weights=list(cats.values()))[0]


def generate(cfg, kind, fmt, history_titles, forced_category=None):
    cast = load_cast()
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    sb = None
    if key:
        category = forced_category or pick_category(cfg)
        note = ("Vertical 9:16 Short of 20-45 seconds. Only two characters on screen at once. One tiny, funny, complete story."
                if kind == "short" else
                "Horizontal 16:9 episode of 4-8 minutes with a clear beginning, middle and end, running gags, and a funny twist.")
        prompt = PROMPT.format(
            fmt_name=kind, fmt_note=note, category=category, guide=CATEGORY_GUIDE[category],
            cast_text=cast_text(cast), lines=f"{fmt['lines'][0]}-{fmt['lines'][1]}",
            scenes=f"{fmt['scenes'][0]}-{fmt['scenes'][1]}", max_present=fmt["max_present"],
            extra="Each scene needs a short title." if kind == "long" else "",
            history="; ".join(history_titles[-30:]) or "none")
        for attempt in range(4):
            try:
                sb = validate(json.loads(_gemini(prompt, cfg["story"]["gemini_model"], key)), fmt, cast, history_titles)
                sb["source"] = "gemini"
                break
            except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError, TypeError) as e:
                print(f"[story] Gemini attempt {attempt + 1} failed: {type(e).__name__}: {str(e)[:200]}")
        if sb is None and kind == "long":
            raise NoFreshStory("Gemini could not produce a valid long script after 4 tries.")
    elif kind == "long":
        raise NoFreshStory("Long videos need GEMINI_API_KEY.")
    if sb is None:
        if kind != "short":
            raise NoFreshStory("fallback stories only exist for Shorts")
        print("[story] using a built-in fallback story")
        sb = _fallback(history_titles, cast, fmt)
        sb["source"] = "fallback"
    sb["kind"] = kind
    return sb


def history_titles():
    return [e["title"] for e in state.episodes() if e.get("title")]
