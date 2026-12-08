"""Stage 8: upload to YouTube (Data API v3, free quota) and schedule it.

Auth = OAuth refresh token kept in GitHub secrets (README, one-time setup).

Modes (UPLOAD_MODE env var, or config upload.default_mode):
  dry       build and validate only, upload nothing
  private   upload as PRIVATE, no publish time (safe test: only you can see it)
  schedule  upload as private with publishAt; YouTube itself turns it public at that time

Safety:
  * refuses to upload if the authorised Google login does not own a channel named
    channel.expected_channel_title (default "Wonder Tots World");
  * always declares the video "made for kids";
  * refuses repeats (same episode id, same file hash, or same title already on the channel).
"""
import datetime as dt
import json
import os
import random
import time

from .common import parse_ts, utcnow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]
MODES = ("dry", "private", "schedule")


class UploadError(RuntimeError):
    pass


def have_credentials():
    return all(os.environ.get(k, "").strip() for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))


def resolve_mode(cfg):
    mode = (os.environ.get("UPLOAD_MODE") or cfg["upload"]["default_mode"]).strip().lower()
    if mode not in MODES:
        raise UploadError(f"UPLOAD_MODE '{mode}' is not one of {MODES}")
    return mode


def next_slot(cfg, episodes):
    """Next publish time (UTC): after the last scheduled video + minimum gap, at the configured hour."""
    now = utcnow()
    base = now + dt.timedelta(hours=2)
    times = [parse_ts(e["publish_at"]) for e in episodes if e.get("publish_at") and e.get("video_id")]
    if times:
        base = max(base, max(times) + dt.timedelta(days=cfg["schedule"]["min_days_between_videos"]))
    slot = base.replace(hour=cfg["schedule"]["publish_hour_utc"], minute=0, second=0, microsecond=0)
    if slot < base:
        slot += dt.timedelta(days=1)
    return slot


def client():
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    if not have_credentials():
        raise UploadError("YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN are not all set")
    creds = Credentials(None, refresh_token=os.environ["YT_REFRESH_TOKEN"].strip(),
                        token_uri="https://oauth2.googleapis.com/token",
                        client_id=os.environ["YT_CLIENT_ID"].strip(), client_secret=os.environ["YT_CLIENT_SECRET"].strip(),
                        scopes=SCOPES)
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def explain(e):
    """Turn a Google API / auth exception into a plain-language message with the fix."""
    name = type(e).__name__
    text = str(e)
    if name == "RefreshError" or "invalid_grant" in text:
        return ("Google rejected the refresh token (invalid_grant). It was revoked or has expired - usually because "
                "the OAuth consent screen is still in 'Testing' mode (tokens last 7 days). Set it to 'In production', "
                "run tools/get_refresh_token.py again and replace the YT_REFRESH_TOKEN secret.")
    if name == "HttpError":
        try:
            err = json.loads(e.content.decode("utf-8"))["error"]
            reason = (err.get("errors") or [{}])[0].get("reason", "")
            msg = err.get("message", "")
        except Exception:
            reason, msg = "", text
        hints = {
            "quotaExceeded": "Daily YouTube API quota used up. It resets at midnight Pacific Time; the run can be retried tomorrow.",
            "uploadLimitExceeded": "YouTube's daily upload limit for this channel was reached. Retry later.",
            "youtubeSignupRequired": "The Google login has no YouTube channel. Authorise with the account that owns Wonder Tots World.",
            "forbidden": "Permission denied. Check that the YouTube Data API v3 is enabled and the right account was authorised.",
            "insufficientPermissions": "Missing OAuth scope. Run tools/get_refresh_token.py again and accept every permission.",
            "accessNotConfigured": "YouTube Data API v3 is not enabled in your Google Cloud project.",
            "invalidMetadata": "YouTube rejected the title/description/tags.",
        }
        return f"{hints.get(reason, 'YouTube API error')} [{reason}] {msg}".strip()
    return f"{name}: {text}"


def verify_channel(yt, expected):
    """Return (channel_id, title) of the channel this login owns; raise if it is not the expected one."""
    items = yt.channels().list(part="snippet,contentDetails", mine=True).execute().get("items", [])
    if not items:
        raise UploadError("This Google login has no YouTube channel. When Google asks which account/channel to use, "
                          "choose the Wonder Tots World channel (not your personal one).")
    titles = [i["snippet"]["title"] for i in items]
    for i in items:
        if i["snippet"]["title"].strip().lower() == expected.strip().lower():
            return i["id"], i["snippet"]["title"], i["contentDetails"]["relatedPlaylists"]["uploads"]
    raise UploadError(f"Authorised channel is {titles}, but config expects '{expected}'. Nothing was uploaded. "
                      "Re-run tools/get_refresh_token.py and pick the right channel, or fix expected_channel_title.")


def find_existing(yt, uploads_playlist, title):
    """Safety net against duplicates: is a video with this exact title already among the latest 50 uploads?"""
    items = yt.playlistItems().list(part="snippet", playlistId=uploads_playlist, maxResults=50).execute().get("items", [])
    for it in items:
        if it["snippet"]["title"].strip().lower() == title.strip().lower():
            return it["snippet"]["resourceId"]["videoId"]
    return None


def check_youtube(cfg):
    """For tools/check_setup.py. Returns (ok, message). Never uploads anything."""
    try:
        yt = client()
        cid, title, _ = verify_channel(yt, cfg["channel"]["expected_channel_title"])
        return True, f"Authorised channel: '{title}' ({cid})"
    except Exception as e:
        return False, e.args[0] if isinstance(e, UploadError) else explain(e)


def upload(cfg, meta, video, thumb, srt, slot, mode, on_inserted=None):
    """Upload and return {'video_id', 'publish_at', 'warnings'}. Raises UploadError / API errors."""
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    yt = client()
    _, _, uploads = verify_channel(yt, cfg["channel"]["expected_channel_title"])
    dup = find_existing(yt, uploads, meta["title"])
    if dup:
        return {"video_id": dup, "publish_at": None, "warnings": ["already on the channel; not uploaded again"], "duplicate": True}
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": bool(cfg["channel"]["made_for_kids"]),
              "embeddable": True, "publicStatsViewable": True}
    publish_at = None
    if mode == "schedule":
        publish_at = slot.strftime("%Y-%m-%dT%H:%M:%SZ")
        status["publishAt"] = publish_at
    body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                        "categoryId": str(meta["category_id"]), "defaultLanguage": meta["language"],
                        "defaultAudioLanguage": meta["language"]}, "status": status}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), chunksize=8 * 1024 * 1024, resumable=True,
                                                        mimetype="video/mp4"))
    resp, tries = None, 0
    while resp is None:
        try:
            st, resp = req.next_chunk()
            if st:
                print(f"[upload] {int(st.progress() * 100)}%", flush=True)
        except HttpError as e:
            if e.resp.status in (500, 502, 503, 504) and tries < 8:
                tries += 1
                time.sleep(min(60, 2 ** tries + random.random()))
                continue
            raise
    vid = resp["id"]
    if on_inserted:
        on_inserted(vid, publish_at)     # record immediately: a crash after this point must not cause a re-upload
    warnings = []
    try:  # custom thumbnails need a phone-verified channel; never fail the run over it
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
    except Exception as e:
        warnings.append(f"thumbnail not set: {explain(e)[:200]} (verify the channel at youtube.com/verify)")
    try:
        yt.captions().insert(
            part="snippet",
            body={"snippet": {"videoId": vid, "language": meta["language"], "name": "English", "isDraft": False}},
            media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
    except Exception as e:
        warnings.append(f"captions not added: {explain(e)[:200]}")
    return {"video_id": vid, "publish_at": publish_at, "warnings": warnings}
