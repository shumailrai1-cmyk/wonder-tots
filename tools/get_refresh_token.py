"""ONE-TIME helper: turn your Google OAuth client into a refresh token for the upload bot.

Run this on YOUR computer. Nothing is sent anywhere except to Google. Never paste its output into a chat.

1. Save the OAuth client file you downloaded from Google Cloud as  client_secret.json  next to this script
2. pip install google-auth-oauthlib
3. python tools/get_refresh_token.py
4. A browser opens. Sign in, CHOOSE THE WONDER TOTS WORLD CHANNEL when Google asks which channel/account,
   click Advanced > "Go to ... (unsafe)" if Google warns the app is unverified (it is your own app), allow access.
5. Copy the three printed values into GitHub: Settings > Secrets and variables > Actions > New repository secret.
"""
import json
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]

flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
info = json.load(open("client_secret.json"))
c = info.get("installed") or info.get("web")
if not creds.refresh_token:
    raise SystemExit("Google did not return a refresh token. Remove the app at "
                     "myaccount.google.com/permissions and run this again.")
print("\nAdd these three as GitHub Actions secrets (names exactly as shown):\n")
print("YT_CLIENT_ID     =", c["client_id"])
print("YT_CLIENT_SECRET =", c["client_secret"])
print("YT_REFRESH_TOKEN =", creds.refresh_token)
