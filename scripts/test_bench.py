#!/usr/bin/env python3
"""bench.py's cache rule against a fake llama-server.

A template that puts fixed text ahead of the user message (Muse Glimmer's system
preamble) makes every request reuse that prefix, so `cache_n` is never 0 there.
Reusing the template's own prefix is not a cached benchmark; reusing the
nonce-led body is. Run: python3 scripts/test_bench.py
"""
import http.server, json, os, sys, threading, unittest

PREAMBLE = "<|start|>system<|message|>fixed preamble<|end|><|start|>user<|message|>"
PREAMBLE_TOKENS = 12


class Fake(http.server.BaseHTTPRequestHandler):
    cache_n = 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/apply-template":
            out = {"prompt": PREAMBLE + req["messages"][0]["content"] + "<|end|>"}
        elif self.path == "/tokenize":
            n = PREAMBLE_TOKENS if req["content"] == PREAMBLE else 999
            out = {"tokens": list(range(n))}
        else:
            out = {"choices": [{"message": {"content": "x"}}],
                   "timings": {"cache_n": Fake.cache_n, "prompt_n": 100,
                               "prompt_per_second": 1000.0, "predicted_n": 10,
                               "predicted_per_second": 50.0}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class CacheRule(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        os.environ["LLAMA_URL"] = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import bench
        cls.bench = bench

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def run_with(self, cache_n):
        Fake.cache_n = cache_n
        return self.bench.bench_one(256, 0)

    def test_no_reuse_is_not_cached(self):
        self.assertFalse(self.run_with(0).get("cached"))

    def test_template_prefix_reuse_is_not_cached(self):
        self.assertFalse(self.run_with(PREAMBLE_TOKENS).get("cached"))

    def test_reuse_past_the_prefix_is_cached(self):
        self.assertTrue(self.run_with(PREAMBLE_TOKENS + 1).get("cached"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
