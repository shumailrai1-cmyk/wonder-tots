# Wonder Tots World - automatic video factory (free tools only)

Channel: https://www.youtube.com/@LittleWonderWorld-v7b  (channel title "Wonder Tots World")

Every day GitHub checks if a new video is due (every 2 days). If yes, with nobody clicking anything:
story (Gemini free tier) -> voices (Piper) -> music + sound effects -> 3D scenes (Blender) -> subtitles ->
MP4 (FFmpeg) -> thumbnail + title/description/tags -> checks -> upload to YouTube as "Made for Kids".
It alternates **Short (9:16, ~30-45 s)** and **Long (16:9, 4-8 min)**. Cost: 0. No paid service anywhere.

Google Flow / Veo are NOT used: they run on paid credits and have no free automation access, which would break your free-only rule.

---------------------------------------------------------------------------------------------------

## SETUP - do this once (about 40 minutes). Order matters.

### 1. GitHub (free)
1. Go to github.com -> Sign up (free). Verify your email.
2. Top right "+" -> **New repository**. Name: `wonder-tots`. Choose **Public** (public = unlimited free Actions minutes; private only gives 2,000/month, not enough for video). Click **Create repository**.
3. Upload the project: unzip `kidstube-auto.zip`. On the new repo page click **uploading an existing file**, then drag the **contents** of the folder in (including the hidden `.github` folder - if your computer hides it, enable "show hidden files"). Click **Commit changes**.
   Check: the repo must show `.github/workflows/produce.yml`, `pipeline/`, `config.yaml`, `characters.yaml`, `docs/`.
4. Edit `docs/privacy.html` (pencil icon): replace `REPLACE_WITH_YOUR_EMAIL_ADDRESS` with your email. Commit.
5. Repo **Settings -> Pages** -> Source: "Deploy from a branch" -> Branch `main`, folder `/docs` -> Save. After ~1 minute you get a link like `https://YOURNAME.github.io/wonder-tots/` (used in step 3).
6. Repo **Settings -> Actions -> General -> Workflow permissions** -> choose **Read and write permissions** -> Save.

### 2. Gemini key (free, for new stories)
1. Open aistudio.google.com, sign in with the same Google account, click **Get API key -> Create API key**. No card needed.
2. Repo **Settings -> Secrets and variables -> Actions -> New repository secret**: Name `GEMINI_API_KEY`, paste the key, Add secret.
Without this key only the 5 built-in Shorts can be made (each once) and Long videos are impossible.

### 3. YouTube access (the part only you can do)
1. Open console.cloud.google.com with the Google account that owns the channel. Top bar project picker -> **New project** -> name `wonder-tots` -> Create.
2. Menu -> **APIs & Services -> Library** -> search **YouTube Data API v3** -> **Enable**.
3. Menu -> **Google Auth Platform** (older UI: "OAuth consent screen") -> Get started:
   App name `Wonder Tots Uploader`, your email, Audience **External**, your email as contact -> Create.
4. **Branding**: App home page = your Pages link from 1.5, Privacy policy = that link + `privacy.html`, Authorized domain = `github.io`, developer email = yours. Save.
5. **Data Access -> Add or remove scopes**: tick `.../auth/youtube.upload` and `.../auth/youtube.force-ssl` -> Update -> Save.
6. **Audience**: add your own email under Test users, then click **Publish app -> Confirm** so the status says **In production**.
   IMPORTANT: if the status stays "Testing", Google expires the login after 7 days and uploads stop. Google sometimes keeps the Publish button disabled until Branding is fully filled in (step 4). If it still will not publish, tell me exactly what the screen says - do not skip this step.
7. **Clients -> Create client** -> Application type **Desktop app** -> Create -> **Download JSON**. Rename it `client_secret.json` and keep it private.
8. On your computer (needs Python 3.11+): open a terminal in the unzipped folder and run
   `pip install google-auth-oauthlib` then `python tools/get_refresh_token.py`.
   A browser opens: sign in, **choose the Wonder Tots World channel** if Google asks, click Advanced -> "Go to Wonder Tots Uploader (unsafe)" (it is your own app), allow everything.
   The terminal prints 3 values.
9. Add them as repository secrets (same place as step 2): `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.
   Never paste these into a chat or email. Delete `client_secret.json` afterwards.

### 4. Check everything (no upload happens)
Repo **Actions -> Check setup -> Run workflow**. All lines must say PASS, especially
"YouTube login owns the expected channel: Wonder Tots World". This is the real proof the channel is linked.

### 5. First video (dry run, then private)
1. **Actions -> Produce and schedule a kids episode -> Run workflow**: kind `short`, mode `dry`. Wait. When green, open the run and download artifact `finished-episode`; watch `final.mp4`.
2. Run again with mode `private`: uploads as PRIVATE to your channel. Open YouTube Studio -> Content and check it (thumbnail, captions, "Made for kids").
3. Happy? Repo **Settings -> Secrets and variables -> Actions -> Variables tab -> New repository variable**: `UPLOAD_MODE` = `schedule`. From now on the daily check makes a video every 2 days and YouTube publishes it automatically at 12:00 UTC (17:00 Pakistan time).
   To pause everything: set `UPLOAD_MODE` to `private` or `dry`.

---------------------------------------------------------------------------------------------------

## Safety built in
- Upload is refused unless the Google login owns a channel titled exactly like `expected_channel_title` in config.yaml.
- Default mode is `private`; nothing goes public unless UPLOAD_MODE = schedule.
- Always sent as Made for Kids. Scripts pass a child-safety word filter.
- Repeats are blocked (episode id, file hash, title, and a check of the channel's latest uploads).
- Failed run? It records the error (`state/upload_log.jsonl`) and GitHub emails you. Fix it, then press **Re-run failed jobs**: it will not double-upload. After 3 failures in a row new runs stop until you start one manually.
- A weekly "Check setup" run warns you if the YouTube login has expired.

## Change things
- Characters (looks, voices, personality, catchphrases): `characters.yaml`. Same cast in every video.
- Quality / speed / schedule / categories: `config.yaml`.

## What I tested, and what I could not
See the final report in chat. Short version: everything up to the finished MP4 + thumbnail was run for real; Gemini, YouTube upload, GitHub Actions and your Google login could not be run from my side.

## Honest limits
- Render time on GitHub: Short ~15-25 min, Long ~30-60 min (parallel jobs). Not verified on GitHub's machines yet - first run will show real timings.
- Animation is simple stylised 3D (rounded animals), not Pixar. Quality is set by `samples`/resolution in config.yaml.
- YouTube's July 2026 policy update makes mass-produced, repetitive content ineligible for ad revenue. Posting works; earning is not guaranteed. Varied Gemini stories help.
- Google's docs and third-party reports disagree on whether API uploads from new projects are forced private. The private test upload (step 5.2) shows which is true for you.
- GitHub may pause scheduled workflows in public repos after 60 days with no activity; if "Actions" shows them disabled, click Enable.
- Check each Piper voice's license before relying on monetisation.
