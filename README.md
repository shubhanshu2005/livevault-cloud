# LiveVault cloud recorder

Records watched Kick/YouTube channels on GitHub's free runners and uploads each
finished segment to the same Google Drive folder. Your laptop can be completely off.

## Static web link

The always-on web page is published with GitHub Pages from the `docs/` folder:

```text
https://shubhanshu2005.github.io/livevault-cloud/
```

Open that link on any device. It shows the channel watchlist and the Drive video library.
No local app, local server, or code rerun is needed.

After every GitHub run, `publish_site.py` refreshes `docs/library.json` and `docs/status.json`
from Google Drive and commits them back to the repo. GitHub Pages then serves the updated page.
Public Drive links are cached in `docs/links.json`, so only newly uploaded videos need a new
`rclone link` call.

## Phone control

The page has a **Control** section built for phone use:

- **Run a check now** opens the GitHub Actions workflow page. Tap `Run workflow`, then the blue `Run workflow` button.
- **Add or remove channels** opens `channels.json` on GitHub. Edit, commit, and the next run picks up the new list.
- **Open Drive folder** opens the LiveVault folder in Google Drive.

Viewing needs no login. Control actions need GitHub or Google login once on the phone. No API token is stored in the static site.

Add the page to the phone home screen:

- Android Chrome: menu → `Add to Home screen`.
- iPhone Safari: Share → `Add to Home Screen`.

## YouTube cookies for GitHub runner

GitHub’s datacenter IP is sometimes treated as a bot by YouTube. When that happens,
yt-dlp and streamlink report every YouTube channel as offline even while the channel is live
on a home connection.

The local laptop recorder is unaffected. For laptop-off recording of YouTube, add a Netscape
`cookies.txt` exported from a browser logged into YouTube:

1. Install a cookie export extension in Chrome/Firefox.
2. Log in to YouTube.
3. Export cookies as `cookies.txt`.
4. Add a repository secret named `YT_COOKIES` and paste the full file contents.

The workflow writes the secret to `/home/runner/youtube_cookies.txt`; cloud_run.py passes it to
yt-dlp and streamlink. The secret is hidden in GitHub Actions and never appears on the static site.

## Cost

- GitHub: free public repository with free Actions minutes, no card required.
- Google Drive: the existing free 15 GB tier.
- ffmpeg, yt-dlp, streamlink and rclone: free open-source tools.

If the repo is made private, GitHub Free allows 2,000 Actions minutes per month.
Keep it public for the highest ceiling; the Drive token stays in a hidden Actions secret.

## One-time setup

From this folder in PowerShell:

```powershell
.\setup.ps1
```

It will:

1. Log in to GitHub (`gh auth login`).
2. Create or update a public repo named `livevault-cloud`.
3. Push `cloud_run.py`, `channels.json` and the workflow.
4. Store the local rclone config as the hidden `RCLONE_CONF` Actions secret.
5. Enable the workflow and trigger the first run.

After that, the workflow runs every 30 minutes on GitHub's servers. No laptop process
needs to stay open.

## Edit the watchlist

Edit `channels.json`:

```json
[
  {"platform": "kick", "ident": "pb7live", "name": "pb7live"},
  {"platform": "youtube", "ident": "@MrBeast", "name": "@MrBeast"}
]
```

Commit and push:

```powershell
git add channels.json
git commit -m "Update channels"
git push
```

## How recording works

- Each run polls the channels.
- Kick uses direct ffmpeg HLS capture; YouTube uses streamlink, which muxes the separate
  YouTube video/audio HLS tracks into one MP4.
- Live channels are recorded for up to 50 minutes per segment (`SEGMENT_SECONDS`).
- Each segment is remuxed to fast-start MP4, uploaded to `gdrive:LiveVault`, then verified.
- If a stream lasts longer than 50 minutes, the next scheduled run creates the next numbered segment.
- Short streams still produce one segment.

Segment name shape:

```text
YYYYMMDD_channel_streamid_title_part01.mp4
```

## Manual trigger

In GitHub, open the repo → Actions → `LiveVault cloud recorder` → `Run workflow`.

Or:

```powershell
gh workflow run livevault-cloud.yml
```

## Verify

```powershell
& "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Rclone.Rclone_Microsoft.Winget.Source_8wekyb3d8bbwe\rclone-v1.76.0-windows-amd64\rclone.exe" ls gdrive:LiveVault
```

Workflow logs and ffmpeg logs are attached as seven-day artifacts on every run.

## Notes

- GitHub cron is approximate; runs can start a few minutes late.
- The runner has a 58-minute job cap; segments are 50 minutes to leave upload headroom.
- GitHub public-repo minutes are free but subject to GitHub's abuse limits.
- This records public streams only, same as the local LiveVault app.
