#!/usr/bin/env python3
"""Can the model read small text in a screenshot-sized image?   small_text_probe.py [--reps N]   (LLAMA_URL; needs Pillow)

A page of numbered rows, each with a random code; the question asks for three rows by number. Guessing scores 0, and
the row number is given in the question, so a row that was read wrongly cannot pass as another. Text sizes are pixels
in the image as sent. Image cost in tokens and seconds is printed with each answer.
"""
import argparse, base64, io, json, os, random, re, time, urllib.request
from PIL import Image, ImageDraw, ImageFont
URL = os.environ["LLAMA_URL"] + "/v1/chat/completions"
CHARS = "ABCDEFGHJKLMNPRSTUVWXYZ2346789"  # no 0/O, 1/I, 5/S pairs


def page(w, h, px, rng):
    im = Image.new("RGB", (w, h), "white"); d = ImageDraw.Draw(im); font = ImageFont.load_default(size=px)
    step = int(px * 1.6); colw = int(px * 13); rows = {}
    n = 100
    for x in range(px, w - colw, colw):
        for y in range(px, h - step, step):
            code = "".join(rng.choice(CHARS) for _ in range(6)); rows[n] = code
            d.text((x, y), f"{n}: {code}", fill="black", font=font); n += 1
    b = io.BytesIO(); im.save(b, "PNG")
    return rows, base64.b64encode(b.getvalue()).decode()


def ask(rows, b64, rng):
    want = rng.sample(sorted(rows), 3)
    q = f"The image lists numbered rows, each a number and a 6-character code. Give the codes of rows {want[0]}, {want[1]} and {want[2]}, one per line as NUMBER: CODE. If you cannot read one, write UNREADABLE."
    body = {"messages": [{"role": "user", "content": [{"type": "text", "text": q}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]}],
            "max_tokens": 6000, "chat_template_kwargs": {"reasoning_effort": "low"}}
    t = time.time()
    r = json.load(urllib.request.urlopen(urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=600))
    text = r["choices"][0]["message"].get("content") or ""
    got = dict(re.findall(r"(\d+)\W+([A-Z0-9]{6})", text))
    return sum(got.get(str(n)) == rows[n] for n in want), r["usage"]["prompt_tokens"], time.time() - t, text


ap = argparse.ArgumentParser(); ap.add_argument("--reps", type=int, default=3); a = ap.parse_args()
for w, h in ((1280, 800), (1920, 1080), (2560, 1440)):
    for px in (24, 16, 12):
        rng = random.Random(f"{w}x{px}"); hit = secs = tok = 0; last = ""
        for _ in range(a.reps):
            rows, b64 = page(w, h, px, rng)
            ok, tok, s, last = ask(rows, b64, rng); hit += ok; secs += s
        print(f"{w}x{h} text {px:>2}px  rows {len(rows):>4}  read {hit}/{3 * a.reps}  prompt_tokens {tok}  {secs / a.reps:.1f}s  last {last[:60]!r}", flush=True)
