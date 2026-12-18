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
  POST_HASHTAG          (default: #PikachusMotivation) the only hashtag on each post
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
    ("mountain hiking trail", "pagod ka na sa trabaho pero may pangarap ka pa rin"),
    ("hiker summit", "yung mga nagduda sa'yo, makikita rin nila"),
    ("trail running", "late bloomer ka, hindi ka late"),
    ("early morning run", "puyat ka sa night shift pero tuloy pa rin ang laban"),
    ("gym workout", "walang nakakakita ng effort mo, pero ikaw alam mo"),
    ("boxing training", "binagsak ka ng buhay, tumayo ka ulit"),
    ("push ups", "maliit na progress araw-araw, malaking pagbabago sa isang taon"),
    ("cycling mountain road", "kinukumpara mo sarili mo sa mga nakikita mo sa Facebook"),
    ("forest walk", "starting over sa edad na 30, hindi pa huli"),
    ("swimming training", "pressure galing sa pamilya at sa sarili mo"),
    ("stairs running", "sweldo na naman pero ubos agad, pero hindi ka susuko"),
    ("sunrise hike", "yung araw na gusto mo nang sumuko, yun ang araw na pinakamalapit ka na"),
]

HOOK_STYLES = [
    "a blunt truth that stings a little (e.g. 'Walang magre-rescue sa'yo.')",
    "a very specific relatable scene ('3 a.m., nasa jeep ka pauwi galing shift...')",
    "a bold contrarian claim ('Hindi motivation ang kulang sa'yo.')",
    "talking directly to someone about to give up ('Kung balak mo nang mag-quit ngayong linggo, wait lang.')",
    "an unexpected comparison ('Ang buhay mo ngayon parang trail na 'to.')",
    "a pattern interrupt ('Huwag mong i-scroll. Para sa'yo 'to.')",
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


BANNED_TAGS = {
    "food", "eat", "eating", "meal", "cooking", "cook", "kitchen", "restaurant", "cafe",
    "coffee", "tea", "drink", "drinking", "beer", "wine", "cocktail", "alcohol", "bar",
    "cake", "pizza", "burger", "fruit", "vegetable", "dessert", "bread", "breakfast",
    "dinner", "lunch", "party", "celebration", "birthday", "christmas", "wedding",
    "dog", "cat", "pet", "animal", "bird", "text", "logo", "screen", "phone", "laptop",
    "money", "cash", "shopping", "fashion", "makeup", "car", "traffic",
}


def search_pixabay(query):
    """Return clips that match the query and avoid off-topic subjects, best first."""
    key = env("PIXABAY_API_KEY", required=True)
    r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
        "key": key, "q": query, "video_type": "film", "safesearch": "true", "per_page": 80})
    r.raise_for_status()
    words = {w for w in re.findall(r"[a-z]+", query.lower()) if len(w) > 2}
    out = []
    for h in r.json().get("hits", []):
        if h.get("duration", 0) < 5:
            continue
        tags = {t.strip().lower() for t in h.get("tags", "").split(",")}
        tag_words = set(re.findall(r"[a-z]+", " ".join(tags)))
        if tag_words & BANNED_TAGS:
            continue                                   # off-topic subject in the clip
        score = len(words & tag_words)
        if score == 0:
            continue                                   # not actually about the query
        v = h["videos"]
        pick = v["large"] if v.get("large", {}).get("url") else v["medium"]
        if not pick.get("url") or pick.get("height", 0) < 1080:
            continue
        vertical = pick["height"] > pick["width"]
        out.append((score + (2 if vertical else 0) + random.random(),
                    (h["id"], pick["url"], pick["width"], pick["height"], h.get("user", ""))))
    out.sort(key=lambda x: x[0], reverse=True)
    return [c for _, c in out]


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


def fetch_clips(queries, seconds_needed, fallback_query):
    """Download clips for each story beat in order, so visuals follow the narration."""
    use_pixabay = bool(env("PIXABAY_API_KEY"))
    source = "Pixabay" if use_pixabay else "Pexels"
    search = search_pixabay if use_pixabay else search_pexels
    per_beat = seconds_needed / max(len(queries), 1)

    clips, credits, seen, total = [], [], set(), 0.0
    for q in list(queries) + [fallback_query]:
        found = [c for c in search(q) if c[0] not in seen]
        print(f"Footage search '{q}': {len(found)} matching clips")
        beat_total = 0.0
        for vid, url, w, h, author in found:
            if beat_total >= per_beat or total >= seconds_needed:
                break
            dest = WORK / f"clip_{vid}.mp4"
            print(f"  downloading {source} video {vid} ({w}x{h})")
            download(url, dest)
            use = min(probe_duration(dest), MAX_CLIP_SECONDS)
            clips.append((dest, use))
            seen.add(vid)
            if author:
                credits.append(author)
            beat_total += use
            total += use
        if total >= seconds_needed:
            break
    if not clips:
        sys.exit("No matching footage found.")
    i = 0
    while total < seconds_needed:          # not enough footage: reuse clips
        clips.append(clips[i])
        total += clips[i][1]
        i += 1
    return clips, sorted(set(credits)), source


# --------------------------------------------------------------------------- 2. script
def write_script(theme):
    key = env("ANTHROPIC_API_KEY", required=True)
    hook_style = random.choice(HOOK_STYLES)
    prompt = f"""You are a top Filipino short-form video scriptwriter. Your Reels stop
people mid-scroll. Write a 60-second motivational voiceover for a vertical
video of silent hiking / workout footage.

Topic: "{theme}"
Hook style for the first line: {hook_style}

LANGUAGE: Taglish, conyo style, natural Manila speech, for Filipinos aged 20-40
(many are working adults, BPO agents, breadwinners, students). Mix English and
Filipino in the same sentence. Conyo markers ("like", "so", "super", "di ba",
"talaga", "make + verb") only where natural, not every line. Sincere, not a parody.

STRUCTURE (this is what makes it hook):
1. HOOK, first 1-2 sentences, under 3 seconds. Before writing, think of 5 different
   opening lines in the given hook style and use only the most scroll-stopping one.
   It must make the viewer feel "ako 'to" or "teka, ano 'yon?" immediately.
   Never open with a greeting, a question like "Are you tired?", or "Alam mo ba".
2. RELATE (about 15 seconds): one very specific, real Filipino moment the viewer
   has lived, with a concrete detail (e.g. alas-tres ng madaling-araw, jeep pauwi galing shift, sweldo
   na ubos na agad, tita asking "kailan ka mag-aasawa", scrolling and seeing
   batchmates succeed). Specific beats generic.
3. TURN (about 25 seconds): flip the meaning of that moment with one fresh idea
   or a simple metaphor tied to the footage (climbing, running, lifting).
   Build momentum; each sentence slightly stronger than the last.
4. PUNCHLINE (last 10 seconds): end on one memorable, quotable line that the
   viewer would screenshot. Nothing after it.

RULES:
- 135 to 150 words total.
- Written to be read aloud smoothly: mostly flowing sentences of 8 to 16 words;
  the hook and punchline may be short. No ellipses, no dashes, no emojis,
  no hashtags, no stage directions, no quotes from real people, no names.
- NO calls to action of any kind: never ask viewers to share, tag, comment,
  like, follow, save or send this to anyone (Facebook treats that as
  engagement bait).
- VOICE: an AI voice reads this, so make it easy to say naturally. Spell every
  Tagalog word in full, standard spelling; no texting shortcuts ("nmn", "kc", "lng"),
  no stretched letters, no ALL CAPS. Write numbers and times as words the way people
  say them ("alas-tres ng madaling-araw", "dalawampung taon"), never digits or symbols.
  Use commas where a speaker would breathe, and "?" or "!" so the intonation lands.
  Keep English words common and whole; avoid slang spellings and abbreviations.
- Avoid tired cliches: "never give up", "believe in yourself", "you got this",
  "rise and grind", "dream big", "hustle".

Also write a Facebook caption: first line is a hook that makes people tap
"See more", then one relatable line. NO hashtags, NO emojis, and no call to
action (no share, tag, comment, follow).

Also give "footage": 3 short English stock-video search terms (2 to 4 words each),
in the order of the story, describing silent visuals that match what the
narration is about at that point. Use people, nature, sport, city or sky scenes
only: no food, drinks, animals, text, logos, screens or celebrations.
Example for a story about failing and getting back up:
["tired runner resting", "man climbing mountain", "sunrise mountain summit"]

Reply with JSON only:
{{"title": "...", "script": "...", "caption": "...", "footage": ["...", "...", "..."]}}"""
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
    """Try eleven_v3 in Filipino first (more natural Taglish), then fall back to v2."""
    first = env("ELEVENLABS_MODEL", "eleven_v3")
    attempts = []
    if first == "eleven_v3":
        v3 = {"stability": 0.5, "similarity_boost": 0.8, "use_speaker_boost": True}
        attempts += [{"model_id": "eleven_v3", "language_code": "fil", "voice_settings": v3},
                     {"model_id": "eleven_v3", "voice_settings": v3}]
    elif first != "eleven_multilingual_v2":
        attempts.append({"model_id": first})
    attempts.append({"model_id": "eleven_multilingual_v2",
                     "voice_settings": {"stability": 0.5, "similarity_boost": 0.85, "style": 0.2,
                                        "use_speaker_boost": True}})
    r = None
    for body in attempts:
        r = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps",
            params={"output_format": "mp3_44100_128"},
            headers={"xi-api-key": key, "Content-Type": "application/json"},
            json={"text": script, **body}, timeout=300)
        if r.status_code < 400:
            d = r.json()
            if d.get("audio_base64") and (d.get("alignment") or d.get("normalized_alignment")):
                print("Voice model used:", body["model_id"], "| language:", body.get("language_code", "auto"))
                return r
        print("ElevenLabs refused", body["model_id"], body.get("language_code", ""), "->",
              r.status_code, r.text[:300])
    return r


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


def label_ai_post(object_id, token, page):
    """Turn on Meta's 'AI info' label (Graph API v27 is_ai_generated). Never fails the run."""
    for _ in range(6):
        try:
            s = requests.get(f"https://graph.facebook.com/v27.0/{object_id}", timeout=30,
                             params={"fields": "post_id", "access_token": token}).json()
            post_id = s.get("post_id")
            if post_id:
                full_id = post_id if "_" in str(post_id) else f"{page}_{post_id}"
                r = requests.post(f"https://graph.facebook.com/v27.0/{full_id}", timeout=30,
                                  data={"is_ai_generated": "true", "access_token": token})
                if r.status_code < 400:
                    print("AI label set on post", full_id, r.json())
                    return True
                print("AI label refused:", r.status_code, r.text[:500])
        except Exception as e:
            print("AI label check failed:", e)
        time.sleep(20)
    print("WARNING: could not set the AI label automatically. Turn it on in the post's settings.")
    return False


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

    queries = [q for q in script.get("footage", []) if isinstance(q, str) and q.strip()][:4]
    print("Footage plan:", queries or [query])
    clips, credits, source = fetch_clips(queries, VOICE_DELAY + voice_len + TAIL + 1, query)
    captions = WORK / "captions.ass"
    write_captions(words, captions, VOICE_DELAY)

    out_path = OUT / f"motivation_{stamp}.mp4"
    total = edit_video(clips, voice, captions, music, out_path)
    print(f"Rendered {out_path.name}: {total:.1f}s, {W}x{H}, music {music.name}")

    caption = re.sub(r"#\S+", "", script["caption"]).strip()
    description = (f"{caption}\n\n{env('POST_HASHTAG', '#PikachusMotivation')}"
                   f"\n\nFootage: {', '.join(credits)} on {source}")
    (OUT / f"motivation_{stamp}.json").write_text(json.dumps(
        {**script, "music": music.name, "footage_credits": credits,
         "footage_query": query}, indent=2), encoding="utf-8")

    if env("POST_TO_FACEBOOK", "true").lower() == "true":
        vid = post_reel(out_path, description)
        print(f"Posted to Facebook Page as video {vid}")
        if vid:
            label_ai_post(vid, env("FB_PAGE_ACCESS_TOKEN"), env("FB_PAGE_ID"))
    else:
        print("POST_TO_FACEBOOK is false: video saved, not posted.")


if __name__ == "__main__":
    main()
