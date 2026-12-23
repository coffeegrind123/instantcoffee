#!/usr/bin/env python3
"""Cut a Qwen MTP head out of its own GGUF, with a smaller draft vocabulary (llama.cpp#29143).

    trim_mtp.py select tokenizer.json 65536 30000 > ids.txt      (needs `tokenizers` below 1.0)
    trim_mtp.py build model.gguf out.gguf < ids.txt              (standard library only)

llama.cpp takes a `d2t` map only from a file without the trunk layers, so the head has to be
a draft file of its own. The output matrix is quantized row by row and a token is one row, so
rows are copied as they are: nothing is requantized, and a kept token scores as before.

`select` takes the first A ids, the first B ids that hold a Chinese character, Chinese
punctuation and the special tokens. Low ids are common tokens, but Qwen has no Chinese below
~95,000, so "the first N" alone would draft none.
"""
import struct, sys

SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
# ggml type: (values per block, bytes per block)
BLOCK = {0: (1, 4), 1: (1, 2), 8: (32, 34), 12: (256, 144), 13: (256, 176), 14: (256, 210), 30: (1, 2)}
GGUF_STRING, GGUF_ARRAY, GGML_I64, ALIGN, CHUNK = 8, 9, 27, 32, 1 << 20
FIRST_SPECIAL, N_IDS = 248044, 248320


def select(tokenizer, a, b):
    from tokenizers import Tokenizer
    tok = Tokenizer.from_file(tokenizer)
    text = [tok.decode([i], skip_special_tokens=False) for i in range(tok.get_vocab_size())]
    cjk = [i for i, s in enumerate(text) if any("\u4e00" <= c <= "\u9fff" for c in s)]
    full = lambda c: "\u3000" <= c <= "\u303f" or "\uff00" <= c <= "\uffef"
    punct = [i for i, s in enumerate(text) if any(map(full, s)) and all(full(c) or c.isspace() for c in s)]
    print("\n".join(map(str, sorted(set(range(a)) | set(cjk[:b]) | set(punct) | set(range(FIRST_SPECIAL, N_IDS))))))


def build(src, dst):
    ids = [int(x) for x in sys.stdin.read().split()]
    assert ids == sorted(set(ids)), "ids must be sorted and distinct"
    with open(src, "rb") as f:
        u32 = lambda: struct.unpack("<I", f.read(4))[0]
        u64 = lambda: struct.unpack("<Q", f.read(8))[0]
        string = lambda: f.read(u64())

        def skip(t):
            if t == GGUF_STRING:
                string()
            elif t == GGUF_ARRAY:
                et, n = u32(), u64()
                if et in SIZES:
                    f.seek(SIZES[et] * n, 1)
                else:
                    for _ in range(n):
                        skip(et)
            else:
                f.seek(SIZES[t], 1)

        assert f.read(4) == b"GGUF"
        version, n_tensors, n_kv = u32(), u64(), u64()
        kv_start, blocks = f.tell(), None
        for _ in range(n_kv):
            key, t = string(), u32()
            assert key != b"general.alignment", "custom alignment is not handled"
            if key.endswith(b".block_count"):
                blocks = u32()
            else:
                skip(t)
        kv_end = f.tell()
        tensors = []
        for _ in range(n_tensors):
            name = string().decode()
            dims = [u64() for _ in range(u32())]
            tensors.append((name, dims, u32(), u64()))
        data = (f.tell() + ALIGN - 1) // ALIGN * ALIGN
        size = lambda dims, t: dims[0] // BLOCK[t][0] * BLOCK[t][1] * (dims[1] if len(dims) > 1 else 1)
        keep = [t for t in tensors if t[0] in ("token_embd.weight", "output_norm.weight", "output.weight") or t[0].startswith(f"blk.{blocks - 1}.")]
        assert any("nextn" in t[0] for t in keep), "this GGUF has no MTP head"
        out = []  # name, dims, type, [(offset, bytes)] or raw bytes
        for name, dims, t, off in keep:
            if name == "output.weight":
                assert ids[-1] < dims[1]
                row, runs = size(dims[:1], t), []
                for i in ids:
                    if runs and runs[-1][0] + runs[-1][1] == data + off + i * row:
                        runs[-1][1] += row
                    else:
                        runs.append([data + off + i * row, row])
                out.append((name, [dims[0], len(ids)], t, runs))
            else:
                out.append((name, dims, t, [[data + off, size(dims, t)]]))
        out.append(("d2t", [len(ids)], GGML_I64, struct.pack(f"<{len(ids)}q", *ids)))
        length = lambda src_: len(src_) if isinstance(src_, bytes) else sum(n for _, n in src_)
        pad = lambda n: -n % ALIGN
        with open(dst, "wb") as o:
            o.write(b"GGUF" + struct.pack("<IQQ", version, len(out), n_kv))
            f.seek(kv_start)
            o.write(f.read(kv_end - kv_start))
            at = 0
            for name, dims, t, s in out:
                o.write(struct.pack("<Q", len(name)) + name.encode() + struct.pack(f"<I{len(dims)}QIQ", len(dims), *dims, t, at))
                at += length(s) + pad(length(s))
            o.write(b"\0" * pad(o.tell()))
            for name, dims, t, s in out:
                if isinstance(s, bytes):
                    o.write(s)
                else:
                    for off, n in s:
                        f.seek(off)
                        while n:
                            b = f.read(min(CHUNK, n))
                            assert b
                            o.write(b)
                            n -= len(b)
                o.write(b"\0" * pad(length(s)))
                print(f"{name} {dims} type {t} {length(s) / 1e6:.1f} MB")


if __name__ == "__main__":
    select(sys.argv[2], int(sys.argv[3]), int(sys.argv[4])) if sys.argv[1] == "select" else build(sys.argv[2], sys.argv[3])
