"""Stage 5: subtitles from the timeline.

  subtitles.srt  dialogue captions (also uploaded to YouTube as a caption track)
  subtitles.ass  burned into the video: dialogue + title card + lesson cards + end card
Sizes adapt to the frame so 9:16 Shorts stay readable and clear of YouTube's bottom UI.
"""
import textwrap
from pathlib import Path


def layout(width, height):
    vertical = height > width
    fs = round(min(height * 0.055, width * 0.06))
    margin_lr = round(width * 0.05)
    margin_v = round(height * (0.20 if vertical else 0.055))   # Shorts UI covers the bottom ~18%
    max_chars = max(14, int((width - 2 * margin_lr) / (0.62 * fs)))
    return {"fs": fs, "ml": margin_lr, "mv": margin_v, "max_chars": max_chars, "vertical": vertical}


def _chunks(text, max_chars):
    rows = textwrap.wrap(text, max_chars) or [text]
    if len(rows) > 2:                      # re-wrap so every caption has two similar rows (no 0.3 s stragglers)
        n_chunks = -(-len(rows) // 2)
        rows = textwrap.wrap(text, max(10, -(-len(text) // (n_chunks * 2)) + 3)) or rows
    return ["\n".join(rows[i:i + 2]) for i in range(0, len(rows), 2)]


def _events(timeline, max_chars):
    ev = []
    for ln in timeline["lines"]:
        parts = _chunks(ln["text"], max_chars)
        weights = [len(p.replace("\n", " ")) for p in parts]
        span = ln["end"] - ln["start"]
        t = ln["start"]
        for p, w in zip(parts, weights):
            d = span * w / sum(weights)
            ev.append((t, t + d, p))
            t += d
    return ev


def _srt_ts(s):
    ms = int(round(s * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def _ass_ts(s):
    cs = int(round(s * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02}:{cs // 100 % 60:02}.{cs % 100:02}"


def _esc(t):
    return t.replace("\n", "\\N").replace("{", "(").replace("}", ")")


def build(cfg, sb, timeline, work, width, height):
    work = Path(work)
    L = layout(width, height)
    ev = _events(timeline, L["max_chars"])
    srt = "\n".join(f"{i}\n{_srt_ts(a)} --> {_srt_ts(b)}\n{t}\n" for i, (a, b, t) in enumerate(ev, 1))
    (work / "subtitles.srt").write_text(srt, encoding="utf-8")

    fs = L["fs"]
    out_w = max(2, fs // 10)
    big, huge = round(fs * 2.1), round(fs * 2.6)
    styles = (
        f"Style: Kids,DejaVu Sans,{fs},&H00FFFFFF,&H000000FF,&H00402010,&H80000000,-1,0,0,0,100,100,0,0,1,{out_w},1,2,{L['ml']},{L['ml']},{L['mv']},1\n"
        f"Style: Card,DejaVu Sans,{big},&H0050E6FF,&H000000FF,&H00502010,&H80000000,-1,0,0,0,100,100,0,0,1,{out_w * 2},2,8,{L['ml']},{L['ml']},{round(height * 0.07)},1\n"
        f"Style: Title,DejaVu Sans,{huge},&H0050E6FF,&H000000FF,&H00502010,&H80000000,-1,0,0,0,100,100,0,0,1,{out_w * 2},3,5,{L['ml']},{L['ml']},0,1\n"
        f"Style: Sub,DejaVu Sans,{round(fs * 1.25)},&H00FFFFFF,&H000000FF,&H00402010,&H80000000,-1,0,0,0,100,100,0,0,1,{out_w},2,2,{L['ml']},{L['ml']},{round(height * 0.22)},1\n")
    head = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {width}\nPlayResY: {height}\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
        "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
        f"MarginL,MarginR,MarginV,Encoding\n{styles}\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")

    rows = []

    base_size = {"Card": big, "Title": huge, "Sub": round(fs * 1.25)}
    usable = width - 2 * L["ml"]

    def add(a, b, style, text, fade=(250, 300)):
        longest = max(len(r) for r in text.split("\n"))
        size = min(base_size[style], int(usable / (0.75 * longest)))      # shrink so the widest row fits the frame
        rows.append(f"Dialogue: 1,{_ass_ts(a)},{_ass_ts(b)},{style},,0,0,0,,"
                    f"{{\\fad({fade[0]},{fade[1]})\\fs{size}}}{_esc(text)}\n")

    # title card (brand + episode title), shown during the lead-in
    name_rows = textwrap.wrap(cfg["channel"]["name"].upper(), 12)
    title_rows = textwrap.wrap(sb["title"], max(10, int(L["max_chars"] * 0.8)))
    lead = timeline["lead_in"]
    add(0.15, lead - 0.15, "Title", "\n".join(name_rows), (400, 400))
    add(0.45, lead - 0.15, "Sub", "\n".join(title_rows), (500, 400))
    # lesson cards (letters, numbers, colours): top of the frame while the line is spoken
    for ln in timeline["lines"]:
        if ln.get("card"):
            add(ln["start"], ln["end"] + 0.8, "Card", ln["card"], (150, 250))
    # end card
    add(timeline["outro_start"], timeline["duration"] - 0.3, "Title",
        "Thanks for watching!\nSubscribe to\n" + cfg["channel"]["name"], (300, 400))
    body = "".join(f"Dialogue: 0,{_ass_ts(a)},{_ass_ts(b)},Kids,,0,0,0,,{_esc(t)}\n" for a, b, t in ev)
    (work / "subtitles.ass").write_text(head + body + "".join(rows), encoding="utf-8")
    return work / "subtitles.srt", work / "subtitles.ass"
