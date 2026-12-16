# Daily Motivational Reel Bot

Once a day this posts a new 1-minute motivational Reel to your Facebook Page, with no manual steps:

1. **Footage:** silent hiking, running or workout clips from Pexels (free and cleared for reuse)
2. **Script:** Claude writes a 140–150 word voiceover (about 60 seconds) plus a Facebook caption with hashtags
3. **Voice:** ElevenLabs reads the script and returns word timings for the captions
4. **Edit (the CapCut step, done with FFmpeg):**
   - clips cropped to 9:16
   - voiceover, plus background music at **-12 dB**
   - captions burned in, 3 words at a time, with no motion blur
   - exported as a **1440×2560 (2K) MP4**
5. **Post:** published as a Reel on your Facebook Page. The caption credits the Pexels videographers.

Each run also saves the MP4 and its script for 14 days. To find them, open the run in the **Actions** tab and look under *Artifacts*.

---

## One-time setup (about 30 minutes)

### 1. Get the API keys

| Secret name | Where to get it |
|---|---|
| `PEXELS_API_KEY` | pexels.com/api (free) |
| `ANTHROPIC_API_KEY` | console.anthropic.com → API Keys (pay-as-you-go, a few cents per script) |
| `ELEVENLABS_API_KEY` | elevenlabs.io → Profile → API Keys. 30 videos/month needs about 30k characters, so the Starter plan or higher |
| `FB_PAGE_ID` | Your Page → About → Page transparency → Page ID |
| `FB_PAGE_ACCESS_TOKEN` | See step 2 |

### 2. Facebook Page token

1. Go to developers.facebook.com, choose **Create App**, then **Other** → **Business**.
2. Open **Tools → Graph API Explorer** and select your app.
3. Add these permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`. Click **Generate Access Token** and approve your Page.
4. Open **Access Token Debugger**, paste the token, and click **Extend Access Token**. This gives you a 60-day user token.
5. Back in the Explorer, run `me/accounts` with that long-lived token. The `access_token` shown next to your Page is a **Page token that does not expire**. Use that one.

Your app can stay in Development mode, because it only posts to a Page you manage.

### 3. Put the project on GitHub

1. Create a **private** repository on GitHub and upload this folder.
2. Add 3–10 royalty-free tracks to `music/`. See the note in that folder.
3. Go to **Settings → Secrets and variables → Actions → New repository secret** and add the five secrets above.
4. Optional: under **Variables**, add `ELEVENLABS_VOICE_ID` to use a different voice. Copy the ID from the voice's menu in ElevenLabs. The default is "Adam", a deep male voice.

### 4. Do a test run

Go to **Actions → Daily motivational Reel → Run workflow** and set *Post to Facebook* to **false**. Download the MP4 from the run's Artifacts and watch it. When you're happy with it, either run it again with **true** or wait for the daily schedule.

---

## Changing things

| To change | Edit |
|---|---|
| Posting time | `cron` in `.github/workflows/daily-motivation.yml`. Times are UTC: Manila time minus 8 hours |
| Topics and footage searches | `THEMES` near the top of `make_video.py` |
| Music level | `MUSIC_DB` in the workflow (`-7` = -7 dB) |
| Caption size and position | the `Style: Cap,...` line in `write_captions` (font size `118`; `820` = distance from the bottom) |
| Script tone and length | the prompt in `write_script` |
| Two posts a day | add a second `- cron:` line |

## Notes

- Facebook allows 30 API-published Reels per Page in any 24-hour window, so there's plenty of room.
- Only use music you have the rights to. Facebook mutes or blocks Reels that contain copyrighted songs.
- Running locally on Windows or Mac: install Python and FFmpeg, set the same environment variables, then run `pip install -r requirements.txt` and `python make_video.py`.
