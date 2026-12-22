#!/usr/bin/env python3
"""Rescue tool calls a model wrote as ATEM text, the format Meta Muse Glimmer 1.5 emits.

THE GAP (forge-guardrails 0.11.1, read 2026-12-19). When a model's tool call
reaches forge as plain text instead of a structured ``tool_calls`` entry — the
backend's parser did not recognise it, or the model wrote it into content —
``ResponseValidator.validate`` (``guardrails/response_validator.py:38-56``) hands
the text to ``rescue_tool_call`` (``prompts/templates.py:248-292``). That knows
four shapes: forge's prompt JSON, ``name[ARGS]{...}`` rehearsal syntax, Qwen
Coder's ``<function=name><parameter=k>v</parameter></function>`` and Mistral's
``[TOOL_CALLS]name{...}``. Glimmer 1.5 writes a fifth::

    <atem:function_calls>
    <atem:invoke name="TOOL">
    <atem:parameter name="KEY">VALUE</atem:parameter>
    ...
    </atem:invoke>
    </atem:function_calls>

None of the four match it, so the call is lost: with tools on the request the
reply is a validation failure, and with ``FORGE_MAX_RETRIES=0`` it goes straight
to the passthrough branch and reaches the client as TEXT. The agent loop sees
the model "describe" a tool call and nothing runs.

It can also arrive behind llama.cpp's recipient header, leaked into content when
the template's channel framing was not consumed: `` to=TOOL<|message|>`` or
``<|start|>assistant to=TOOL<|message|>`` immediately before the block.

THE FORMAT, as this parser reads it:

* ``name`` attributes are double-quoted.
* A parameter value is the raw text between ``>`` and ``</atem:parameter>``,
  NOT stripped: leading and trailing spaces and newlines are part of a string.
* Lists and objects are JSON text; booleans are ``true``/``false``; ``null``.
* One ``invoke`` per block is normal; several are accepted, in order.

VALUE CONVERSION follows the tool's own JSON Schema when the request carried
one, which is why this patch also threads the schemas into the validator (the
upstream rescue receives tool NAMES only):

* the property's type is ``string`` -> the raw text, always, even when it looks
  like JSON (``"8080"``, ``"true"``, ``"[1]"`` stay strings);
* a declared non-string type (or a list / anyOf / oneOf of types) -> the text is
  decoded as JSON and kept if the decoded value is one of those types;
  otherwise it stays the raw string, so the validator and the tool see what the
  model actually wrote rather than a coerced guess;
* no schema for the property -> ``json.loads`` if it decodes, else the raw text.

WHAT IS REFUSED, and why each is "no call" rather than "a best guess":

* A tool name not in the request's tools. Nothing to check it against, and the
  same rule every other strategy applies.
* A TRUNCATED block: an ``invoke`` or ``parameter`` opened and not closed, or
  stray ATEM markup left over once every complete element is removed. A turn cut
  off at ``max_tokens`` mid-call must not execute a call assembled from part of
  its arguments. If ANY block is malformed, nothing from the text is returned —
  half of a multi-call turn is not the turn the model wrote.
* The one tolerated omission is the OUTER close tag when the text ends right
  after a complete ``</atem:invoke>``: a backend stop sequence of
  ``</atem:function_calls>`` is trimmed from the output it ends, so a complete
  call can legitimately arrive without it.

When the text contains ATEM markup, ATEM is the ONLY strategy tried. The other
four mine the text for fragments — strategy 1 accepts any JSON object with a
"name" key naming a tool — and an object-valued ATEM parameter is exactly such a
fragment. A truncated ATEM block must come back empty, not as a call to some
tool named inside one of its arguments.

THE 500 GATE. ``_is_malformed_tool_call_500`` (``clients/llamafile.py:88-89``)
decides which backend 500s are a model's malformed tool call (retryable) rather
than a real fault, by looking for generated tool-call markup in the body. It
learns ``<atem:function_calls`` / ``<atem:invoke`` here. One exclusion that the
existing two markers do not have: a body that is a chat-template exception
(minja's "While executing" / "Jinja Exception") is NOT matched, because minja
echoes the template source around the failing line, and Glimmer's template
contains this markup literally — a template refusal would otherwise be turned
into a "re-emit your tool call" nudge and its real cause hidden. The rescue of
calls OUT of such a body (``_rescue_tool_calls``) stays Qwen-only; on llama.cpp
builds from b9656 the body no longer carries the generation at all (see the
VERSION BOUNDARY comment above the gate), so a matched ATEM 500 becomes the
generic retry text.

Applied at image build time, like every patch here. It verifies the exact
source text before rewriting, exits non-zero if forge changed it, and is
idempotent via a marker.
"""

from __future__ import annotations

import sys
from pathlib import Path

MARKER = "patches/forge_atem_rescue.py"

TEMPLATES_REL = "forge/prompts/templates.py"
VALIDATOR_REL = "forge/guardrails/response_validator.py"
HANDLER_REL = "forge/proxy/handler.py"
CLIENT_REL = "forge/clients/llamafile.py"

# --- 1. the parser, and strategy 0 in rescue_tool_call ------------------------

PARSER_ANCHOR = "def rescue_tool_call(text: str, available_tools: list[str]) -> list[ToolCallPart]:\n"

PARSER = r'''# ATEM tool-call format (Meta Muse Glimmer 1.5). patches/forge_atem_rescue.py.
#   <atem:function_calls>
#   <atem:invoke name="TOOL">
#   <atem:parameter name="KEY">VALUE</atem:parameter>
#   </atem:invoke>
#   </atem:function_calls>
_ATEM_MARK = "<atem:"
_ATEM_OPEN = "<atem:function_calls>"
_ATEM_CLOSE = "</atem:function_calls>"
_ATEM_INVOKE_RE = re.compile(
    r'<atem:invoke\s+name="([^"]+)"\s*>(.*?)</atem:invoke>', re.DOTALL
)
_ATEM_PARAM_RE = re.compile(
    r'<atem:parameter\s+name="([^"]+)"\s*>(.*?)</atem:parameter>', re.DOTALL
)
# llama.cpp's recipient header, leaked into content ahead of the block:
#   " to=TOOL<|message|>"  or  "<|start|>assistant to=TOOL<|message|>"
_ATEM_HEADER_RE = re.compile(r"(?:<\|start\|>\s*assistant)?\s*to=[^\s<]*\s*<\|message\|>")

_ATEM_UNSET = object()


def _atem_schema_types(schema) -> set[str] | None:
    """The JSON types a property schema allows, or None when it does not say."""
    if not isinstance(schema, dict):
        return None
    declared = schema.get("type")
    if isinstance(declared, str):
        return {declared}
    if isinstance(declared, list) and declared and all(isinstance(t, str) for t in declared):
        return set(declared)
    for key in ("anyOf", "oneOf"):
        options = schema.get(key)
        if isinstance(options, list) and options:
            types: set[str] = set()
            for option in options:
                option_types = _atem_schema_types(option)
                if option_types is None:
                    return None
                types |= option_types
            return types
    return None


def _atem_is_type(value, types: set[str]) -> bool:
    if isinstance(value, bool):
        return "boolean" in types
    if isinstance(value, int):
        return "integer" in types or "number" in types
    if isinstance(value, float):
        return "number" in types
    if isinstance(value, str):
        return "string" in types
    if value is None:
        return "null" in types
    if isinstance(value, list):
        return "array" in types
    if isinstance(value, dict):
        return "object" in types
    return False


def _atem_value(raw: str, schema):
    """Convert one raw ATEM parameter value per its property schema."""
    types = _atem_schema_types(schema)
    if types == {"string"}:
        return raw
    try:
        decoded = json.loads(raw)
    except ValueError:
        decoded = _ATEM_UNSET
    if types is None:
        return raw if decoded is _ATEM_UNSET else decoded
    if decoded is not _ATEM_UNSET and _atem_is_type(decoded, types):
        return decoded
    return raw


def _atem_blocks(text: str) -> list[str] | None:
    """The bodies of every ATEM block, or None if any block is truncated."""
    bodies: list[str] = []
    rest = text
    while True:
        start = rest.find(_ATEM_OPEN)
        if start == -1:
            break
        after = rest[start + len(_ATEM_OPEN):]
        end = after.find(_ATEM_CLOSE)
        if end == -1:
            # No outer close. Accepted only when the text stops right after a
            # complete invoke: a stop sequence of </atem:function_calls> is
            # trimmed from the output it ends.
            last = after.rfind("</atem:invoke>")
            if last == -1 or after[last + len("</atem:invoke>"):].strip():
                return None
            bodies.append(after)
            return bodies
        bodies.append(after[:end])
        rest = after[end + len(_ATEM_CLOSE):]
    return bodies


def _parse_atem_tool_calls(
    text: str,
    available_tools: list[str],
    tool_schemas: dict | None = None,
) -> list[ToolCallPart]:
    """Parse ATEM-format tool calls; empty if any block is malformed or truncated."""
    cleaned = _ATEM_HEADER_RE.sub("", text)
    bodies = _atem_blocks(cleaned)
    if not bodies:
        return []

    found: list[ToolCallPart] = []
    for body in bodies:
        # Every complete invoke removed, nothing but whitespace may be left; an
        # opened-and-unclosed invoke or parameter shows up here as stray markup.
        if _ATEM_INVOKE_RE.sub("", body).strip():
            return []
        for invoke in _ATEM_INVOKE_RE.finditer(body):
            name, inner = invoke.group(1), invoke.group(2)
            if _ATEM_PARAM_RE.sub("", inner).strip():
                return []
            if name not in available_tools:
                continue
            schema = (tool_schemas or {}).get(name)
            properties = schema.get("properties") if isinstance(schema, dict) else None
            if not isinstance(properties, dict):
                properties = {}
            args = {
                key: _atem_value(raw, properties.get(key))
                for key, raw in _ATEM_PARAM_RE.findall(inner)
            }
            found.append(ToolCallPart(name, arguments_from_value(args)))
    return found


'''

RESCUE_OLD = '''def rescue_tool_call(text: str, available_tools: list[str]) -> list[ToolCallPart]:
    """Rescue tool-call parts from visible text after native FC failed.
'''

RESCUE_NEW = '''def rescue_tool_call(
    text: str,
    available_tools: list[str],
    tool_schemas: dict | None = None,
) -> list[ToolCallPart]:
    """Rescue tool-call parts from visible text after native FC failed.

    ``tool_schemas`` (tool name -> input JSON Schema) is optional and only read
    by the ATEM strategy, to convert parameter values by declared type.
    Strategy 0, ATEM, was added by patches/forge_atem_rescue.py.
'''

STRATEGY_OLD = '''    # Strategy 1: existing JSON extraction (handles code fences, embedded JSON)
    found = extract_tool_call(cleaned, available_tools)
'''

STRATEGY_NEW = '''    # Strategy 0: ATEM — <atem:function_calls><atem:invoke name=...>. When the
    # text carries ATEM markup it is the ONLY strategy: the others mine text for
    # fragments, and an object-valued ATEM parameter is one. A truncated block
    # must come back empty. patches/forge_atem_rescue.py.
    if _ATEM_MARK in cleaned:
        return _parse_atem_tool_calls(cleaned, available_tools, tool_schemas)

    # Strategy 1: existing JSON extraction (handles code fences, embedded JSON)
    found = extract_tool_call(cleaned, available_tools)
'''

# --- 2. the validator has to be able to pass the schemas -----------------------

VALIDATOR_INIT_OLD = '''        tool_names: list[str],
        rescue_enabled: bool = True,
        retry_nudge_fn: Callable[[str], str] | None = None,
    ) -> None:
        self.tool_names = tool_names
        self.rescue_enabled = rescue_enabled
        self._retry_nudge_fn = retry_nudge_fn or retry_nudge
'''

VALIDATOR_INIT_NEW = '''        tool_names: list[str],
        rescue_enabled: bool = True,
        retry_nudge_fn: Callable[[str], str] | None = None,
        *,
        tool_schemas: dict | None = None,
    ) -> None:
        self.tool_names = tool_names
        self.rescue_enabled = rescue_enabled
        self._retry_nudge_fn = retry_nudge_fn or retry_nudge
        # Tool name -> input JSON Schema, for rescue strategies that convert
        # values by declared type. Optional. patches/forge_atem_rescue.py.
        self.tool_schemas = tool_schemas
'''

VALIDATOR_CALL_OLD = '''                rescue_tool_call(text, self.tool_names) if self.rescue_enabled else []
'''

VALIDATOR_CALL_NEW = '''                rescue_tool_call(text, self.tool_names, tool_schemas=self.tool_schemas)
                if self.rescue_enabled
                else []
'''

# --- 3. the proxy has the schemas; hand them over ------------------------------

HANDLER_OLD = '''    validator = ResponseValidator(tool_names, rescue_enabled=rescue_enabled)
'''

HANDLER_NEW = '''    validator = ResponseValidator(
        tool_names,
        rescue_enabled=rescue_enabled,
        # patches/forge_atem_rescue.py: rescued values convert by schema type.
        tool_schemas={d.name: d.input_schema for d in tool_definitions},
    )
'''

# --- 4. the malformed-tool-call 500 gate ---------------------------------------

GATE_OLD = '''def _is_malformed_tool_call_500(body: str) -> bool:
    return "<tool_call" in body or "<function=" in body
'''

GATE_NEW = '''def _is_malformed_tool_call_500(body: str) -> bool:
    if "<tool_call" in body or "<function=" in body:
        return True
    # ATEM (Meta Muse Glimmer 1.5). Not when the body is a chat-template
    # exception: minja echoes the template source around the failing line, and
    # that template contains this markup literally. patches/forge_atem_rescue.py.
    if "<atem:function_calls" in body or "<atem:invoke" in body:
        return "Jinja Exception" not in body and "While executing" not in body
    return False
'''


def fail(message: str) -> None:
    print(f"forge_atem_rescue: {message}", file=sys.stderr)
    raise SystemExit(1)


def _apply(path: Path, rel: str, edits: list[tuple[str, str]]) -> None:
    if not path.is_file():
        fail(f"{path} not found — is this a forge install?")
    source = path.read_text()
    if MARKER in source:
        print(f"forge_atem_rescue: {rel} already patched")
        return
    for old, new in edits:
        count = source.count(old)
        if count != 1:
            fail(
                f"expected 1 occurrence of a block in {rel}, found {count}. "
                "forge changed it — re-read the file before shipping."
            )
        source = source.replace(old, new, 1)
    path.write_text(source)
    print(f"forge_atem_rescue: patched {rel} ({len(edits)} site(s))")


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        fail("usage: forge_atem_rescue.py <site-packages-dir>")
    root = Path(argv[0])
    if not root.is_dir():
        fail(f"{root} is not a directory")

    templates = root / TEMPLATES_REL
    if templates.is_file():
        # The parser uses these by name at module scope. Checked, not assumed.
        src = templates.read_text()
        for name in ("import json", "import re", "arguments_from_value", "ToolCallPart"):
            if name not in src:
                fail(f"{TEMPLATES_REL} does not reference {name!r} — the parser would NameError")

    _apply(templates, TEMPLATES_REL, [
        (PARSER_ANCHOR, PARSER + PARSER_ANCHOR),
        (RESCUE_OLD, RESCUE_NEW),
        (STRATEGY_OLD, STRATEGY_NEW),
    ])
    _apply(root / VALIDATOR_REL, VALIDATOR_REL, [
        (VALIDATOR_INIT_OLD, VALIDATOR_INIT_NEW),
        (VALIDATOR_CALL_OLD, VALIDATOR_CALL_NEW),
    ])
    _apply(root / HANDLER_REL, HANDLER_REL, [(HANDLER_OLD, HANDLER_NEW)])
    _apply(root / CLIENT_REL, CLIENT_REL, [(GATE_OLD, GATE_NEW)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
