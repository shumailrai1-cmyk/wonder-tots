"""Checks your one-time setup WITHOUT uploading anything. Safe to run any time.

  GitHub:  Actions tab -> "Check setup" -> Run workflow
  Local:   set the env vars, then  python tools/check_setup.py

Prints PASS / FAIL / SKIP per item. Secret values are never printed.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import upload  # noqa: E402
from pipeline.common import load_config  # noqa: E402

cfg = load_config()
results = []


def report(name, ok, detail=""):
    results.append(ok)
    tag = {True: "PASS", False: "FAIL", None: "SKIP"}[ok]
    print(f"[{tag}] {name}" + (f" - {detail}" if detail else ""))


# 1. secrets present (names only)
for name, needed in (("GEMINI_API_KEY", False), ("YT_CLIENT_ID", True), ("YT_CLIENT_SECRET", True), ("YT_REFRESH_TOKEN", True)):
    present = bool(os.environ.get(name, "").strip())
    report(f"secret {name} is set", True if present else (None if not needed else False),
           "" if present else ("optional: without it only the built-in Shorts can be made" if not needed else "add it under Settings > Secrets and variables > Actions"))

# 2. Gemini free-tier key works
key = os.environ.get("GEMINI_API_KEY", "").strip()
if key:
    model = cfg["story"]["gemini_model"]
    try:
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps({"contents": [{"parts": [{"text": "Reply with the single word OK."}]}]}).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": key})
        with urllib.request.urlopen(req, timeout=60) as r:
            ok = r.status == 200
        report(f"Gemini key works with model '{model}'", ok)
    except urllib.error.HTTPError as e:
        report(f"Gemini key works with model '{model}'", False,
               f"HTTP {e.code}. 400/403 = bad key; 404 = model name retired (edit story.gemini_model in config.yaml); 429 = free quota used up")
    except Exception as e:
        report("Gemini reachable", False, str(e)[:200])
else:
    report("Gemini key works", None, "no key set")

# 3. YouTube authorisation points at the right channel
if upload.have_credentials():
    ok, msg = upload.check_youtube(cfg)
    report("YouTube login owns the expected channel", ok, msg)
else:
    report("YouTube login owns the expected channel", False, "YouTube secrets missing")

print()
print("UPLOAD_MODE currently:", os.environ.get("UPLOAD_MODE") or cfg["upload"]["default_mode"],
      "(dry = build only, private = upload private, schedule = upload and auto-publish)")
sys.exit(0 if all(r in (True, None) for r in results) else 1)
