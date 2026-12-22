#!/usr/bin/env python3
"""Let image blocks through forge to a llama-server that has a vision projector.

THE GAP (forge-guardrails 0.11.1). 0.11's typed conversation model knows text,
reasoning, tool calls and tool results. ``text_parts`` and ``anthropic_message``
(``core/codecs.py``) raise "Unsupported content block kind" for anything else,
so an ``image_url`` part is a 400 before llama is asked. 0.10 forwarded it.

THE FIX. An ``ImagePart`` that IS a ``TextPart`` with empty text, carrying the
wire block. Every place that keeps, orders or merges text parts then handles an
image without knowing about it, and every place that reads ``.text`` (token
estimate, joined text for validation) sees "". Only the renderers look at it.

* OpenAI ``image_url`` blocks reach the backend verbatim, ``detail`` included,
  in their original position between the texts.
* Anthropic ``image`` blocks (base64 or url source), in a turn or inside a
  ``tool_result``, become ``image_url``, which is what llama-server reads.
  ``render_anthropic`` turns an image back into Anthropic's shape.
* A block kind this does not know, and an image without a url, are still
  refused. Dropping one silently would have the model answer about an image it
  never received.

Whether the model can see is llama's question: without ``--mmproj`` it refuses
the request itself, and its message reaches the client through
forge_backend_error_detail.py.

forge's token estimate counts an image as zero. The proxy runs ``NoCompact``, so
nothing here acts on that estimate.

Applied at image build time. It verifies the exact source text before
rewriting, exits non-zero if forge changed it, and is idempotent via a marker.
"""

from __future__ import annotations

import sys
from pathlib import Path

CODECS_REL = "forge/core/codecs.py"
MARKER = "class ImagePart"

IMPORT_OLD = "from copy import deepcopy\n"
IMPORT_NEW = "from copy import deepcopy\nfrom dataclasses import dataclass, field\n"

HELPER_ANCHOR = "def text_parts(content: Any) -> tuple[list[TextPart], str]:\n"
HELPER = '''@dataclass
class ImagePart(TextPart):
    """An image, as the OpenAI wire block. See patches/forge_image_ingress.py."""

    block: dict[str, Any] = field(default_factory=dict)


def image_part(block: dict) -> ImagePart:
    """An image block of either protocol, as an ImagePart. Raises on one with no image."""
    if block["type"] == "image_url":
        image = block.get("image_url")
        if not isinstance(image, dict) or not image.get("url"):
            raise ValueError("image_url block has no url")
        return ImagePart("", block=deepcopy(block))
    source = block.get("source")
    kind = source.get("type") if isinstance(source, dict) else None
    if kind == "base64" and source.get("data") and source.get("media_type"):
        url = f"data:{source['media_type']};base64,{source['data']}"
    elif kind == "url" and source.get("url"):
        url = source["url"]
    else:
        raise ValueError(f"Unsupported image source: {kind!r}")
    return ImagePart(
        "",
        extras(block, {"type", "source"}),
        block={"type": "image_url", "image_url": {"url": url}},
    )


def anthropic_image(part: ImagePart) -> dict:
    url = part.block["image_url"]["url"]
    source = {"type": "url", "url": url}
    if url.startswith("data:"):
        media_type, data = url[len("data:"):].split(";base64,", 1)
        source = {"type": "base64", "media_type": media_type, "data": data}
    return {**deepcopy(part.extra_fields), "type": "image", "source": source}


'''

INGRESS_OLD = '''                TextPart(block.get("text", ""), extras(block, {"type", "text"}))
            )
        else:
            raise ValueError(f"Unsupported content block kind: {block.get('type')!r}")
'''
INGRESS_NEW = '''                TextPart(block.get("text", ""), extras(block, {"type", "text"}))
            )
        elif block.get("type") in ("image_url", "image"):
            parts.append(image_part(block))
        else:
            raise ValueError(f"Unsupported content block kind: {block.get('type')!r}")
'''

ANTHROPIC_OLD = '''            elif kind == "thinking":
                parts.append(
                    ReasoningPart(
'''
ANTHROPIC_NEW = '''            elif kind == "image":
                parts.append(image_part(block))
            elif kind == "thinking":
                parts.append(
                    ReasoningPart(
'''

RENDER_OLD = '''def render_text(parts: list[TextPart], shape: str):
    if shape == "null":
        return None
    if shape == "blocks":
        return [
            p.text if p.bare else {**p.extra_fields, "type": "text", "text": p.text}
            for p in parts
        ]
'''
RENDER_NEW = '''def render_text(parts: list[TextPart], shape: str, *, anthropic: bool = False):
    if shape == "null":
        return None
    if shape == "blocks":
        return [
            (anthropic_image(p) if anthropic else deepcopy(p.block))
            if isinstance(p, ImagePart)
            else p.text
            if p.bare
            else {**p.extra_fields, "type": "text", "text": p.text}
            for p in parts
        ]
'''

RENDER_ANTHROPIC_OLD = '''        for part in message.parts:
            if isinstance(part, TextPart):
                if (
                    not part.text
'''
RENDER_ANTHROPIC_NEW = '''        for part in message.parts:
            if isinstance(part, ImagePart):
                blocks.append(anthropic_image(part))
            elif isinstance(part, TextPart):
                if (
                    not part.text
'''

RESULT_ANTHROPIC_OLD = '''                        "tool_use_id": part.call_id,
                        "content": render_text(part.content, part.content_shape),
'''
RESULT_ANTHROPIC_NEW = '''                        "tool_use_id": part.call_id,
                        "content": render_text(
                            part.content, part.content_shape, anthropic=True
                        ),
'''

EDITS = [
    (IMPORT_OLD, IMPORT_NEW),
    (HELPER_ANCHOR, HELPER + HELPER_ANCHOR),
    (INGRESS_OLD, INGRESS_NEW),
    (ANTHROPIC_OLD, ANTHROPIC_NEW),
    (RENDER_OLD, RENDER_NEW),
    (RENDER_ANTHROPIC_OLD, RENDER_ANTHROPIC_NEW),
    (RESULT_ANTHROPIC_OLD, RESULT_ANTHROPIC_NEW),
]


def fail(msg: str) -> None:
    print(f"forge_image_ingress: {msg}", file=sys.stderr)
    raise SystemExit(1)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        fail("usage: forge_image_ingress.py <site-packages>")
    path = Path(argv[0]) / CODECS_REL
    if not path.is_file():
        fail(f"{path} not found")
    src = path.read_text()
    if MARKER in src:
        print(f"forge_image_ingress: {CODECS_REL} already patched")
        return 0
    for old, new in EDITS:
        if src.count(old) != 1:
            fail(f"expected exactly one match in {CODECS_REL}, found {src.count(old)}, for:\n{old}"
                 "\nforge changed; re-read it before updating this patch")
        src = src.replace(old, new)
    path.write_text(src)
    print(f"forge_image_ingress: patched {CODECS_REL}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
