#!/usr/bin/env python3
"""
Daily 1-minute motivational Reel generator.

Pipeline
  1. Footage  - silent hiking / workout clips from the Pixabay video API (free, cleared for reuse)
  2. Script   - ~60-second motivational script written by Claude (Anthropic API)
  3. Voice    - voiceover from ElevenLabs, with word timings for captions
  4. Edit     - FFmpeg: clips cut to 9:16, voiceover, background music at -7 dB,
                burned-in captions, no motion blur, 1440x2560 (2K) MP4
  5. Post     - published as a Reel on your Facebook Page (Graph API)

Required environment variables (put them in GitHub Secrets):
  PIXABAY_API_KEY (or PEXELS_API_KEY), ANTHROPIC_API_KEY, ELEVENLABS_API_KEY,
  FB_PAGE_ID, FB_PAGE_ACCESS_TOKEN
Optional:
  ELEVENLABS_VOICE_ID   (default: "Adam", a premade ElevenLabs voice)
  ELEVENLABS_MODEL      (default: eleven_multilingual_v2)
  CLAUDE_MODEL          (default: claude-sonnet-5-5)
  MUSIC_DB              (default: -7)  music level, more negative = quieter
  VOICE_LUFS            (default: -13) narrator loudness, closer to 0 = louder (max about -9)
  POST_TO_FACEBOOK      ("true" / "false", default true)
  CAPTION_FONT          (default: Montserrat)
"""

import base64
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
WORK = OUT / "work"
MUSIC_DIR = ROOT / "music"

W, H, FPS = 1440, 2560, 30          # 2K vertical
MAX_CLIP_SECONDS = 9                # each stock clip is used for up to this long
VOICE_DELAY = 0.5                   # seconds of footage before the voice starts
TAIL = 1.5                          # seconds after the voice ends

# Footage searches paired with the theme the script should speak to
THEMES = [
    ("mountain hiking trail", "keep climbing when the path gets steep"),
    ("hiker summit", "the view is earned, not given"),
    ("trail running", "consistency beats motivation"),
    ("early morning run", "winning the morning before the world wakes up"),
    ("gym workout", "discipline when nobody is watching"),
    ("boxing training", "getting back up after life hits you"),
    ("push ups", "small daily reps build a different life"),
    ("cycling mountain road", "the pain of the climb is temporary"),
    ("forest walk", "slow progress is still progress"),
    ("swimming training", "staying calm and pushing through pressure"),
]


def env(name, default=None, required=False):
    val = os.environ.get(name) or default      # empty values count as unset
    if required and not val:
        sys.exit(f"Missing required environment variable: {name}")
    return val


def run(cmd):
    print("$", " ".join(str(c) for c in cmd[:6]), "...")
    subprocess.run(cmd, check=True)


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True).stdout
    return float(out.strip())


# --------------------------------------------------------------------------- 1. footage
def download(url, dest):
    with requests.get(url, stream=True, timeout=180) as resp:
        resp.raise_for_status()
        with open(dest, "wb") as fh:
            for chunk in resp.iter_content(1 << 20):
                fh.write(chunk)


def search_pixabay(query):
    """Return [(id, url, width, height, author)] from the Pixabay video API."""
    key = env("PIXABAY_API_KEY", required=True)
    r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
        "key": key, "q": query, "video_type": "film", "safesearch": "true",
        "per_page": 80})
    r.raise_for_status()
    out = []
    for h in r.json().get("hits", []):
        if h.get("duration", 0) < 5:
            continue
        v = h["videos"]
        pick = v["large"] if v.get("large", {}).get("url") else v["medium"]
        if pick.get("url"):
            out.append((h["id"], pick["url"], pick["width"], pick["height"], h.get("user", "")))
    # vertical clips first (they need no heavy crop), shuffled within each group
    vertical = [c for c in out if c[3] > c[2]]
    horizontal = [c for c in out if c[3] <= c[2]]
    random.shuffle(vertical)
    random.shuffle(horizontal)
    return vertical + horizontal


def search_pexels(query):
    key = env("PEXELS_API_KEY", required=True)
    r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key},
                     params={"query": query, "orientation": "portrait", "per_page": 40,
                             "page": random.randint(1, 3)}, timeout=30)
    r.raise_for_status()
    out = []
    for v in r.json().get("videos", []):
        files = [f for f in v["video_files"] if f.get("file_type") == "video/mp4"
                 and f.get("height") and f["height"] >= f.get("width", 0)]
        if v.get("duration", 0) < 5 or not files:
            continue
        big = [f for f in files if f["height"] >= H]
        f = min(big, key=lambda f: f["height"]) if big else max(files, key=lambda f: f["height"])
        out.append((v["id"], f["link"], f["width"], f["height"], v["user"]["name"]))
    random.shuffle(out)
    return out


def fetch_clips(query, seconds_needed):
    if env("PIXABAY_API_KEY"):
        source, found = "Pixabay", search_pixabay(query)
    else:
        source, found = "Pexels", search_pexels(query)
    if not found:
        sys.exit(f"No {source} videos found for '{query}'")

    clips, total, credits = [], 0.0, []
    for vid, url, w, h, author in found:
        dest = WORK / f"clip_{vid}.mp4"
        print(f"Downloading {source} video {vid} ({w}x{h})")
        download(url, dest)
        use = min(probe_duration(dest), MAX_CLIP_SECONDS)
        clips.append((dest, use))
        if author:
            credits.append(author)
        total += use
        if total >= seconds_needed:
            break
    i = 0
    while total < seconds_needed:          # not enough footage: reuse clips
        clips.append(clips[i])
        total += clips[i][1]
        i += 1
    return clips, sorted(set(credits)), source


# --------------------------------------------------------------------------- 2. script
def write_script(theme):
    key = env("ANTHROPIC_API_KEY", required=True)
    prompt = f"""Write a motivational voiceover for a 60-second vertical video
showing silent hiking / workout footage. Theme: "{theme}".

Language and style: TAGLISH, conyo style. This is for a Filipino Facebook audience.
- Mix English and Filipino naturally in the same sentences, the way a conyo
  Manila speaker talks. Example feel (do not copy): "Grabe, it's so hard na,
  di ba? But wait lang. Make kaya mo 'to. Like, seryoso."
- Use conyo markers naturally, not in every line: "like", "so", "super",
  "make + verb", "na", "pa", "lang", "talaga", "di ba", "grabe", "kaya mo 'yan".
- Still motivating and sincere, not a parody. Warm, a bit playful, confident.
- Spell Filipino words the normal way so a text-to-speech voice reads them clearly.

Rules:
- 130 to 145 words, talking to "you" / "ikaw".
- Write it to be READ ALOUD smoothly: mostly flowing sentences of 8 to 16 words,
  joined with commas and "and / pero / kasi / so". Avoid strings of one- or
  two-word sentences (no "Seryoso. Promise. Kaya mo.") and no ellipses or dashes,
  because they make the voice stop and start.
- Strong first line that hooks in 3 seconds. End with a line the viewer remembers.
- No quotes from real people, no names, no hashtags, no emojis, no stage directions.
- Original wording, not cliches strung together.

Also write a Facebook caption in the same Taglish conyo style: 1-2 sentences plus
4-6 relevant hashtags (mix English and Filipino hashtags).

Reply with JSON only:
{{"title": "...", "script": "...", "caption": "..."}}"""
    data = None
    for attempt in range(3):
        r = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": env("CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 8000,
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=180)
        if r.status_code >= 400:
            print("Claude API error:", r.status_code, r.text[:500])
            r.raise_for_status()
        body = r.json()
        text = "".join(b.get("text", "") for b in body.get("content", [])
                       if b.get("type") == "text")
        data = parse_script_json(text)
        if data:
            break
        print(f"Attempt {attempt + 1}: could not read the script "
              f"(stop_reason={body.get('stop_reason')}, "
              f"blocks={[b.get('type') for b in body.get('content', [])]}). "
              f"Reply started with: {text[:300]!r}")
    if not data:
        sys.exit("Claude did not return a usable script after 3 tries.")
    data["script"] = " ".join(data["script"].split())
    data.setdefault("title", "Daily motivation")
    data.setdefault("caption", "Keep going. #motivation #discipline #mindset #fitness")
    return data


def parse_script_json(text):
    """Pull {"title","script","caption"} out of Claude's reply, tolerating code fences."""
    if not text:
        return None
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    m = re.search(r"\{.*\}", cleaned, re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            if isinstance(d, dict) and d.get("script"):
                return d
        except json.JSONDecodeError:
            pass
    # Fallback: plain prose reply - use it as the script if it is long enough
    words = cleaned.split()
    if 80 <= len(words) <= 220 and "{" not in cleaned:
        return {"title": "Daily motivation", "script": cleaned}
    return None


# --------------------------------------------------------------------------- 3. voice
def tts_request(key, voice, script):
    return requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps",
        params={"output_format": "mp3_44100_128"},
        headers={"xi-api-key": key, "Content-Type": "application/json"},
        json={"text": script,
              "model_id": env("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
              "voice_settings": {"stability": 0.65, "similarity_boost": 0.8, "style": 0.0,
                                 "use_speaker_boost": True}},
        timeout=300)


def account_voices(key):
    """Voice IDs this account can use (needs the key's Voices permission set to Read)."""
    r = requests.get("https://api.elevenlabs.io/v1/voices",
                     headers={"xi-api-key": key}, timeout=30)
    if r.status_code >= 400:
        print("Could not list your ElevenLabs voices:", r.status_code, r.text[:300])
        return []
    return [(v["voice_id"], v.get("name", "?")) for v in r.json().get("voices", [])]


def make_voice(script):
    key = env("ELEVENLABS_API_KEY", required=True)
    voice = env("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB")
    r = tts_request(key, voice, script)
    if r.status_code >= 400:
        print(f"ElevenLabs refused voice {voice}: {r.status_code} {r.text[:500]}")
        for vid, name in account_voices(key)[:5]:
            if vid == voice:
                continue
            print(f"Trying another voice from your account: {name} ({vid})")
            r = tts_request(key, vid, script)
            if r.status_code < 400:
                break
            print(f"  refused: {r.status_code} {r.text[:300]}")
    if r.status_code >= 400:
        sys.exit("ElevenLabs did not create the voiceover. See the message above.")
    data = r.json()
    voice_path = WORK / "voice.mp3"
    voice_path.write_bytes(base64.b64decode(data["audio_base64"]))
    align = data.get("alignment") or data.get("normalized_alignment")
    return voice_path, words_from_alignment(align)


def words_from_alignment(a):
    """Turn ElevenLabs character timings into [(word, start, end), ...]."""
    words, cur, start, end = [], "", None, None
    for ch, s, e in zip(a["characters"], a["character_start_times_seconds"],
                        a["character_end_times_seconds"]):
        if ch.isspace():
            if cur:
                words.append((cur, start, end))
            cur, start = "", None
            continue
        if start is None:
            start = s
        cur += ch
        end = e
    if cur:
        words.append((cur, start, end))
    return words


# --------------------------------------------------------------------------- captions
def ass_time(t):
    t = max(t, 0)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def write_captions(words, path, offset):
    font = env("CAPTION_FONT", "Montserrat")
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},118,&H00FFFFFF,&H0000FFFF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,9,4,2,90,90,820,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    # Group into short chunks (max 3 words, break after punctuation)
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) == 3 or re.search(r"[.,!?;:]$", w[0]):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)

    lines = []
    for i, ch in enumerate(chunks):
        start = ch[0][1] + offset
        end = (chunks[i + 1][0][1] + offset) if i + 1 < len(chunks) else ch[-1][2] + offset + 0.4
        text = " ".join(re.sub(r"[{}\\]", "", w[0]) for w in ch).upper()
        # small pop-in so captions feel alive (no blur)
        fx = r"{\fscx85\fscy85\t(0,90,\fscx100\fscy100)}"
        lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Cap,,0,0,0,,{fx}{text}")
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- 4. edit
def edit_video(clips, voice, captions, music, out_path):
    voice_len = probe_duration(voice)
    total = round(VOICE_DELAY + voice_len + TAIL, 2)
    music_db = float(env("MUSIC_DB", "-7"))

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for path, use in clips:
        cmd += ["-t", f"{use:.2f}", "-i", str(path)]
    cmd += ["-i", str(voice)]
    cmd += ["-stream_loop", "-1", "-i", str(music)]
    n = len(clips)

    f = []
    for i in range(n):
        # cover-crop to 9:16, constant frame rate; audio from clips is dropped (silent footage)
        f.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                 f"crop={W}:{H},fps={FPS},setsar=1,format=yuv420p[v{i}]")
    f.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
    cap = str(captions).replace("\\", "/").replace(":", r"\:")
    f.append(f"[vc]trim=0:{total},setpts=PTS-STARTPTS,"
             f"fade=t=in:st=0:d=0.4,fade=t=out:st={total - 0.6}:d=0.6,"
             f"subtitles='{cap}'[vout]")
    ms = int(VOICE_DELAY * 1000)
    # Voice: even loudness (-16 LUFS, standard for social video), then delayed
    voice_lufs = float(env("VOICE_LUFS", "-13"))
    f.append(f"[{n}:a]aresample=44100,highpass=f=80,"
             f"acompressor=threshold=0.08:ratio=3:attack=5:release=120:makeup=2,"
             f"equalizer=f=3000:t=q:w=1:g=2,"
             f"loudnorm=I={voice_lufs}:TP=-1:LRA=7,"
             f"adelay={ms}|{ms},apad,asplit=2[vo][key]")
    # Music: normalised to a quiet bed (-24 LUFS), then MUSIC_DB on top (default -7),
    # and ducked further whenever the voice is talking
    f.append(f"[{n + 1}:a]aresample=44100,loudnorm=I=-24:TP=-3:LRA=11,volume={music_db}dB,"
             f"afade=t=in:st=0:d=1,afade=t=out:st={total - 2}:d=2[mu0]")
    f.append("[mu0][key]sidechaincompress=threshold=0.02:ratio=6:attack=30:release=600[mu]")
    f.append("[vo][mu]amix=inputs=2:duration=longest:normalize=0,"
             "alimiter=limit=0.95[aout]")
    cmd += ["-filter_complex", ";".join(f), "-map", "[vout]", "-map", "[aout]",
            "-t", f"{total}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
            "-movflags", "+faststart", str(out_path)]
    run(cmd)
    return total


# --------------------------------------------------------------------------- 5. post
def fb_ok(r, step):
    """Print Facebook's own error message so problems can be diagnosed."""
    if r.status_code >= 400:
        print(f"Facebook refused '{step}': {r.status_code} {r.text[:800]}")
        return False
    return True


def post_reel(video_path, description):
    page = env("FB_PAGE_ID", required=True)
    token = env("FB_PAGE_ACCESS_TOKEN", required=True)
    g = "https://graph.facebook.com/v25.0"

    # Show what kind of token this is (no secret is printed)
    me = requests.get(f"{g}/me", params={"fields": "id,name", "access_token": token}, timeout=30)
    print("Token belongs to:", me.json() if me.ok else me.text[:300])

    r = requests.post(f"{g}/{page}/video_reels",
                      data={"upload_phase": "start", "access_token": token}, timeout=60)
    if fb_ok(r, "start reel upload"):
        start = r.json()
        video_id = start["video_id"]
        upload_url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/v25.0/{video_id}"
        size = video_path.stat().st_size
        with open(video_path, "rb") as fh:
            r = requests.post(upload_url, data=fh, timeout=900, headers={
                "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
        if fb_ok(r, "upload reel file"):
            r = requests.post(f"{g}/{page}/video_reels", timeout=60, data={
                "access_token": token, "video_id": video_id, "upload_phase": "finish",
                "video_state": "PUBLISHED", "description": description})
            if fb_ok(r, "publish reel"):
                print("Published as a Reel:", r.json())
                wait_for_video(g, video_id, token)
                return video_id

    # Backup: post as a normal Page video (still shows vertical on mobile)
    print("Trying backup method: regular Page video upload ...")
    with open(video_path, "rb") as fh:
        r = requests.post(f"https://graph-video.facebook.com/v25.0/{page}/videos", timeout=900,
                          data={"access_token": token, "description": description},
                          files={"source": (video_path.name, fh, "video/mp4")})
    if fb_ok(r, "regular video upload"):
        vid = r.json().get("id")
        print("Published as a Page video:", r.json())
        return vid
    sys.exit("Facebook did not accept the video. See the messages above.")


def wait_for_video(g, video_id, token):
    for _ in range(20):                       # wait for Meta to finish processing
        time.sleep(15)
        s = requests.get(f"{g}/{video_id}", params={"fields": "status",
                         "access_token": token}, timeout=30).json()
        status = s.get("status", {})
        print("Status:", status.get("video_status"),
              status.get("publishing_phase", {}).get("status"))
        if status.get("video_status") in ("ready", "error"):
            break


# --------------------------------------------------------------------------- main
def main():
    WORK.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M")
    query, theme = random.choice(THEMES)
    print(f"Theme: {theme}  |  footage: {query}")

    musics = [p for p in MUSIC_DIR.iterdir()
              if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".aac", ".ogg")] if MUSIC_DIR.exists() else []
    if not musics:
        sys.exit("Add at least one royalty-free track to the music/ folder.")
    music = random.choice(musics)

    script = write_script(theme)
    print("Script:\n", script["script"])
    voice, words = make_voice(script["script"])
    voice_len = probe_duration(voice)
    print(f"Voiceover: {voice_len:.1f}s, {len(words)} words")

    clips, credits, source = fetch_clips(query, VOICE_DELAY + voice_len + TAIL + 1)
    captions = WORK / "captions.ass"
    write_captions(words, captions, VOICE_DELAY)

    out_path = OUT / f"motivation_{stamp}.mp4"
    total = edit_video(clips, voice, captions, music, out_path)
    print(f"Rendered {out_path.name}: {total:.1f}s, {W}x{H}, music {music.name}")

    description = f"{script['caption']}\n\nFootage: {', '.join(credits)} on {source}"
    (OUT / f"motivation_{stamp}.json").write_text(json.dumps(
        {**script, "music": music.name, "footage_credits": credits,
         "footage_query": query}, indent=2), encoding="utf-8")

    if env("POST_TO_FACEBOOK", "true").lower() == "true":
        vid = post_reel(out_path, description)
        print(f"Posted to Facebook Page as video {vid}")
    else:
        print("POST_TO_FACEBOOK is false: video saved, not posted.")


if __name__ == "__main__":
    main()
