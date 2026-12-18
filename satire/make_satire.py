#!/usr/bin/env python3
"""
Daily "Alam mo ba..." satire Reel generator (blocky game-style 3D).

  1. Script + shot list  - Claude writes a 30-60 s Taglish roast and a scene for every line
  2. Voice               - ElevenLabs reads it and returns timing for every character
  3. Video               - engine.html (three.js) renders each scene in sync with the voice
  4. Mix                 - voice loudest, music quiet and ducked, captions burned in
  5. Post                - published as a Reel on the Facebook Page, then labelled "AI info"

Environment (GitHub Secrets / variables):
  ANTHROPIC_API_KEY, ELEVENLABS_API_KEY, FB_PAGE_ID, FB_PAGE_ACCESS_TOKEN
  SATIRE_VOICE_ID   (default IBDzqf4w5qsszzDjDOM6)
  POST_HASHTAGS     (default "#AlamMoBa #PikachusBanana")
  POST_TO_FACEBOOK  ("true"/"false")
  VOICE_LUFS        (default -10, loudest safe level)   MUSIC_DB (default -20)
"""
import base64, json, os, random, re, subprocess, sys, time
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
OUT = HERE / "output"
WORK = OUT / "work"
sys.path.insert(0, str(HERE))
import render  # noqa: E402

VOICE_DELAY = 0.3
TAIL = 1.0

TOPICS = [
    "sampung alarm pero late pa rin", "laging 'on the way' pero naliligo pa lang", "sweldo na pero ubos agad sa loob ng dalawang araw",
    "diet na laging nagsisimula 'bukas'", "seen lang sa group chat", "puno ang add to cart pero walang pambayad",
    "nag-enroll sa gym pero isang beses lang pumunta", "'isang game lang' na naging limang oras", "scroll sa phone hanggang 3 a.m. tapos reklamo puyat",
    "meeting na pwede namang email", "binuksan ang ref nang sampung beses pero wala pa ring bago", "1% battery pero nanonood pa rin",
    "nag-aral kagabi lang para sa exam", "'busog na ako' pero kumakain pa rin", "'last na 'to' sa milk tea",
    "utang na hindi binabayaran pero may bagong sapatos", "group project na ikaw lang ang gumagawa", "work from home pero tulog",
    "overtime na walang OT pay", "night shift na puyat pero nag-Shopee pa", "nakalimutang isaksak ang rice cooker",
    "nagpagupit tapos galit sa resulta", "nagpaalam kay nanay ng 'saglit lang'", "aircon buong araw tapos gulat sa bill",
    "'pa-load muna' na hindi na binabalik", "nagluto ng instant noodles at tinawag na 'meal prep'", "tinatamad maglaba kaya bumili ng bagong damit",
    "nag-reply ng 'sige, g' pero hindi sumipot", "nag-commute sa ulan nang walang payong", "'magtitipid na ako' tapos nag-food delivery",
    "nagising sa Monday na parang Sunday pa rin", "nag-ayos ng kwarto pero nilipat lang ang kalat", "'five minutes na lang' sa pagtulog",
    "tumawag ang nanay habang naglalaro", "ka-chat ang crush pero 'haha' lang ang reply", "nanood ng tutorial pero hindi ginawa",
    "nag-iipon daw pero laging may 'treat yourself'", "nagpa-deliver ng pagkain na mas mahal pa ang delivery fee", "laging 'busy' pero online buong araw",
    "nag-set ng goals tuwing January lang",
]

ENGINE_SPEC = """SCENE ENGINE (use ONLY these names, anything else is ignored):
locations and their spots:
  bedroom:     bed (lying actions only), bed_edge (seated), center, door, window, left, right. Has a wall clock.
               Prop spot "nightstand" next to the bed, for the phone.
  bathroom:    shower, sink, toilet, center, door, left, right.
  kitchen:     table (seated), stove, fridge, center, door, left, right. Wall clock. Prop spot "table_prop".
  office:      desk (seated, main), desk2 (seated, coworker), boss, center, door, left, right. Wall clock. Prop spot "desk_prop".
  living_room: sofa (seated), sofa2 (seated), tv, center, door, left, right. Wall clock. Prop spot "coffee_table".
  street:      sidewalk_left, sidewalk_right, jeep_stop, center, left, right. Set "jeep": true to make a jeepney drive by.
actions:
  in bed only (location bedroom, no "at" needed): sleep, snore, toss, reach_alarm (reaches for the ringing phone on the nightstand), wake_shock (sits up in panic)
  moving (need "from" and "to" spots in the same location): walk, run, panic_run, walk_phone
  standing or seated (put "at" = a spot; seated spots make them sit): idle, talk, wave, point_camera, facepalm, shrug, think,
     laugh, angry, cry, dance, stretch, look_watch, scroll_phone, text_phone, call_phone, eat, drink, type_laptop, sleep_desk,
     brush_teeth (at sink), shower (at shower), sneak
expressions: neutral, happy, smug, laugh, shock, sleep, angry, sad, cry, annoyed
symbol above head (optional): "Zzz", "!!", "?", "..."
bubble (optional, max 6 words): what the character says, shown in a speech bubble
camera: wide, wide_zoom, medium, zoom_in, closeup, punch (fast zoom with shake, for punchlines)
line extras (optional): "clock": "7:58" (wall clock time), "big_text": "TANGA." (max 3 words, huge text for punchlines),
  "phone": {"at": "nightstand", "screen": "5:00\\nALARM", "ring": true}  (screen max 3 short lines),
  "jeep": true (street only)
cast: "main" always exists (the host character, ash-blonde hair, round glasses, white shirt, black shorts).
  Add other characters ONLY if a line really needs them, e.g. "tropa", "boss", "nanay", "jowa", with a look:
  {"skin": "#c98e63", "hair": "#1c1410", "hairStyle": "short|long|bun|buzz|bald", "shirt": "#d94b3d", "pants": "#3a4a6b",
   "shorts": false, "glasses": false}
"""


def env(name, default=None, required=False):
    val = os.environ.get(name) or default
    if required and not val:
        sys.exit(f"Missing required environment variable: {name}")
    return val


# --------------------------------------------------------------------------- 1. script + shots
def write_episode():
    key = env("ANTHROPIC_API_KEY", required=True)
    topic = random.choice(TOPICS)
    prompt = f"""You write viral Filipino satire Reels for Facebook. Format: a narrator roasting
the viewer about a painfully relatable everyday habit, in Taglish, sarcastic and harsh,
like this example (style reference only, do not copy):

"Alam mo ba na kahit mag-set ka ng sampung magkakasunod na alarm mula alas-singko hanggang alas-sais
ng umaga, pwede ka pa ring ma-late sa trabaho? Kahit nakakabingi pa ang ringtone at naka-full
volume na ang cellphone mo, parang walang epekto ito sa katawan mo. Alam mo ba kung bakit?
Pinapatay mo kasi, tapos natutulog ka ulit, tanga. Malamang ma-late ka. Ano ang akala mo sa
alarm clock? Bubuhatin ka papuntang banyo? Bumangon ka na diyan. Ikaw? Sino sa tropa mo ang
laging on the way, pero naliligo pa lang."

Today's topic: {topic}

SCRIPT RULES
- 90 to 140 words in total (30 to 60 seconds read aloud). Natural spoken Taglish.
- Open with "Alam mo ba..." or another fake-trivia opener that sets up the habit.
- Build with specific, real details Filipinos recognise, then the sarcastic reveal of why,
  then a harsh punchline. "Tanga" or similar blunt roasting is allowed, once or twice.
- You may end with a rhetorical "Ikaw?" question about the viewer or their tropa, but NEVER
  ask viewers to tag, share, comment, follow or like.
- Roast habits only. No real people, brands, politics, religion, body shaming, slurs, sex,
  self-harm or jokes about any group of people.
- Write numbers and times the way they should be read aloud.

VOICE RULES (an AI voice reads this; make it easy to say naturally)
- Spell every Tagalog word in full, standard spelling. No texting shortcuts
  (not "nmn", "kc", "sna", "lng", "d"), no repeated letters ("grabeee"), no ALL CAPS words.
- In the spoken text, write numbers and times as words, the way Filipinos say them: "alas-singko ng umaga",
  "sampung alarm", "isang oras", "five minutes". Never digits or symbols in spoken text (no "5:00", "%", "&");
  digits are fine only in "clock", phone "screen" and "big_text".
- Short sentences. Use commas where a person would pause, "..." for a sarcastic pause,
  "?" and "!" so the intonation rises and drops in the right places.
- Keep English words common and whole ("late", "traffic", "on the way"); avoid
  half-English verb mashups that are hard to say, and avoid abbreviations and slang spellings.

SHOT RULES
- Split the script into 8 to 14 consecutive lines, in order, each 3 to 18 words; joined
  with spaces they must equal the full script exactly.
- Every line gets a scene that LITERALLY shows what the line says, using only the engine below.
  Keep the same location for consecutive lines when the story stays there.
- Use "punch" camera and "big_text" on the harshest punchline. Vary cameras.
- Add another character only when a line is about someone else.

{ENGINE_SPEC}

Also write a Facebook caption: one or two short Taglish lines that tease the roast.
No hashtags, no emojis, no call to action.

Reply with JSON only:
{{"title": "...", "caption": "...", "cast": {{"main": {{}}, "...": {{...look}}}},
 "lines": [{{"text": "...", "location": "bedroom", "camera": "wide", "clock": "5:00",
            "phone": {{"at": "nightstand", "screen": "5:00\\nALARM", "ring": true}},
            "big_text": null, "jeep": false,
            "actors": [{{"who": "main", "action": "sleep", "at": null, "from": null, "to": null,
                         "expression": "sleep", "symbol": "Zzz", "bubble": null, "face": "camera"}}]}}]}}"""
    for attempt in range(3):
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=240,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                          json={"model": env("CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 12000,
                                "messages": [{"role": "user", "content": prompt}]})
        if r.status_code >= 400:
            print("Claude API error:", r.status_code, r.text[:500]); r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        m = re.search(r"\{.*\}", re.sub(r"```(?:json)?", "", text), re.S)
        try:
            plan = json.loads(m.group(0))
            if plan.get("lines"):
                plan["topic"] = topic
                return sanitize(plan)
        except Exception as e:  # noqa: BLE001
            print(f"Attempt {attempt + 1}: could not read the plan ({e}). Start: {text[:300]!r}")
    sys.exit("Claude did not return a usable episode plan.")


LOCATIONS = {
    "bedroom": {"bed", "bed_edge", "center", "door", "window", "left", "right"},
    "bathroom": {"shower", "sink", "toilet", "center", "door", "left", "right"},
    "kitchen": {"table", "stove", "fridge", "center", "door", "left", "right"},
    "office": {"desk", "desk2", "boss", "center", "door", "left", "right"},
    "living_room": {"sofa", "sofa2", "tv", "center", "door", "left", "right"},
    "street": {"sidewalk_left", "sidewalk_right", "jeep_stop", "center", "left", "right"},
}
PROP_SPOTS = {"bedroom": "nightstand", "kitchen": "table_prop", "office": "desk_prop", "living_room": "coffee_table"}
BED_ACTIONS = {"sleep", "snore", "toss", "reach_alarm", "wake_shock"}
MOVE_ACTIONS = {"walk", "run", "panic_run", "walk_phone"}
GESTURES = {"idle", "talk", "wave", "point_camera", "facepalm", "shrug", "think", "laugh", "angry", "cry", "dance", "stretch",
            "look_watch", "scroll_phone", "text_phone", "call_phone", "eat", "drink", "type_laptop", "sleep_desk",
            "brush_teeth", "shower", "sneak"}
EXPR = {"neutral", "happy", "smug", "laugh", "shock", "sleep", "angry", "sad", "cry", "annoyed"}
CAMS = {"wide", "wide_zoom", "medium", "zoom_in", "closeup", "punch"}
LOOK_KEYS = {"skin", "hair", "hairStyle", "shirt", "pants", "shorts", "glasses"}


def sanitize(plan):
    """Force the plan into what the engine understands, so a creative answer never breaks a render."""
    cast = {"main": {}}
    for cid, look in (plan.get("cast") or {}).items():
        if cid != "main" and isinstance(look, dict):
            clean = {k: v for k, v in look.items() if k in LOOK_KEYS}
            if clean.get("hairStyle") not in {"short", "long", "bun", "buzz", "bald", None}:
                clean["hairStyle"] = "short"
            cast[str(cid)] = clean
    lines = []
    for ln in plan["lines"]:
        text = " ".join(str(ln.get("text", "")).split())
        if not text:
            continue
        loc = ln.get("location") if ln.get("location") in LOCATIONS else "bedroom"
        spots = LOCATIONS[loc]
        out = {"text": text, "location": loc, "camera": ln.get("camera") if ln.get("camera") in CAMS else "medium"}
        if ln.get("clock"):
            out["clock"] = str(ln["clock"])[:5]
        if ln.get("big_text"):
            out["big_text"] = " ".join(str(ln["big_text"]).split()[:3])
        if loc == "street" and ln.get("jeep"):
            out["jeep"] = True
        ph = ln.get("phone")
        if isinstance(ph, dict) and loc in PROP_SPOTS:
            out["phone"] = {"at": PROP_SPOTS[loc], "screen": "\n".join(str(ph.get("screen", "")).split("\\n"))[:40],
                            "ring": bool(ph.get("ring"))}
        actors = []
        for a in (ln.get("actors") or [])[:3]:
            who = a.get("who") if a.get("who") in cast else "main"
            act = a.get("action")
            if act in BED_ACTIONS and loc != "bedroom":
                act = "idle"
            if act not in BED_ACTIONS | MOVE_ACTIONS | GESTURES:
                act = "idle"
            item = {"who": who, "action": act}
            if act in MOVE_ACTIONS:
                fr, to = a.get("from"), a.get("to")
                item["from"] = fr if fr in spots and fr not in {"bed", "bed_edge", "table", "desk", "desk2", "sofa", "sofa2"} else "left"
                item["to"] = to if to in spots and to not in {"bed", "bed_edge", "table", "desk", "desk2", "sofa", "sofa2"} else "right"
                if item["from"] == item["to"]:
                    item["to"] = "door" if "door" in spots else "right"
            elif act not in BED_ACTIONS:
                at = a.get("at")
                if act == "shower":
                    at = "shower" if loc == "bathroom" else None
                if act == "brush_teeth" and loc == "bathroom":
                    at = "sink"
                item["at"] = at if at in spots and at != "bed" else "center"
            if a.get("expression") in EXPR:
                item["expression"] = a["expression"]
            if a.get("symbol") in {"Zzz", "!!", "?", "..."}:
                item["symbol"] = a["symbol"]
            if a.get("bubble"):
                item["bubble"] = " ".join(str(a["bubble"]).split()[:8])
            if a.get("face") == "camera":
                item["face"] = "camera"
            actors.append(item)
        if not actors:
            actors = [{"who": "main", "action": "talk", "at": "center", "face": "camera"}]
        # one character id per line only once
        seen = set(); out["actors"] = [x for x in actors if not (x["who"] in seen or seen.add(x["who"]))]
        lines.append(out)
    if len(lines) < 3:
        sys.exit("Plan has too few usable lines.")
    return {"title": str(plan.get("title", "Alam mo ba"))[:80], "caption": str(plan.get("caption", "")).strip(),
            "topic": plan.get("topic", ""), "cast": cast, "lines": lines}


# --------------------------------------------------------------------------- 2. voice + timing
def make_voice(plan):
    key = env("ELEVENLABS_API_KEY", required=True)
    voice = env("SATIRE_VOICE_ID", "IBDzqf4w5qsszzDjDOM6")
    full = " ".join(ln["text"] for ln in plan["lines"])
    # eleven_v3 reads Tagalog with far more natural intonation; fall back to v2 if v3 is refused.
    attempts = []
    first = env("ELEVENLABS_MODEL", "eleven_v3")
    if first == "eleven_v3":
        attempts.append({"model_id": "eleven_v3", "language_code": "fil",
                         "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "use_speaker_boost": True}})
        attempts.append({"model_id": "eleven_v3",
                         "voice_settings": {"stability": 0.5, "similarity_boost": 0.8, "use_speaker_boost": True}})
    elif first != "eleven_multilingual_v2":
        attempts.append({"model_id": first})
    attempts.append({"model_id": "eleven_multilingual_v2",
                     "voice_settings": {"stability": 0.4, "similarity_boost": 0.85, "style": 0.35, "use_speaker_boost": True}})
    for body in attempts:
        r = requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps",
                          params={"output_format": "mp3_44100_128"},
                          headers={"xi-api-key": key, "Content-Type": "application/json"},
                          json={"text": full, **body}, timeout=300)
        if r.status_code < 400 and r.json().get("audio_base64"):
            print("Voice model used:", body["model_id"], "| language:", body.get("language_code", "auto"))
            break
        print("ElevenLabs refused", body["model_id"], body.get("language_code", ""), "->", r.status_code, r.text[:300])
    else:
        sys.exit("ElevenLabs did not create the voiceover.")
    data = r.json()
    path = WORK / "voice.mp3"; path.write_bytes(base64.b64decode(data["audio_base64"]))
    al = data.get("alignment") or data.get("normalized_alignment")
    return path, full, al


def apply_timing(plan, full, al, voice_len):
    al = al or {"characters": [], "character_start_times_seconds": [], "character_end_times_seconds": []}
    chars, starts, ends = al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]
    aligned = "".join(chars)
    if aligned != full:                       # fall back to proportional mapping if text was normalised
        print("Note: aligned text differs from script, using proportional timing.")
    def t_at(idx, use_end=False):
        if aligned == full:
            idx = min(max(idx, 0), len(chars) - 1)
            return (ends if use_end else starts)[idx]
        return voice_len * idx / max(1, len(full))
    # words with timings
    words, pos = [], 0
    for ln_i, ln in enumerate(plan["lines"]):
        ln["_c0"] = pos
        for m in re.finditer(r"\S+", ln["text"]):
            a, b = pos + m.start(), pos + m.end() - 1
            words.append({"line": ln_i, "w": m.group(0), "s": t_at(a) + VOICE_DELAY, "e": t_at(b, True) + VOICE_DELAY})
        pos += len(ln["text"]) + 1
    total = round(voice_len + VOICE_DELAY + TAIL, 2)
    for i, ln in enumerate(plan["lines"]):
        lw = [w for w in words if w["line"] == i]
        ln["start"] = 0.0 if i == 0 else round(lw[0]["s"] - 0.05, 2)
        ln["speech_end"] = round(lw[-1]["e"], 2)
        ln["words"] = [{"w": w["w"], "s": round(w["s"], 2), "e": round(w["e"], 2)} for w in lw]
    for i, ln in enumerate(plan["lines"]):
        ln["end"] = plan["lines"][i + 1]["start"] if i + 1 < len(plan["lines"]) else total
        ln.pop("_c0", None)
    plan["duration"] = total
    return plan


def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return float(out.strip())


# --------------------------------------------------------------------------- 5. post + AI label
def fb_ok(r, step):
    if r.status_code >= 400:
        print(f"Facebook refused '{step}': {r.status_code} {r.text[:800]}"); return False
    return True


def post_reel(video_path, description):
    page = env("FB_PAGE_ID", required=True); token = env("FB_PAGE_ACCESS_TOKEN", required=True)
    g = "https://graph.facebook.com/v25.0"
    r = requests.post(f"{g}/{page}/video_reels", data={"upload_phase": "start", "access_token": token}, timeout=60)
    if not fb_ok(r, "start reel upload"):
        sys.exit("Could not start the upload.")
    start = r.json(); vid = start["video_id"]
    url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/v25.0/{vid}"
    with open(video_path, "rb") as fh:
        r = requests.post(url, data=fh, timeout=900, headers={"Authorization": f"OAuth {token}", "offset": "0",
                                                                "file_size": str(video_path.stat().st_size)})
    if not fb_ok(r, "upload reel file"):
        sys.exit("Upload failed.")
    r = requests.post(f"{g}/{page}/video_reels", timeout=60, data={
        "access_token": token, "video_id": vid, "upload_phase": "finish", "video_state": "PUBLISHED", "description": description})
    if not fb_ok(r, "publish reel"):
        sys.exit("Publish failed.")
    print("Published:", r.json())
    for _ in range(24):
        time.sleep(15)
        s = requests.get(f"{g}/{vid}", params={"fields": "status,post_id", "access_token": token}, timeout=30).json()
        st = s.get("status", {})
        print("Status:", st.get("video_status"), st.get("publishing_phase", {}).get("status"))
        if st.get("video_status") in ("ready", "error"):
            break
    label_ai(vid, token)
    return vid


def label_ai(video_id, token):
    """Turn on Meta's 'AI info' label for the post (Graph API v27 is_ai_generated)."""
    for _ in range(6):
        s = requests.get(f"https://graph.facebook.com/v27.0/{video_id}", params={"fields": "post_id", "access_token": token}, timeout=30).json()
        post_id = s.get("post_id")
        if post_id:
            page = env("FB_PAGE_ID")
            full_id = post_id if "_" in str(post_id) else f"{page}_{post_id}"
            r = requests.post(f"https://graph.facebook.com/v27.0/{full_id}", timeout=30,
                              data={"is_ai_generated": "true", "access_token": token})
            if fb_ok(r, "set AI label"):
                print("AI label set on post", full_id, r.json())
                return True
        time.sleep(20)
    print("WARNING: could not set the AI label automatically. Turn it on in the post's settings.")
    return False


# --------------------------------------------------------------------------- main
def main():
    WORK.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M")
    plan = write_episode()
    print("Topic:", plan["topic"]); print("Title:", plan["title"])
    for ln in plan["lines"]:
        print(" -", ln["location"], "|", ", ".join(f"{a['who']}:{a['action']}" for a in ln["actors"]), "|", ln["text"])
    voice, full, al = make_voice(plan)
    plan = apply_timing(plan, full, al, probe_duration(voice))
    musics = [p for p in (REPO / "music").glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a")]
    music = random.choice(musics) if musics else None
    out = OUT / f"alam_mo_ba_{stamp}.mp4"
    render.render(plan, str(out), audio=str(voice), music=str(music) if music else None,
                  music_db=float(env("MUSIC_DB", "-20")), voice_lufs=float(env("VOICE_LUFS", "-10")))
    print(f"Rendered {out.name}: {plan['duration']}s")
    (OUT / f"alam_mo_ba_{stamp}.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    caption = re.sub(r"#\S+", "", plan["caption"]).strip()
    description = f"{caption}\n\n{env('POST_HASHTAGS', '#AlamMoBa #PikachusBanana')}".strip()
    if env("POST_TO_FACEBOOK", "true").lower() == "true":
        post_reel(out, description)
    else:
        print("POST_TO_FACEBOOK is false: saved only.")


if __name__ == "__main__":
    main()
