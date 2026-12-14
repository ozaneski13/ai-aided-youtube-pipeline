# YouTube setup

Nothing is uploaded until you do this. Without the OAuth client file the uploader only does a dry run and prints the
requests it would send. **Never commit `secrets/`** (it is in `.gitignore`).

1. **Channel.** Create the channel (a brand channel on your Google account works) and verify it by phone in YouTube
   Studio: custom covers and videos longer than 15 minutes (the weekly compilation is about 50 minutes) need it.
2. **Google Cloud project.** In the [Google Cloud Console](https://console.cloud.google.com/) create a project and
   enable **YouTube Data API v3** (and **YouTube Analytics API** if you want the analytics section).
3. **OAuth consent screen.** User type External. **Publish the app "In production".** A project left in "Testing"
   issues tokens that stop working after 7 days, and your morning uploads would quietly stop.
4. **OAuth client.** Create an OAuth client ID of type **Desktop app**, download its JSON and save it as
   `secrets/youtube/client_secret.json`. One project and one client serve all your channels.
5. **Sign in once per channel:**
   ```bash
   .venv-comfy/Scripts/python.exe scripts/youtube_auth.py main              # uploads (scope youtube.force-ssl)
   .venv-comfy/Scripts/python.exe scripts/youtube_auth.py main --analytics  # optional, read-only analytics
   ```
   `main` is the channel's `key` in the series file. Open the printed link, pick the account and the channel, allow.
   The tokens go to `secrets/youtube/token_main.json` (and `token_main_analytics.json`). The uploader refreshes
   them by itself and never prints them.
6. **Channel and playlist ids.** Create a season playlist in YouTube Studio. Then put your channel id (`UC...`)
   and playlist id (`PL...`) into `series/<slug>/series.json` under `youtube.channels.<lang>`, replacing
   `YOUR_CHANNEL_ID` and `YOUR_PLAYLIST_ID`. A placeholder counts as not set. Without a channel id there is no real
   upload; without a playlist id videos are simply not added to a playlist.
7. **First test:** `.venv-comfy/Scripts/python.exe scripts/upload.py vows s01e01 --dry-run`, then without
   `--dry-run`. The video stays private until its publish slot.

The secrets folder can be moved with the `AIDIZI_SECRETS` environment variable (used by the tests).

## Quota

From the API docs, December 2026; details in `research/youtube_api_2026-12-06.md`:

- A project gets 10,000 units a day plus a separate bucket of 100 uploads a day, shared by every channel it serves,
  reset at midnight Pacific time.
- One episode costs 1 upload and about 150 to 160 units (upload, cover 50, playlist 50, updating the previous
  episode's link 50, a few status reads), so three episodes a day use about 450 units per channel.
- A weekly compilation costs about 220 units.
- The uploader logs every call to `runs/_youtube/quota/<Pacific date>.jsonl` and stops before a day's quota would run
  out.
- Separately, YouTube caps uploads per *channel* per day: a new channel was refused (`uploadLimitExceeded`) after 10
  uploads in one day. The uploader defers to the next run when that happens.

Rules about AI disclosure and monetization: [licenses-and-policy.md](licenses-and-policy.md).
