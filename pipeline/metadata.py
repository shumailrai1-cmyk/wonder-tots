"""Stage 7b: SEO-friendly title, description, hashtags, tags (and chapters for long videos)."""
import re

EDU = {"abc", "numbers", "colours"}
CATEGORY_WORDS = {
    "abc": ["ABC for kids", "learn the alphabet", "alphabet song for children"],
    "numbers": ["counting for kids", "learn numbers", "learn to count"],
    "colours": ["learn colors", "colours for kids", "colors for toddlers"],
    "mystery": ["kids mystery", "detective cartoon for kids"],
    "challenge": ["funny challenge for kids", "kids competition cartoon"],
    "adventure": ["adventure cartoon for kids"],
    "friendship": ["friendship story for kids", "kindness for kids"],
    "story": ["moral stories for kids", "bedtime story"],
}


def _ts(s):
    s = int(s)
    return f"{s // 60}:{s % 60:02d}"


def build(cfg, sb, timeline, kind):
    ch = cfg["channel"]
    yt = sb.get("youtube") or {}
    cat = sb.get("category", "story")
    short = kind == "short"
    suffix = " | " + ch["name"] + (" #Shorts" if short else "")
    if not short:
        suffix = f" | Kids Cartoon | {ch['name']}"
    title = sb["title"][: max(10, 100 - len(suffix))].rstrip() + suffix
    words = re.findall(r"[A-Za-z]+", sb["title"] + " " + sb.get("lesson", ""))
    extra_tags = [f"#{w.capitalize()}" for w in words if len(w) > 5][:2]
    hashtags = list(dict.fromkeys((["#Shorts"] if short else []) + ch["base_hashtags"] + extra_tags))[:5]
    cast = ", ".join(f"{c['name']} the {c['species']}" for c in sb["characters"])
    mins, secs = divmod(int(timeline["duration"]), 60)
    parts = [
        " ".join(hashtags[:3]),
        yt.get("description") or f"A gentle animated story for little ones. {sb.get('lesson', '')}",
        f"Lesson of the story: {sb.get('lesson', '')}".strip(),
        f"Starring: {cast}. Run time: {mins}:{secs:02d}. Subtitles included.",
    ]
    titled = [(s["start"], s["title"]) for s in timeline["scenes"] if s.get("title")]
    if not short and len(titled) >= 3:
        chap = ["Chapters:", "0:00 Intro"] + [f"{_ts(t)} {name}" for t, name in titled if t >= 10]
        if len(chap) >= 5:
            parts.append("\n".join(chap))
    parts += [
        f"Welcome to {ch['name']}! Original 3D cartoons for kids: funny animal friends, kindness, adventures "
        "and learning ABCs, numbers and colours. New videos regularly - subscribe so you never miss one!",
        "This is an original cartoon. Animation, music, sound effects and voices are computer-generated.",
        " ".join(hashtags),
    ]
    desc = "\n\n".join(parts)
    tags, total = [], 0
    pool = ch["base_tags"] + [str(x) for x in yt.get("tags", [])] + CATEGORY_WORDS.get(cat, []) + \
        [c["name"] for c in sb["characters"]] + [c["species"] for c in sb["characters"]]
    for t in pool:
        t = t.strip()
        if t and t.lower() not in (x.lower() for x in tags) and total + len(t) + 3 < 450:
            tags.append(t)
            total += len(t) + 3
    return {"title": title[:100], "description": desc[:4900], "tags": tags, "hashtags": hashtags,
            "category_id": "27" if cat in EDU else str(ch["category_id"]), "language": ch["language"], "kind": kind}
