"""Tasks 1-4. A task is a CORRECT package, a list of bugs (text replacements that break it) and hidden checks."""

BILLING = dict(
    name="billing",
    issue="Customers in Kuwait see wrong amounts on receipts, and one shared bill of 1.00 split by usage gave the odd cent to the wrong person.",
    files={
"SPEC.md": """# billing

Amounts are integers in minor units. Currencies have 0 (JPY), 2 (USD, EUR) or 3 (KWD) decimals.

- `to_minor(amount, currency)`: int, str or Decimal to minor units, ties to even.
- `fmt(minor, currency)`: `"12.05 USD"`, `"7 JPY"`, `"1.005 KWD"`, `"-1.50 USD"`.
- `div_half_even(n, d)`: n/d as an integer, ties to even, for negative n too.
- `allocate(total, weights)`: integer shares that sum to `total` exactly. Each share is the floor of its exact
  share; the units left over go to the largest fractional remainders, ties to the earlier index. A negative total is
  the mirror image of the positive one. No weights, a negative weight, or all-zero weights raise ValueError.
- `Invoice(currency, lines, discount=0)`: a line is `{"qty", "unit", "rate"}`, rate in basis points. The invoice
  keeps its own copy of the lines. The discount is spread over the lines with `allocate`, weighted by gross.
  Tax is worked out once per distinct rate, on the summed net of that rate's lines, rounded half-even.
- `refund(amount)`: must be positive, and all refunds together may not exceed `total()`; otherwise ValueError and
  nothing changes. Returns what is still refundable.
""",
"billing/__init__.py": "from .currency import to_minor, fmt, div_half_even\nfrom .split import allocate\nfrom .invoice import Invoice\n",
"billing/currency.py": '''from decimal import Decimal, ROUND_HALF_EVEN, ROUND_HALF_UP

EXPONENT = {"USD": 2, "EUR": 2, "JPY": 0, "KWD": 3}


def to_minor(amount, currency):
    exponent = EXPONENT[currency]
    scaled = Decimal(str(amount)).scaleb(exponent)
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def fmt(minor, currency):
    exponent = EXPONENT[currency]
    sign = "-" if minor < 0 else ""
    minor = abs(minor)
    if exponent == 0:
        return f"{sign}{minor} {currency}"
    whole, part = divmod(minor, 10 ** exponent)
    return f"{sign}{whole}.{part:0{exponent}d} {currency}"


def div_half_even(n, d):
    q, r = divmod(n, d)
    if 2 * r > d or (2 * r == d and q % 2):
        q += 1
    return q
''',
"billing/split.py": '''def allocate(total, weights):
    if not weights or any(w < 0 for w in weights) or sum(weights) == 0:
        raise ValueError("weights must be non-negative and not all zero")
    if total < 0:
        return [-share for share in allocate(-total, weights)]
    whole = sum(weights)
    shares = [total * w // whole for w in weights]
    left = total - sum(shares)
    order = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % whole), i))
    for i in order[:left]:
        shares[i] += 1
    return shares
''',
"billing/invoice.py": '''from .currency import div_half_even
from .split import allocate


class Invoice:
    def __init__(self, currency, lines, discount=0):
        self.currency = currency
        self.lines = [dict(line) for line in lines]
        self.discount = discount
        self.refunded = 0

    def net_lines(self):
        gross = [line["qty"] * line["unit"] for line in self.lines]
        if not self.discount:
            return gross
        return [g - cut for g, cut in zip(gross, allocate(self.discount, gross))]

    def tax(self):
        by_rate = {}
        for line, net in zip(self.lines, self.net_lines()):
            by_rate[line["rate"]] = by_rate.get(line["rate"], 0) + net
        return sum(div_half_even(net * rate, 10000) for rate, net in by_rate.items())

    def total(self):
        return sum(self.net_lines()) + self.tax()

    def refund(self, amount):
        if amount <= 0 or self.refunded + amount > self.total():
            raise ValueError("refund out of range")
        self.refunded += amount
        return self.total() - self.refunded
''',
    },
    bugs=[
        [("billing/currency.py", "rounding=ROUND_HALF_EVEN)", "rounding=ROUND_HALF_UP)")],
        [("billing/currency.py", "{part:0{exponent}d}", "{part:02d}")],
        [("billing/currency.py", '    sign = "-" if minor < 0 else ""\n    minor = abs(minor)\n', '    sign = ""\n')],
        [("billing/currency.py", "(2 * r == d and q % 2)", "2 * r == d")],
        [("billing/split.py", "for i in order[:left]", "for i in range(left)")],
        [("billing/split.py", "    if total < 0:\n        return [-share for share in allocate(-total, weights)]\n", "")],
        [("billing/invoice.py", "[dict(line) for line in lines]", "lines")],
        [("billing/invoice.py", "return sum(div_half_even(net * rate, 10000) for rate, net in by_rate.items())",
          'return sum(div_half_even(net * line["rate"], 10000) for line, net in zip(self.lines, self.net_lines()))')],
        [("billing/invoice.py", "self.refunded + amount > self.total()", "amount > self.total()")],
    ],
    checks='''
from billing import *
def raises(f, *a):
    try: f(*a)
    except ValueError: return True
    return False
def check_minor(): assert [to_minor("1.005","USD"),to_minor("1.015","USD"),to_minor("2.5","JPY"),to_minor("1.0015","KWD"),to_minor(3,"KWD")]==[100,102,2,1002,3000]
def check_fmt_kwd(): assert fmt(1005,"KWD")=="1.005 KWD" and fmt(12034,"KWD")=="12.034 KWD" and fmt(5,"KWD")=="0.005 KWD"
def check_fmt_neg(): assert fmt(-150,"USD")=="-1.50 USD" and fmt(-5,"USD")=="-0.05 USD" and fmt(-7,"JPY")=="-7 JPY"
def check_div(): assert [div_half_even(5,2),div_half_even(7,2),div_half_even(-5,2),div_half_even(-7,2),div_half_even(8,3)]==[2,4,-2,-4,3]
def check_alloc(): assert allocate(100,[1,1,1])==[34,33,33] and allocate(100,[1,2,4])==[14,29,57] and allocate(10,[0,3,3])==[0,5,5]
def check_alloc_neg(): assert allocate(-100,[1,2,4])==[-14,-29,-57] and allocate(-1,[1,1])==[-1,0]
def check_alloc_bad(): assert raises(allocate,1,[]) and raises(allocate,1,[0,0]) and raises(allocate,1,[2,-1])
def check_copy():
    l=[{"qty":1,"unit":100,"rate":0}]; i=Invoice("USD",l); l[0]["unit"]=999; l.append(l[0]); assert i.total()==100
def check_tax_group():
    i=Invoice("USD",[{"qty":1,"unit":3,"rate":1000}]*5); assert i.tax()==2, i.tax()
def check_tax_mixed():
    i=Invoice("USD",[{"qty":2,"unit":505,"rate":2000},{"qty":1,"unit":333,"rate":500}],discount=100); assert i.net_lines()==[935,308] and i.tax()==202 and i.total()==1445
def check_refund():
    i=Invoice("USD",[{"qty":1,"unit":100,"rate":0}]); assert i.refund(60)==40 and raises(i.refund,41) and raises(i.refund,0) and i.refund(40)==0
''')

CONFIG = dict(
    name="config",
    issue="Loading the config from another working directory fails to find includes, and two services that share a base file started seeing each other's settings.",
    files={
"SPEC.md": """# layered config

`load(path, env)` reads a JSON object and returns the final dict.

- `"include"` is a list of paths, relative to the file that names them. Includes are merged in order, later over
  earlier, then the file's own keys go on top. `include` itself is not in the result.
- A file that includes itself, directly or through others, raises ConfigError. The same file reached twice by
  different routes is fine.
- `merge(base, top)` returns a new dict and never changes or shares mutable data with its arguments. Dicts merge
  recursively, anything else replaces. A null in `top` removes the key. A key ending in `+` appends its list to the
  base list of the same name without the plus; with no base list it becomes that list.
- Interpolation runs once, after all merging, on every string at any depth, lists included. `${NAME}` is the
  variable; `${NAME:-text}` falls back to `text` when it is unset OR empty. `$${` is a literal `${`.
  Text that came from a variable is not interpolated again.
- An unset variable without a fallback raises ConfigError naming the dotted location, e.g. `db.hosts.1`.
""",
"layered/__init__.py": "from .errors import ConfigError\nfrom .loader import load\nfrom .merge import merge\nfrom .interp import interpolate\n",
"layered/errors.py": "class ConfigError(Exception):\n    pass\n",
"layered/loader.py": '''import json
import os

from .errors import ConfigError
from .interp import interpolate
from .merge import merge


def _read(path, active):
    path = os.path.realpath(path)
    if path in active:
        raise ConfigError("include cycle: " + " -> ".join(active + [path]))
    with open(path, encoding="utf-8") as f:
        own = json.load(f)
    result = {}
    for name in own.pop("include", []):
        child = os.path.join(os.path.dirname(path), name)
        result = merge(result, _read(child, active + [path]))
    return merge(result, own)


def load(path, env):
    return interpolate(_read(path, []), env)
''',
"layered/merge.py": '''from copy import deepcopy


def merge(base, top):
    result = deepcopy(base)
    for key, value in top.items():
        if key.endswith("+") and isinstance(value, list):
            name = key[:-1]
            old = result.get(name)
            result[name] = (old if isinstance(old, list) else []) + deepcopy(value)
        elif value is None:
            result.pop(key, None)
        elif isinstance(value, dict):
            old = result.get(key)
            result[key] = merge(old if isinstance(old, dict) else {}, value)
        else:
            result[key] = deepcopy(value)
    return result
''',
"layered/interp.py": '''import re

from .errors import ConfigError

TOKEN = re.compile(r"\\$\\$\\{|\\$\\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\\}")


def _expand(text, env, where):
    def one(match):
        if match.group(0) == "$${":
            return "${"
        name, fallback = match.group(1), match.group(2)
        value = env.get(name)
        if fallback is not None:
            return value or fallback
        if value is None:
            raise ConfigError(f"{where}: {name} is not set")
        return value

    return TOKEN.sub(one, text)


def interpolate(value, env, where=""):
    if isinstance(value, str):
        return _expand(value, env, where)
    if isinstance(value, dict):
        return {k: interpolate(v, env, f"{where}.{k}" if where else k) for k, v in value.items()}
    if isinstance(value, list):
        return [interpolate(v, env, f"{where}.{i}" if where else str(i)) for i, v in enumerate(value)]
    return value
''',
    },
    bugs=[
        [("layered/loader.py", "os.path.join(os.path.dirname(path), name)", "name")],
        [("layered/loader.py", "_read(child, active + [path])", "_read(child, active)"),
         ("layered/loader.py", "    with open(path", "    active.append(path)\n    with open(path")],
        [("layered/loader.py", "result = merge(result, _read(child, active + [path]))", "result = merge(_read(child, active + [path]), result)")],
        [("layered/merge.py", "result = deepcopy(base)", "result = dict(base)")],
        [("layered/merge.py", "            result[key] = deepcopy(value)", "            result[key] = value")],
        [("layered/merge.py", "            result.pop(key, None)", "            result[key] = None")],
        [("layered/merge.py", "merge(old if isinstance(old, dict) else {}, value)", "merge(old, value) if isinstance(old, dict) else value")],
        [("layered/interp.py", "return value or fallback", "return fallback if value is None else value")],
        [("layered/interp.py", "    return TOKEN.sub(one, text)", "    out = TOKEN.sub(one, text)\n    return _expand(out, env, where) if TOKEN.search(out) and out != text else out")],
        [("layered/interp.py", 'f"{where}.{i}" if where else str(i)', "where")],
    ],
    checks='''
import json, os, tempfile
from layered import *
def tree(files):
    d=tempfile.mkdtemp()
    for n,c in files.items():
        p=os.path.join(d,n); os.makedirs(os.path.dirname(p),exist_ok=True); open(p,"w").write(json.dumps(c))
    return d
def err(f,*a):
    try: f(*a)
    except ConfigError as e: return str(e)
    return None
def check_relative():
    d=tree({"a/main.json":{"include":["../b/base.json"],"x":1},"b/base.json":{"include":["deep/c.json"],"y":2},"b/deep/c.json":{"z":3}})
    os.chdir("/"); assert load(d+"/a/main.json",{})=={"x":1,"y":2,"z":3}
def check_order():
    d=tree({"m":{"include":["1","2"],"own":"m"},"1":{"v":1,"own":1},"2":{"v":2,"own":2}}); os.chdir(d); assert load("m",{})=={"v":2,"own":"m"}
def check_cycle():
    d=tree({"a":{"include":["b"]},"b":{"include":["a"]},"s":{"include":["s"]}}); os.chdir(d); assert err(load,d+"/a",{}) and err(load,d+"/s",{})
def check_diamond():
    d=tree({"m":{"include":["l","r"]},"l":{"include":["base"],"l":1},"r":{"include":["base"],"r":1},"base":{"b":1}}); os.chdir(d); assert load(d+"/m",{})=={"b":1,"l":1,"r":1}
def check_no_alias_base():
    b={"a":{"n":[1]},"k":{"q":1}}; r=merge(b,{"z":1}); r["a"]["n"].append(2); r["k"]["q"]=9; assert b=={"a":{"n":[1]},"k":{"q":1}}
def check_no_alias_top():
    t={"n":[1,{"d":[]}],"p":{"q":[1]}}; r=merge({},t); r["n"][1]["d"].append(2); r["p"]["q"].append(2); assert t=={"n":[1,{"d":[]}],"p":{"q":[1]}}
def check_null(): assert merge({"a":1,"b":{"c":1,"d":2}},{"a":None,"b":{"c":None},"zz":None})=={"b":{"d":2}}
def check_null_new_dict(): assert merge({},{"a":{"b":None,"c":1,"l+":[1]}})=={"a":{"c":1,"l":[1]}} and merge({"a":3},{"a":{"b":None}})=={"a":{}}
def check_append(): assert merge({"l":[1],"s":5},{"l+":[2],"n+":[3],"s+":[4]})=={"l":[1,2],"n":[3],"s":[4]}
def check_fallback(): assert interpolate("${A:-x}/${B:-y}/${C:-}",{"A":"","B":"b"})=="x/b/"
def check_escape(): assert interpolate("$${A} ${A} $5",{"A":"v"})=="${A} v $5"
def check_once(): assert interpolate("${A}",{"A":"${B}","B":"no"})=="${B}" and interpolate("x${A:-q}",{"A":"$${Z}"})=="x$${Z}"
def check_empty_ok(): assert interpolate({"a":["${E}",1,None,True]},{"E":""})=={"a":["",1,None,True]}
def check_where():
    e=err(interpolate,{"db":{"hosts":["ok","${NOPE}"]}},{}); assert e and "db.hosts.1" in e
''')

CACHE = dict(
    name="cache",
    issue="After a backend error one key hangs forever for some callers, and a slow lookup for one key blocks every other key.",
    files={
"SPEC.md": """# TTL cache

`TTLCache(maxsize, ttl, clock=time.monotonic)`; safe to use from many threads.

- An entry is gone once `ttl` seconds have passed: at exactly `ttl` it is already expired. `set(key, value, ttl=None)`
  can give one entry its own ttl.
- `get(key, default=None)` counts as a use of the entry. `peek` returns the same thing but does not count as a use.
- When a NEW key needs room, expired entries are dropped first; only if the cache is still full does the least
  recently used entry go. Setting an existing key never evicts anything, and counts as a use.
- `get_or_compute(key, fn)`: on a miss, exactly one caller runs `fn()`, and callers that arrive meanwhile wait for that
  result. None is a real value and is cached. If `fn` raises, the caller and all waiters get that exception, nothing
  is cached, and the next call tries again. A running `fn` does not block work on other keys, and `fn` may itself use
  the cache for other keys.
- `invalidate(key)` drops the entry. If a compute for that key is running, its callers still get the result, but
  it is not stored, and a call that starts after the invalidate runs `fn` afresh.
- `len(cache)` counts live entries only.
""",
"ttlcache/__init__.py": "from .cache import TTLCache\n",
"ttlcache/store.py": '''from collections import OrderedDict


class Store:
    """Entries in least-recently-used order. Not locked: the cache does that."""

    def __init__(self, maxsize, clock):
        self.maxsize = maxsize
        self.clock = clock
        self.data = OrderedDict()

    def live(self, key):
        entry = self.data.get(key)
        return entry is not None and self.clock() < entry[1]

    def read(self, key, touch):
        if not self.live(key):
            self.data.pop(key, None)
            raise KeyError(key)
        if touch:
            self.data.move_to_end(key)
        return self.data[key][0]

    def purge(self):
        for key in [k for k in self.data if not self.live(k)]:
            del self.data[key]

    def write(self, key, value, ttl):
        if key not in self.data and len(self.data) >= self.maxsize:
            self.purge()
            while len(self.data) >= self.maxsize:
                self.data.popitem(last=False)
        self.data[key] = (value, self.clock() + ttl)
        self.data.move_to_end(key)

    def drop(self, key):
        self.data.pop(key, None)
''',
"ttlcache/cache.py": '''import threading
import time

from .store import Store


class _Flight:
    def __init__(self):
        self.done = threading.Event()
        self.value = None
        self.error = None


class TTLCache:
    def __init__(self, maxsize, ttl, clock=time.monotonic):
        self.ttl = ttl
        self._store = Store(maxsize, clock)
        self._lock = threading.Lock()
        self._flights = {}

    def _read(self, key, default, touch):
        with self._lock:
            try:
                return self._store.read(key, touch)
            except KeyError:
                return default

    def get(self, key, default=None):
        return self._read(key, default, True)

    def peek(self, key, default=None):
        return self._read(key, default, False)

    def set(self, key, value, ttl=None):
        with self._lock:
            self._store.write(key, value, self.ttl if ttl is None else ttl)

    def invalidate(self, key):
        with self._lock:
            self._store.drop(key)
            self._flights.pop(key, None)

    def __len__(self):
        with self._lock:
            self._store.purge()
            return len(self._store.data)

    def get_or_compute(self, key, fn):
        with self._lock:
            try:
                return self._store.read(key, True)
            except KeyError:
                pass
            flight = self._flights.get(key)
            leader = flight is None
            if leader:
                flight = self._flights[key] = _Flight()
        if not leader:
            flight.done.wait()
            if flight.error is not None:
                raise flight.error
            return flight.value
        try:
            flight.value = fn()
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._lock:
                if self._flights.get(key) is flight:
                    del self._flights[key]
                    if flight.error is None:
                        self._store.write(key, flight.value, self.ttl)
            flight.done.set()
        return flight.value
''',
    },
    bugs=[
        [("ttlcache/store.py", "self.clock() < entry[1]", "self.clock() <= entry[1]")],
        [("ttlcache/store.py", "        if touch:\n            self.data.move_to_end(key)\n", "        self.data.move_to_end(key)\n")],
        [("ttlcache/store.py", "            self.purge()\n            while", "            while")],
        [("ttlcache/store.py", "if key not in self.data and len(self.data)", "if len(self.data)")],
        [("ttlcache/store.py", "        self.data[key] = (value, self.clock() + ttl)\n        self.data.move_to_end(key)\n", "        self.data[key] = (value, self.clock() + ttl)\n")],
        [("ttlcache/cache.py", "self.ttl if ttl is None else ttl", "self.ttl")],
        [("ttlcache/cache.py", "            self._store.drop(key)\n            self._flights.pop(key, None)\n", "            self._store.drop(key)\n")],
        [("ttlcache/cache.py", "            self._store.purge()\n            return", "            return")],
        [("ttlcache/cache.py", '''        try:
            flight.value = fn()
        except BaseException as exc:
            flight.error = exc
            raise
        finally:
            with self._lock:
                if self._flights.get(key) is flight:
                    del self._flights[key]
                    if flight.error is None:
                        self._store.write(key, flight.value, self.ttl)
            flight.done.set()
''', '''        with self._lock:
            flight.value = fn()
            if self._flights.get(key) is flight:
                del self._flights[key]
                self._store.write(key, flight.value, self.ttl)
        flight.done.set()
''')],
    ],
    checks='''
import threading, time
from ttlcache import TTLCache
class Clock:
    t=0.0
    def __call__(self): return self.t
def mk(n=3,ttl=10): c=Clock(); return TTLCache(n,ttl,c),c
def bg(f):
    out={}
    def run():
        try: out["v"]=f()
        except Exception as e: out["e"]=e
    t=threading.Thread(target=run,daemon=True); t.start(); return t,out
def check_boundary():
    k,c=mk(); k.set("a",1); c.t=9.99; assert k.get("a")==1; c.t=10; assert k.get("a","x")=="x"
def check_own_ttl():
    k,c=mk(); k.set("a",1,ttl=2); k.set("b",1,ttl=50); c.t=3; assert k.get("a") is None; c.t=40; assert k.get("b")==1
def check_peek():
    k,c=mk(2); k.set("a",1); k.set("b",2); assert k.peek("a")==1; k.set("c",3); assert k.peek("a") is None and k.peek("b")==2
def check_get_use():
    k,c=mk(2); k.set("a",1); k.set("b",2); k.get("a"); k.set("c",3); assert k.peek("a")==1 and k.peek("b") is None
def check_expired_first():
    k,c=mk(2); k.set("a",1,ttl=100); k.set("b",2,ttl=1); c.t=5; k.set("c",3); assert k.peek("a")==1 and k.peek("c")==3
def check_overwrite():
    k,c=mk(2); k.set("a",1); k.set("b",2); k.set("a",9); assert k.peek("b")==2 and k.peek("a")==9; k.set("c",3); assert k.peek("a")==9 and k.peek("b") is None
def check_overwrite_newest():
    k,c=mk(2); k.set("a",1); k.set("b",2); k.set("b",3); assert k.peek("a")==1 and k.peek("b")==3
def check_len():
    k,c=mk(); k.set("a",1,ttl=1); k.set("b",1); c.t=2; assert len(k)==1
def check_none():
    k,c=mk(); n=[]; f=lambda: n.append(1); k.get_or_compute("a",f); k.get_or_compute("a",f); assert len(n)==1
def check_single():
    k,_=mk(); n=[]; go=threading.Event()
    def f(): n.append(1); go.wait(5); return 7
    r=[bg(lambda: k.get_or_compute("a",f)) for _ in range(6)]; time.sleep(.2); go.set()
    for t,o in r: t.join(5); assert o.get("v")==7
    assert len(n)==1
def check_error():
    k,_=mk(); go=threading.Event(); n=[]
    def f(): n.append(1); go.wait(5); raise RuntimeError("x")
    r=[bg(lambda: k.get_or_compute("a",f)) for _ in range(3)]; time.sleep(.2); go.set()
    for t,o in r: t.join(3); assert isinstance(o.get("e"),RuntimeError)
    assert len(n)==1
    t,o=bg(lambda: k.get_or_compute("a",lambda: 5)); t.join(3); assert o.get("v")==5
def check_other_keys():
    k,_=mk(); go=threading.Event(); t,o=bg(lambda: k.get_or_compute("a",lambda: go.wait(6))); time.sleep(.1)
    t2,o2=bg(lambda: (k.set("b",1),k.get("b"),k.get_or_compute("c",lambda:3))[2]); t2.join(2); ok=o2.get("v")==3; go.set(); assert ok
def check_nested():
    k,_=mk(); t,o=bg(lambda: k.get_or_compute("a",lambda: k.get_or_compute("b",lambda: 2)+1)); t.join(3); assert o.get("v")==3 and k.peek("b")==2
def check_invalidate_running():
    k,_=mk(); go=threading.Event(); t,o=bg(lambda: k.get_or_compute("a",lambda: go.wait(5) and "old")); time.sleep(.1); k.invalidate("a")
    t2,o2=bg(lambda: k.get_or_compute("a",lambda: "new")); t2.join(2); assert o2.get("v")=="new"; go.set(); t.join(3); assert o.get("v")=="old" and k.peek("a")=="new"
''')

PATCH = dict(
    name="patch",
    issue="Applying a patch with several hunks sometimes corrupts the file, and a patch that fails half way leaves some files already changed.",
    files={
"SPEC.md": r"""# patcher

`apply_patch(files, diff)` takes `{path: text}` and a unified diff and returns a new dict. The input is never changed. If any hunk
of any file cannot be applied, PatchError is raised (so nothing is half applied).

- Paths come from the `---`/`+++` lines, without a leading `a/` or `b/`. Text after a tab on those lines is ignored.
  `/dev/null` as the old side creates a file, which must not exist yet; as the new side it deletes the file.
- In `@@ -l,n +l,n @@` a missing count means 1. The counts, not the look of a line, decide where a hunk ends: a removed line whose
  text is `-- x` shows up as `--- x` and is still part of the hunk.
- Hunks apply in order. A hunk is tried first where its header says, shifted by how far the previous hunk of the same file ended
  up from its own header position plus the lines earlier hunks added or removed. If it does not match there, the nearest matching
  position is used, the earlier one on a tie, but never above the end of the previous hunk. A hunk with old count 0 inserts
  AFTER its old line number and needs no match.
- `\ No newline at end of file` applies to the line above it. A file's final newline is part of its content: the result has or lacks
  one exactly as the patch says, and an old line only matches if its newline state is the same.
- Line endings are content. A CRLF file keeps its CRLF; lines are split on `\n` only.
""",
"patcher/__init__.py": "from .errors import PatchError\nfrom .apply import apply_patch\n",
"patcher/errors.py": "class PatchError(Exception):\n    pass\n",
"patcher/parse.py": '''import re
from dataclasses import dataclass, field

from .errors import PatchError

HEADER = re.compile(r"@@ -(\\d+)(?:,(\\d+))? \\+(\\d+)(?:,(\\d+))? @@")


@dataclass
class Hunk:
    old_start: int
    old_count: int
    new_count: int
    old: list = field(default_factory=list)
    new: list = field(default_factory=list)


@dataclass
class FilePatch:
    old_path: str
    new_path: str
    hunks: list = field(default_factory=list)


def _path(line):
    name = line[4:].rstrip("\\n").split("\\t")[0]
    return name[2:] if name[:2] in ("a/", "b/") else name


def _count(text):
    return 1 if text is None else int(text)


def split_lines(text):
    lines = text.split("\\n")
    last = lines.pop()
    lines = [line + "\\n" for line in lines]
    return lines + [last] if last else lines


def parse(diff):
    lines = split_lines(diff)
    patches = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            patches.append(FilePatch(_path(line), _path(lines[i + 1])))
            i += 2
            continue
        match = HEADER.match(line)
        if not match:
            i += 1
            continue
        if not patches:
            raise PatchError("hunk before any file header")
        hunk = Hunk(int(match[1]), _count(match[2]), _count(match[4]))
        i += 1
        while len(hunk.old) < hunk.old_count or len(hunk.new) < hunk.new_count or (
            i < len(lines) and lines[i].startswith("\\\\")
        ):
            if i >= len(lines):
                raise PatchError("hunk is cut short")
            mark, text = lines[i][:1], lines[i][1:]
            if mark == "\\\\":
                for side in sides:
                    side[-1] = side[-1][:-1]
            else:
                sides = {" ": (hunk.old, hunk.new), "-": (hunk.old,), "+": (hunk.new,)}.get(mark)
                if sides is None:
                    raise PatchError(f"bad hunk line: {lines[i]!r}")
                for side in sides:
                    side.append(text)
            i += 1
        patches[-1].hunks.append(hunk)
    return patches
''',
"patcher/apply.py": '''from .errors import PatchError
from .parse import parse, split_lines


def _find(lines, old, want, floor):
    last = len(lines) - len(old)
    for distance in range(len(lines) + 1):
        for at in (want - distance, want + distance):
            if floor <= at <= last and lines[at:at + len(old)] == old:
                return at
    raise PatchError("hunk does not match")


def _apply_hunks(text, hunks):
    lines = split_lines(text)
    shift = 0
    floor = 0
    for hunk in hunks:
        start = hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1
        want = start + shift
        if hunk.old_count == 0:
            at = want
            if not floor <= at <= len(lines):
                raise PatchError("insert is outside the file")
        else:
            at = _find(lines, hunk.old, want, floor)
        lines[at:at + len(hunk.old)] = hunk.new
        shift = at - start + len(hunk.new) - len(hunk.old)
        floor = at + len(hunk.new)
    return "".join(lines)


def apply_patch(files, diff):
    result = dict(files)
    for patch in parse(diff):
        if patch.old_path == "/dev/null":
            if patch.new_path in result:
                raise PatchError(f"{patch.new_path} already exists")
            result[patch.new_path] = _apply_hunks("", patch.hunks)
            continue
        if patch.old_path not in result:
            raise PatchError(f"{patch.old_path} is missing")
        text = _apply_hunks(result.pop(patch.old_path), patch.hunks)
        if patch.new_path != "/dev/null":
            result[patch.new_path] = text
    return result
''',
    },
    bugs=[
        [("patcher/parse.py", 'line[4:].rstrip("\\n").split("\\t")[0]', 'line[4:].rstrip("\\n")')],
        [("patcher/parse.py", "return 1 if text is None else int(text)", "return 0 if text is None else int(text)")],
        [("patcher/parse.py", '            mark, text = lines[i][:1], lines[i][1:]\n', '            if lines[i].startswith("--- "):\n                break\n            mark, text = lines[i][:1], lines[i][1:]\n')],
        [("patcher/parse.py", "                for side in sides:\n                    side[-1] = side[-1][:-1]\n", "                pass\n")],
        [("patcher/parse.py", '    lines = text.split("\\n")\n    last = lines.pop()\n    lines = [line + "\\n" for line in lines]\n    return lines + [last] if last else lines\n', "    return text.splitlines(True)\n")],
        [("patcher/apply.py", "        shift = at - start + len(hunk.new) - len(hunk.old)", "        shift = at - start")],
        [("patcher/apply.py", "for at in (want - distance, want + distance)", "for at in (want + distance, want - distance)")],
        [("patcher/apply.py", "        floor = at + len(hunk.new)\n", "")],
        [("patcher/apply.py", "hunk.old_start if hunk.old_count == 0 else hunk.old_start - 1", "hunk.old_start - 1"), ("patcher/apply.py", "if not floor <= at <= len(lines)", "at = max(at, 0)\n            if not floor <= at <= len(lines)")],
        [("patcher/apply.py", "result = dict(files)", "result = files")],
        [("patcher/apply.py", "            if patch.new_path in result:\n                raise PatchError(f\"{patch.new_path} already exists\")\n", "")],
    ],
    checks=r'''
from patcher import *
L=lambda *a: "".join(x+"\n" for x in a)
def bad(f,d):
    before=dict(f)
    try: apply_patch(f,d)
    except PatchError: return f==before
    return False
def H(o,n=None): return f"--- a/{o}\n+++ b/{n or o}\n"
def check_simple(): assert apply_patch({"f":L("a","b","c")},"--- a/f\t2026-01-01\n+++ b/f\t2026-01-02\n@@ -1,3 +1,3 @@\n a\n-b\n+B\n c\n")=={"f":L("a","B","c")}
def check_count1(): assert apply_patch({"f":L("a","b")},H("f")+"@@ -2 +2 @@\n-b\n+x\n")=={"f":L("a","x")}
def check_dashes(): assert apply_patch({"f":L("a","-- x","b")},H("f")+"@@ -1,3 +1,3 @@\n a\n--- x\n+++ y\n b\n")=={"f":L("a","++ y","b")}
def check_multi():
    f=L(*"abcdefgh"); d=H("f")+"@@ -1,2 +1,4 @@\n a\n+1\n+2\n b\n@@ -7,2 +9,2 @@\n g\n-h\n+H\n"; assert apply_patch({"f":f},d)=={"f":L("a","1","2","b","c","d","e","f","g","H")}
def check_shift_dup():
    f=L("a","b","x","p","x","q","x","r"); d=H("f")+"@@ -1,2 +1,3 @@\n a\n+n\n b\n@@ -5 +6 @@\n-x\n+Y\n"; assert apply_patch({"f":f},d)=={"f":L("a","n","b","x","p","Y","q","x","r")}
def check_shift_offset():
    f=L("0","1","a","b","x","x","x","x"); d=H("f")+"@@ -1,2 +1,2 @@\n a\n-b\n+B\n@@ -4 +4 @@\n-x\n+Y\n"; assert apply_patch({"f":f},d)=={"f":L("0","1","a","B","x","Y","x","x")}
def check_tie(): assert apply_patch({"f":L("x","1","2","3","x")},H("f")+"@@ -3 +3 @@\n-x\n+Y\n")=={"f":L("Y","1","2","3","x")}
def check_floor():
    f=L("x","a","b","c","d","e","x"); d=H("f")+"@@ -1,2 +1,2 @@\n-x\n+x\n a\n@@ -3 +3 @@\n-x\n+Y\n"; assert apply_patch({"f":f},d)=={"f":L("x","a","b","c","d","e","Y")}
def check_insert(): assert apply_patch({"f":L("a","b","c")},H("f")+"@@ -2,0 +3 @@\n+n\n")=={"f":L("a","b","n","c")} and apply_patch({"f":L("a")},H("f")+"@@ -0,0 +1 @@\n+n\n")=={"f":L("n","a")}
def check_eof_add(): assert apply_patch({"f":"a\nb"},H("f")+"@@ -1,2 +1,2 @@\n a\n-b\n\\ No newline at end of file\n+b\n")=={"f":"a\nb\n"}
def check_eof_drop(): assert apply_patch({"f":"a\nb\n"},H("f")+"@@ -1,2 +1,2 @@\n a\n-b\n+b\n\\ No newline at end of file\n")=={"f":"a\nb"}
def check_eof_strict(): assert bad({"f":"a\nb"},H("f")+"@@ -1,2 +1,2 @@\n a\n-b\n+c\n")
def check_crlf(): assert apply_patch({"f":"a\r\nb\r\n"},H("f")+"@@ -2 +2 @@\n-b\r\n+c\r\n")=={"f":"a\r\nc\r\n"}
def check_formfeed(): assert apply_patch({"f":"a\x0cb\nc\u2028d\ne\n"},H("f")+"@@ -3 +3 @@\n-e\n+E\n")=={"f":"a\x0cb\nc\u2028d\nE\n"} and apply_patch({"f":"a\x0cb\nc\n"},H("f")+"@@ -1 +1 @@\n-a\x0cb\n+z\n")=={"f":"z\nc\n"}
def check_create(): assert apply_patch({},"--- /dev/null\n+++ b/n\n@@ -0,0 +1,2 @@\n+a\n+b\n")=={"n":"a\nb\n"} and bad({"n":"q\n"},"--- /dev/null\n+++ b/n\n@@ -0,0 +1 @@\n+a\n")
def check_delete(): assert apply_patch({"n":"a\n","k":"k"},"--- a/n\n+++ /dev/null\n@@ -1 +0,0 @@\n-a\n")=={"k":"k"}
def check_atomic(): assert bad({"f":"a\n","g":"b\n"},H("f")+"@@ -1 +1 @@\n-a\n+z\n"+H("g")+"@@ -1 +1 @@\n-nope\n+z\n")
def check_input_kept():
    f={"f":"a\n"}; r=apply_patch(f,H("f")+"@@ -1 +1 @@\n-a\n+z\n"); assert f=={"f":"a\n"} and r=={"f":"z\n"}
def check_missing(): assert bad({},H("f")+"@@ -1 +1 @@\n-a\n+z\n")
''')

TASKS = [BILLING, CONFIG, CACHE, PATCH]
