#!/usr/bin/env python3
"""Does an image reach the model, direct and through forge, on both wires?

Each image carries a random number and a coloured shape, so a right answer cannot
be guessed. The control asks the same question with no image and must NOT
produce the number.   vision_probe.py   (LLAMA_URL, FORGE_URL; needs Pillow)
"""
import base64, io, json, os, random, sys, time, urllib.error, urllib.request
from PIL import Image, ImageDraw, ImageFont
LLAMA, FORGE = os.environ["LLAMA_URL"], os.environ["FORGE_URL"]
COLOURS = {"red": (220, 30, 30), "green": (20, 150, 60), "blue": (30, 60, 220), "yellow": (240, 200, 20)}
Q = "What number is written in the image, and what colour is the circle? Answer as: NUMBER COLOUR."


def make(w, h):
    n, c = str(random.randint(10000, 99999)), random.choice(list(COLOURS))
    im = Image.new("RGB", (w, h), "white"); d = ImageDraw.Draw(im); s = min(w, h)
    d.ellipse((s * .1, s * .45, s * .5, s * .85), fill=COLOURS[c])
    d.text((s * .1, s * .1), n, fill="black", font=ImageFont.load_default(size=int(s * .2)))
    b = io.BytesIO(); im.save(b, "PNG")
    return n, c, base64.b64encode(b.getvalue()).decode()


def post(url, body):
    t = time.time()
    try:
        r = json.load(urllib.request.urlopen(urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"}), timeout=600))
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code} {e.read()[:200]!r}", time.time() - t
    return r, None, time.time() - t


def openai(url, content, **extra):
    r, err, s = post(url + "/v1/chat/completions", {"messages": [{"role": "user", "content": content}], "max_tokens": 4000,
                                                     "chat_template_kwargs": {"reasoning_effort": "low"}, **extra})
    return (err if err else r["choices"][0]["message"].get("content") or ""), (r or {}).get("usage", {}).get("prompt_tokens"), s


def anthropic(url, content):
    r, err, s = post(url + "/v1/messages", {"model": "m", "max_tokens": 4000, "messages": [{"role": "user", "content": content}]})
    return (err if err else " ".join(b.get("text", "") for b in r["content"])), (r or {}).get("usage", {}).get("input_tokens"), s


TOOL = [{"type": "function", "function": {"name": "noop", "description": "does nothing", "parameters": {"type": "object", "properties": {}}}}]
bad = 0
for size in ((512, 512), (1280, 800), (2560, 1440)):
    for name in ("llama", "forge", "forge+tools", "forge anthropic"):
        n, c, b64 = make(*size)
        url = LLAMA if name == "llama" else FORGE
        if name == "forge anthropic":
            text, tok, s = anthropic(url, [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}}, {"type": "text", "text": Q}])
        else:
            text, tok, s = openai(url, [{"type": "text", "text": Q}, {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}],
                                  **({"tools": TOOL} if "tools" in name else {}))
        ok = n in text and c in text.lower(); bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {name:16} {size[0]}x{size[1]} want {n} {c}: {text[:90]!r} prompt_tokens {tok} {s:.1f}s", flush=True)
text, _, _ = openai(FORGE, Q)
print("control, no image:", repr(text[:140]))
sys.exit(bool(bad))
