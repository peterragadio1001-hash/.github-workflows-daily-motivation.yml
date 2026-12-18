"""Render an episode plan (JSON) to a 1080x1920 MP4 with synced captions and audio.

Usage: python3 episode.py plan.json out.mp4 [--stills 1.0,5.2,...] [--audio voice.mp3]
If lines have no start/end, timing is estimated from word count.
"""
import base64, functools, http.server, json, os, re, subprocess, sys, threading
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
FPS = 30
WPS = 2.6           # narration speed estimate (words per second) when no voice timings


def estimate_timing(plan):
    t = 0.25
    for ln in plan["lines"]:
        if "start" in ln and "end" in ln:
            t = ln["end"]; continue
        n = len(ln["text"].split())
        d = max(1.0, n / WPS + (0.35 if re.search(r"[.?!]$", ln["text"].strip()) else 0.12))
        ln["start"], ln["end"] = round(t, 2), round(t + d, 2)
        t += d
    plan["duration"] = round(plan["lines"][-1]["end"] + 0.8, 2)
    plan["lines"][-1]["end"] = plan["duration"]
    return plan


def ass_time(s):
    h, r = divmod(max(s, 0), 3600); m, sec = divmod(r, 60)
    return f"{int(h)}:{int(m):02d}:{sec:05.2f}"


def captions_ass(plan, path, word_times=None):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat,84,&H00FFFFFF,&H0000E1FF,&H00000000,&H64000000,-1,0,0,0,100,100,1,0,1,7,3,2,70,70,430,1
Style: Big,Montserrat,190,&H003FD2FF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,12,6,5,40,40,0,1
Style: Title,Montserrat,70,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,1,0,1,6,3,8,60,60,180,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for li, ln in enumerate(plan["lines"]):
        if ln.get("words"):
            ws = ln["words"]
            groups, cur = [], []
            for w in ws:
                cur.append(w)
                if len(cur) == 3 or re.search(r"[.,?!]$", w["w"]):
                    groups.append(cur); cur = []
            if cur:
                groups.append(cur)
            for gi, gr in enumerate(groups):
                st = gr[0]["s"]
                en = groups[gi + 1][0]["s"] if gi + 1 < len(groups) else min(ln["end"], gr[-1]["e"] + 0.25)
                clean = re.sub(r"[{}\\]", "", " ".join(w["w"] for w in gr)).upper()
                ev.append(f"Dialogue: 0,{ass_time(st)},{ass_time(en)},Cap,,0,0,0,,{{\\fscx80\\fscy80\\t(0,80,\\fscx100\\fscy100)}}{clean}")
            if ln.get("big_text"):
                bt = re.sub(r"[{}\\]", "", ln["big_text"]).upper()
                ev.append(f"Dialogue: 1,{ass_time(ln['start'])},{ass_time(ln['end'])},Big,,0,0,0,,{{\\fscx40\\fscy40\\t(0,120,\\fscx115\\fscy115)\\t(120,220,\\fscx100\\fscy100)}}{bt}")
            continue
        words = ln["text"].split()
        st, en = ln["start"], ln.get("speech_end", ln["end"])
        chunks, cur = [], []
        for w in words:
            cur.append(w)
            if len(cur) == 3 or re.search(r"[.,?!]$", w):
                chunks.append(cur); cur = []
        if cur:
            chunks.append(cur)
        total = sum(len(" ".join(c)) for c in chunks) or 1
        t = st
        for c in chunks:
            txt = " ".join(c)
            d = (en - st) * len(txt) / total
            clean = re.sub(r"[{}\\]", "", txt).upper()
            ev.append(f"Dialogue: 0,{ass_time(t)},{ass_time(t + d)},Cap,,0,0,0,,{{\\fscx80\\fscy80\\t(0,80,\\fscx100\\fscy100)}}{clean}")
            t += d
        if ln.get("big_text"):
            bt = re.sub(r"[{}\\]", "", ln["big_text"]).upper()
            ev.append(f"Dialogue: 1,{ass_time(ln['start'])},{ass_time(ln['end'])},Big,,0,0,0,,{{\\fscx40\\fscy40\\t(0,120,\\fscx115\\fscy115)\\t(120,220,\\fscx100\\fscy100)}}{bt}")
    if plan.get("title_card"):
        ev.append(f"Dialogue: 2,{ass_time(0)},{ass_time(2.2)},Title,,0,0,0,,{{\\fad(150,250)}}{plan['title_card']}")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(head + "\n".join(ev) + "\n")


def render(plan, out_mp4, stills=None, audio=None, music=None, music_db=-20, voice_lufs=-10, voice_delay=0.3):
    frames_dir = os.path.join(HERE, "ep_frames"); os.makedirs(frames_dir, exist_ok=True)
    for f in os.listdir(frames_dir):
        os.remove(os.path.join(frames_dir, f))
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE)
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    chrome = os.environ.get("CHROME", "/usr/bin/google-chrome")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome if os.path.exists(chrome) else None,
                              args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"])
        pg = b.new_page(viewport={"width": 720, "height": 1280})
        pg.on("pageerror", lambda e: print("pageerror:", e))
        pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/engine.html")
        pg.wait_for_function("window.ready === true", timeout=60000)
        pg.evaluate("p => window.setPlan(p)", plan)
        ts = stills if stills else [i / FPS for i in range(int(plan["duration"] * FPS))]
        for i, t in enumerate(ts):
            data = pg.evaluate(f"window.renderAt({t})")
            name = f"still_{t:06.2f}.jpg" if stills else f"f_{i:05d}.jpg"
            with open(os.path.join(frames_dir, name), "wb") as fh:
                fh.write(base64.b64decode(data.split(",", 1)[1]))
        b.close()
    srv.shutdown()
    if stills:
        return frames_dir
    ass = os.path.join(HERE, "captions.ass")
    captions_ass(plan, ass)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(frames_dir, "f_%05d.jpg")]
    if audio:
        cmd += ["-i", audio]
    if music:
        cmd += ["-stream_loop", "-1", "-i", music]
    cmd += ["-vf", f"scale=1080:1920:flags=lanczos,subtitles={ass}"]
    ms = int(voice_delay * 1000)
    voice_chain = (f"[1:a]aresample=44100,highpass=f=80,acompressor=threshold=0.08:ratio=3:attack=5:release=120:makeup=2,"
                   f"equalizer=f=3000:t=q:w=1:g=2,loudnorm=I={voice_lufs}:TP=-1:LRA=7,adelay={ms}|{ms},apad")
    if audio and music:
        cmd += ["-filter_complex", voice_chain + ",asplit=2[v][k];"
                f"[2:a]aresample=44100,loudnorm=I=-24:TP=-3,volume={music_db}dB[m0];"
                "[m0][k]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=500[m];"
                "[v][m]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.97[a]",
                "-map", "0:v", "-map", "[a]"]
    elif audio:
        cmd += ["-filter_complex", voice_chain + ",alimiter=limit=0.97[a]", "-map", "0:v", "-map", "[a]"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS)]
    cmd += ["-c:a", "aac", "-b:a", "192k"] if audio else ["-an"]
    cmd += ["-t", str(plan["duration"]), "-movflags", "+faststart", out_mp4]
    subprocess.run(cmd, check=True)
    return out_mp4


if __name__ == "__main__":
    plan = estimate_timing(json.load(open(sys.argv[1], encoding="utf-8")))
    stills = None
    if "--stills" in sys.argv:
        stills = [float(x) for x in sys.argv[sys.argv.index("--stills") + 1].split(",")]
    print(json.dumps([(l["start"], l["end"], l["text"][:40]) for l in plan["lines"]], ensure_ascii=False, indent=0))
    print(render(plan, sys.argv[2], stills=stills))
