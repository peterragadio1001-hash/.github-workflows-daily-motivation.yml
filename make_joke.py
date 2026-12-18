"""Daily Taglish joke card for the Facebook Page.

1. Claude writes a short two-part joke (setup + twist punchline) that has not been used before.
2. Pillow draws the card in the Pikachu's Banana style: grey background, bold italic
   cream setup, dashed curved arrow, italic punchline, page name in the corner.
3. The card is posted as a photo on the Page (unless POST_TO_FACEBOOK is false).
"""
import json, math, os, random, re, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
HISTORY = HERE / "history.txt"
OUT = Path(os.environ.get("OUT_DIR", HERE.parent / "joke_output"))

SIZE = 1080          # final square card
SS = 2               # drawn at 2x, then scaled down for smooth edges
BG = (126, 126, 126)
CREAM = (246, 241, 205)

TOPICS = [
    "diet at pagkain", "tulog at puyat", "pera at sweldo", "trabaho at boss", "traffic at commute",
    "pag-eehersisyo", "paliligo at hygiene na tamad", "cellphone at social media", "WiFi at load",
    "mga tita at family reunion", "pagiging single", "online shopping", "alarm at pagiging late",
    "pagiging tamad sa bahay", "kape at antok", "Monday at weekend", "kuryente at bayarin",
    "group chat", "pag-aaral at exams", "pagluluto", "paglalaba at gawaing bahay", "ulan at baha",
    "init ng panahon", "budget at ipon", "mga plano na hindi natutuloy", "pagiging introvert",
    "barkada at inuman", "pagiging laging gutom", "selfie at pictures", "pagod pero walang ginawa",
]


def env(name, default=None, required=False):
    val = os.environ.get(name) or default
    if required and not val:
        sys.exit(f"Missing required environment variable: {name}")
    return val


# ------------------------------------------------------------------ 1. the joke
def past_jokes():
    if not HISTORY.exists():
        return []
    return [ln.strip() for ln in HISTORY.read_text(encoding="utf-8").splitlines() if ln.strip()]


def parse_json(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def write_joke():
    key = env("ANTHROPIC_API_KEY", required=True)
    used = past_jokes()
    topic = random.choice(TOPICS)
    recent = "\n".join(f"- {u}" for u in used[-150:]) or "- (none yet)"
    prompt = f"""You write funny one-liner joke cards for a Filipino Facebook Page.
Each card has a SETUP (top, big) and a PUNCHLINE (bottom, smaller) that twists it.
Taglish, casual, self-aware, relatable. Style examples (do not reuse them):

SETUP: Yong diet ko nakadepende sa ulam.
PUNCHLINE: kapag masarap, cancel na muna.

SETUP: Wala kang insomnia,
PUNCHLINE: may WiFi ka lang kaya hindi ka makatulog.

SETUP: Two hours ako nag-jogging,
PUNCHLINE: tapos pagliko ko sa kanto may fast food. Yeeeesss!

SETUP: Natapos ang buong araw,
PUNCHLINE: hindi ka na naman naligo, par! Namimiss ka na ng sabon mo!

Today's topic: {topic}

RULES
- SETUP: 3 to 8 words. It sounds normal or even serious; it sets up the surprise.
- PUNCHLINE: 4 to 16 words, starts in lowercase, and flips the meaning of the setup.
- Funny because it is true. Light roasting of everyday habits is fine.
- Must be NEW: not the same idea as any of these already-posted jokes:
{recent}
- No real people, brand names, politics, religion, body shaming, sex, slurs,
  or jokes about any group of people.
- NEVER ask people to tag, share, comment, like or follow.
- Also write a short caption (one Taglish line, max 12 words, no hashtags, no emojis,
  no call to action) that adds to the joke without repeating it.

Reply with JSON only:
{{"setup": "...", "punchline": "...", "caption": "..."}}"""
    for attempt in range(3):
        r = requests.post("https://api.anthropic.com/v1/messages", timeout=120,
                          headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                                   "content-type": "application/json"},
                          json={"model": env("CLAUDE_MODEL", "claude-sonnet-5-5"), "max_tokens": 2000,
                                "messages": [{"role": "user", "content": prompt}]})
        if r.status_code >= 400:
            print("Claude API error:", r.status_code, r.text[:500])
            r.raise_for_status()
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        joke = parse_json(text)
        if joke and joke.get("setup") and joke.get("punchline"):
            setup, punch = joke["setup"].strip(), joke["punchline"].strip()
            if setup.lower() not in {u.split(" || ")[0].lower() for u in used}:
                return {"setup": setup, "punchline": punch, "caption": str(joke.get("caption", "")).strip(),
                        "topic": topic}
        print(f"Attempt {attempt + 1}: unusable or repeated joke, trying again.")
    sys.exit("Claude did not return a usable joke.")


# ------------------------------------------------------------------ 2. the card
FONT_CANDIDATES = {
    "bold_italic": ["/usr/share/fonts/truetype/lato/Lato-BoldItalic.ttf",
                    "/usr/share/fonts/truetype/lato/Lato-HeavyItalic.ttf",
                    ("/usr/share/fonts/truetype/google-fonts/ofl/sourcesans3/SourceSans3-Italic[wght].ttf", b"Bold Italic"),
                    "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf"],
    "italic": ["/usr/share/fonts/truetype/lato/Lato-Italic.ttf",
               "/usr/share/fonts/truetype/lato/Lato-MediumItalic.ttf",
               ("/usr/share/fonts/truetype/google-fonts/ofl/sourcesans3/SourceSans3-Italic[wght].ttf", b"Italic"),
               "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf"],
    "bold": ["/usr/share/fonts/truetype/lato/Lato-Bold.ttf",
             ("/usr/share/fonts/truetype/google-fonts/ofl/sourcesans3/SourceSans3[wght].ttf", b"Bold"),
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
}


def font(kind, size):
    for cand in FONT_CANDIDATES[kind]:
        path, var = (cand if isinstance(cand, tuple) else (cand, None))
        if Path(path).exists():
            f = ImageFont.truetype(path, size)
            if var:
                try:
                    f.set_variation_by_name(var)
                except Exception:
                    pass
            return f
    return ImageFont.load_default(size)


def wrap(draw, text, fnt, max_w):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def fit(draw, text, kind, max_w, max_h, start, smallest, spacing=1.12):
    size = start
    while size >= smallest:
        fnt = font(kind, size)
        lines = wrap(draw, text, fnt, max_w)
        h = len(lines) * size * spacing
        if h <= max_h and all(draw.textlength(l, font=fnt) <= max_w for l in lines):
            return fnt, lines, size
        size -= 4
    fnt = font(kind, smallest)
    return fnt, wrap(draw, text, fnt, max_w), smallest


def dashed_curve(draw, pts, dash, gap, width, color):
    """Draw a dashed polyline through densely sampled points."""
    seg_len, on, acc = 0.0, True, 0.0
    run = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        acc += d
        run.append(b)
        limit = dash if on else gap
        if acc >= limit:
            if on:
                draw.line(run, fill=color, width=width, joint="curve")
            on, acc, run = not on, 0.0, [b]
    if on and len(run) > 1:
        draw.line(run, fill=color, width=width, joint="curve")


def bezier(p0, p1, p2, p3, n=400):
    out = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        out.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return out


def make_card(setup, punchline, out_path, page_name):
    W = SIZE * SS
    img = Image.new("RGB", (W, W), BG)
    d = ImageDraw.Draw(img)
    m = 90 * SS

    # setup: big bold italic, top-left
    sf, slines, ssize = fit(d, setup, "bold_italic", W - 2 * m, 330 * SS, 112 * SS, 64 * SS, 1.1)
    y = 150 * SS
    for ln in slines:
        d.text((m, y), ln, font=sf, fill=CREAM)
        y += int(ssize * 1.1)
    setup_bottom = y

    # punchline: italic, lower right block
    px = int(W * 0.40)
    pf, plines, psize = fit(d, punchline, "italic", W - px - m, 330 * SS, 62 * SS, 40 * SS, 1.18)
    block_h = int(len(plines) * psize * 1.18)
    py = max(setup_bottom + 260 * SS, int(W * 0.60) - block_h // 2)
    py = min(py, W - 150 * SS - block_h)

    # dashed arrow from under the setup down to the left of the punchline
    start = (int(W * 0.21), setup_bottom + 70 * SS)
    end = (px - 34 * SS, py + int(psize * 0.62))
    pts = bezier(start, (start[0] + 160 * SS, start[1] + 30 * SS),
                 (start[0] - 150 * SS, end[1] - 40 * SS), end)
    lw = 3 * SS
    dashed_curve(d, pts, 13 * SS, 10 * SS, lw, (40, 40, 40))
    ang = math.atan2(end[1] - pts[-12][1], end[0] - pts[-12][0])
    for side in (-1, 1):
        a = ang + side * 2.55
        d.line([end, (end[0] + 22 * SS * math.cos(a), end[1] + 22 * SS * math.sin(a))],
               fill=(40, 40, 40), width=lw)

    for ln in plines:
        d.text((px, py), ln, font=pf, fill=CREAM)
        py += int(psize * 1.18)

    # page name, bottom right
    nf = font("bold", 30 * SS)
    tw = d.textlength(page_name, font=nf)
    d.text((W - m - tw, W - 95 * SS), page_name, font=nf, fill=CREAM)

    img = img.resize((SIZE, SIZE), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, quality=95)
    return out_path


# ------------------------------------------------------------------ 3. post
def post_photo(path, message):
    page = env("FB_PAGE_ID", required=True)
    token = env("FB_PAGE_ACCESS_TOKEN", required=True)
    with open(path, "rb") as fh:
        r = requests.post(f"https://graph.facebook.com/v25.0/{page}/photos", timeout=180,
                          data={"message": message, "published": "true", "access_token": token},
                          files={"source": (path.name, fh, "image/jpeg")})
    if r.status_code >= 400:
        print("Facebook refused the photo post:", r.status_code, r.text[:800])
        sys.exit("Could not post the joke card.")
    print("Posted to Facebook:", r.json())


def main():
    joke = write_joke()
    print("Topic:", joke["topic"])
    print("Setup:", joke["setup"])
    print("Punchline:", joke["punchline"])
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d_%H%M")
    card = make_card(joke["setup"], joke["punchline"], OUT / f"joke_{stamp}.jpg",
                     env("PAGE_NAME", "Pikachu's Banana"))
    print("Card saved:", card)
    caption = joke["caption"].replace("#", "").strip()
    message = f"{caption}\n\n{env('POST_HASHTAGS', '#PikachusBanana')}".strip()
    (OUT / "post.txt").write_text(f"{joke['setup']}\n{joke['punchline']}\n\n{message}\n", encoding="utf-8")

    if env("POST_TO_FACEBOOK", "true").lower() != "true":
        print("POST_TO_FACEBOOK is false: saved only.")
        return
    post_photo(card, message)
    with HISTORY.open("a", encoding="utf-8") as fh:
        fh.write(f"{joke['setup']} || {joke['punchline']}\n")


if __name__ == "__main__":
    main()
