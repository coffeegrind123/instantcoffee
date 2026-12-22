#!/usr/bin/env python3
"""Muse follow-ups: short-prompt cache reuse (llama.cpp #35292), deferred tools, dotted tool names.

    LLAMA_URL=... FORGE_URL=... python3 muse_short_tools.py {cache|defer|dotted} [--runs N]

Prints raw evidence per request; draws no conclusion beyond counts.
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../../scripts"))
from probe_lib import post  # noqa: E402

LLAMA = os.environ["LLAMA_URL"]
FORGE = os.environ.get("FORGE_URL", LLAMA)
MODEL = os.environ["MODEL_ALIAS"]


def chat(url, messages, **extra):
    status, body = post(url, "/v1/chat/completions",
                        {"model": MODEL, "messages": messages, **extra}, timeout=600)
    if status != 200:
        return status, str(body)[:300], None
    return status, body["choices"][0]["message"], body


def filler(tokens, tag):
    # ~10 tokens a line; the tag leads so sizes never share a prefix.
    return f"Notes {tag}.\n" + "\n".join(f"Item {i}: the {tag} ledger lists entry {i * 7}." for i in range(tokens // 14))


def cache():
    """Each size: same prompt twice, then a follow-up turn. cache_n should approach the prefix."""
    for size in (300, 1000, 1800, 2600, 6000):
        msgs = [{"role": "user", "content": filler(size, f"s{size}-{os.getpid()}") + "\nReply with one short sentence."}]
        out = []
        for step in ("first", "repeat", "next-turn"):
            if step == "next-turn":
                msgs += [{"role": "assistant", "content": reply["content"], "reasoning_content": reply.get("reasoning_content") or ""},
                         {"role": "user", "content": "And another short sentence."}]
            _, reply, body = chat(LLAMA, msgs, max_tokens=400, chat_template_kwargs={"reasoning_effort": "low"})
            t = body["timings"]
            out.append(f"{step}: cache_n {t.get('cache_n')} prompt_n {t.get('prompt_n')} ({t.get('prompt_ms', 0):.0f} ms)")
        print(f"size~{size}: " + " | ".join(out), flush=True)


FN = {"name": "fetch", "description": "Fetch a URL",
      "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}


def defer():
    """What the rendered prompt says about a deferred tool, against the eager control."""
    for label, tool in (("eager", {"type": "function", "function": FN}),
                        ("on function", {"type": "function", "function": {**FN, "defer_loading": True}}),
                        ("next to type", {"type": "function", "defer_loading": True, "function": FN}),
                        ("namespace", {"type": "namespace", "name": "web", "defer_loading": True, "tools": [FN]})):
        status, body = post(LLAMA, "/apply-template",
                            {"messages": [{"role": "user", "content": "hi"}], "tools": [tool]}, timeout=60)
        lines = [l for l in body.get("prompt", "").splitlines() if '"fetch"' in l] if isinstance(body, dict) else [str(body)[:200]]
        print(f"{label}: HTTP {status} {lines}", flush=True)


def dotted(runs):
    """Tool names with a dot, direct and through forge: structured call, or text?"""
    tools = [{"type": "function", "function": {**FN, "name": n}} for n in ("web.fetch", "files.read")]
    for where, url in (("llama", LLAMA), ("forge", FORGE)):
        for choice in ("auto", "required"):
            calls, text, bad = 0, [], []
            for _ in range(runs):
                st, m, _ = chat(url, [{"role": "user", "content": "Fetch https://example.com/a with your tool."}],
                                tools=tools, tool_choice=choice, max_tokens=1500)
                if st != 200:
                    bad.append(f"{st} {m}")
                elif m.get("tool_calls"):
                    calls += 1
                    bad += [c["function"]["name"] for c in m["tool_calls"] if c["function"]["name"] != "web.fetch"]
                else:
                    text.append((m.get("content") or "")[:120])
            print(f"{where} tool_choice={choice}: {calls}/{runs} structured; text {text}; other {bad}", flush=True)


ap = argparse.ArgumentParser()
ap.add_argument("what", choices=["cache", "defer", "dotted"])
ap.add_argument("--runs", type=int, default=6)
a = ap.parse_args()
dotted(a.runs) if a.what == "dotted" else {"cache": cache, "defer": defer}[a.what]()
