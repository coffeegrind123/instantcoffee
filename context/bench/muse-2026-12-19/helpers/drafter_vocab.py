#!/usr/bin/env python3
"""Which target tokens can a reduced-vocabulary drafter propose?

    drafter_vocab.py extract <drafter.gguf> > d2t.bin
    drafter_vocab.py report d2t.bin tokenizer.json zh=a.md en=b.md ...

`extract` needs only the standard library, so it runs in any container that sees the
models folder. `report` needs the `tokenizers` package below 1.0. A token outside the map ends the
draft there, so the share of a text's tokens that is covered matters more than the count.
"""
import array, struct, sys

SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
GGUF_STRING, GGUF_ARRAY, GGML_I64 = 8, 9, 27


def extract(path):
    with open(path, "rb") as f:
        u32 = lambda: struct.unpack("<I", f.read(4))[0]
        u64 = lambda: struct.unpack("<Q", f.read(8))[0]
        string = lambda: f.read(u64())

        def value(t):
            if t == GGUF_STRING:
                return string()
            if t == GGUF_ARRAY:
                et, n = u32(), u64()
                if et in SIZES:
                    return f.read(SIZES[et] * n)
                return [value(et) for _ in range(n)]
            return f.read(SIZES[t])

        assert f.read(4) == b"GGUF", "not a GGUF"
        u32()
        n_tensors, n_kv = u64(), u64()
        align = 32
        for _ in range(n_kv):
            key, t = string(), u32()
            v = value(t)
            if key == b"general.alignment":
                align = struct.unpack("<I", v)[0]
        found = None
        for _ in range(n_tensors):
            name, dims = string(), [u64() for _ in range(u32())]
            t, off = u32(), u64()
            if name == b"d2t":
                found = (dims, t, off)
        if not found:
            sys.exit("no d2t tensor: this drafter has the full vocabulary")
        dims, t, off = found
        assert t == GGML_I64, f"d2t has type {t}"
        f.seek((f.tell() + align - 1) // align * align + off)
        sys.stdout.buffer.write(f.read(8 * dims[0]))


def report(d2t, tokenizer, texts):
    from tokenizers import Tokenizer
    ids = array.array("q", open(d2t, "rb").read())
    tok = Tokenizer.from_file(tokenizer)
    have, n = set(ids), tok.get_vocab_size()
    print(f"map: {len(ids)} rows, {len(have)} distinct, ids {min(ids)}..{max(ids)}; target vocabulary {n}")
    cjk = lambda s: any("\u4e00" <= c <= "\u9fff" for c in s)
    kinds = {"chinese": cjk, "ascii": lambda s: s.isascii(), "other": lambda s: not s.isascii() and not cjk(s)}
    text = [tok.decode([i], skip_special_tokens=False) for i in range(n)]
    for k, test in kinds.items():
        all_ = [i for i in range(n) if test(text[i])]
        print(f"  {k:8} {sum(i in have for i in all_):7} of {len(all_):7} ({100 * sum(i in have for i in all_) / len(all_):.1f}%)")
    for spec in texts:
        name, path = spec.split("=", 1)
        enc = tok.encode(open(path, encoding="utf-8").read(), add_special_tokens=False).ids
        zh = [i for i in enc if cjk(text[i])]
        line = f"{name}: {100 * sum(i in have for i in enc) / len(enc):.2f}% of {len(enc)} tokens covered"
        if zh:
            line += f"; Chinese ones {100 * sum(i in have for i in zh) / len(zh):.2f}% of {len(zh)}"
        print(line)


if __name__ == "__main__":
    if sys.argv[1] == "extract":
        extract(sys.argv[2])
    else:
        report(sys.argv[2], sys.argv[3], sys.argv[4:])
