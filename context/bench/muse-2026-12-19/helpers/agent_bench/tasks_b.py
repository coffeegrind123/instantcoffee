"""Tasks 5-7; same shape as tasks_a.py."""

QUERY = dict(
    name="query",
    issue="Filters that combine AND, OR and NOT return the wrong rows, and rows with missing values show up where they should not.",
    files={
"SPEC.md": """# mini query

`where(rows, text)` returns the rows for which the condition is TRUE. Rows are dicts; a missing column is NULL (None).

- Operators, loosest first: OR, AND, NOT, then a comparison. Keywords ignore case. Parentheses group conditions.
- Comparisons: `= != < <= > >=`, `col IS NULL`, `col IS NOT NULL`, `col [NOT] IN (v, ...)`, `col [NOT] LIKE 'pat'`.
  The left side is a column; a value is a number, a quoted string (`''` is one quote) or NULL.
- Three-valued logic, as in SQL: comparing with NULL gives unknown; NOT unknown is unknown; FALSE AND unknown is FALSE; TRUE OR
  unknown is TRUE. `x IN (1, NULL)` is unknown when x is not 1, so `x NOT IN (1, NULL)` is never TRUE.
- LIKE matches the whole value, case-sensitively: `%` is any text (newlines too), `_` one character, all else literal.
- Anything malformed, including left-over text, raises QueryError. So does ordering a number against a string;
  `=` between them is false and `!=` true.

`order_by(rows, col, desc=False)`: a stable sort, also when descending (equal rows keep their order). NULLs are last in both directions.

`aggregate(rows, fn, col=None)`: `count` without col counts rows, with col the non-NULL values. `sum`, `avg`, `min`, `max`
ignore NULLs and give None when nothing is left.
""",
"miniq/__init__.py": "from .errors import QueryError\nfrom .run import where, order_by, aggregate\n",
"miniq/errors.py": "class QueryError(Exception):\n    pass\n",
"miniq/lexer.py": '''import re

from .errors import QueryError

TOKEN = re.compile(r"""\\s*(?:
    (?P<number>-?\\d+(?:\\.\\d+)?)
  | (?P<string>'(?:[^']|\'\')*')
  | (?P<op><=|>=|!=|=|<|>|\\(|\\)|,)
  | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
)""", re.X)
KEYWORDS = {"AND", "OR", "NOT", "IS", "NULL", "IN", "LIKE"}


def lex(text):
    tokens = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        match = TOKEN.match(text, pos)
        if not match:
            raise QueryError(f"unexpected text at {pos}")
        kind, raw = match.lastgroup, match.group(match.lastgroup)
        if kind == "number":
            tokens.append(("value", float(raw) if "." in raw else int(raw)))
        elif kind == "string":
            tokens.append(("value", raw[1:-1].replace("\'\'", "'")))
        elif kind == "word" and raw.upper() in KEYWORDS:
            tokens.append((raw.upper(), None))
        else:
            tokens.append((kind, raw))
        pos = match.end()
    return tokens
''',
"miniq/parser.py": '''from .errors import QueryError
from .lexer import lex

COMPARE = {"=", "!=", "<", "<=", ">", ">="}


class Parser:
    def __init__(self, text):
        self.tokens = lex(text) + [("end", None)]
        self.i = 0

    def take(self, kind, raw=None):
        token = self.tokens[self.i]
        if token[0] == kind and (raw is None or token[1] == raw):
            self.i += 1
            return token
        return None

    def need(self, kind, raw=None):
        token = self.take(kind, raw)
        if token is None:
            raise QueryError(f"expected {raw or kind}, got {self.tokens[self.i]}")
        return token

    def parse(self):
        node = self.either()
        self.need("end")
        return node

    def either(self):
        node = self.both()
        while self.take("OR"):
            node = ("or", node, self.both())
        return node

    def both(self):
        node = self.negated()
        while self.take("AND"):
            node = ("and", node, self.negated())
        return node

    def negated(self):
        if self.take("NOT"):
            return ("not", self.negated())
        if self.take("op", "("):
            node = self.either()
            self.need("op", ")")
            return node
        return self.comparison()

    def value(self):
        if self.take("NULL"):
            return None
        return self.need("value")[1]

    def comparison(self):
        column = self.need("word")[1]
        if self.take("IS"):
            flip = self.take("NOT")
            self.need("NULL")
            return ("not", ("null", column)) if flip else ("null", column)
        flip = self.take("NOT")
        if self.take("IN"):
            self.need("op", "(")
            values = [self.value()]
            while self.take("op", ","):
                values.append(self.value())
            self.need("op", ")")
            node = ("in", column, values)
        elif self.take("LIKE"):
            node = ("like", column, self.value())
        else:
            op = self.need("op")[1]
            if flip or op not in COMPARE:
                raise QueryError(f"unexpected {op}")
            return ("cmp", op, column, self.value())
        return ("not", node) if flip else node
''',
"miniq/run.py": '''import operator
import re

from .errors import QueryError
from .parser import Parser

ORDER = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def _compare(op, left, right):
    if left is None or right is None:
        return None
    if op == "=":
        return left == right
    if op == "!=":
        return left != right
    if isinstance(left, str) != isinstance(right, str):
        raise QueryError("cannot order a number and a string")
    return ORDER[op](left, right)


def _like(value, pattern):
    if value is None or pattern is None:
        return None
    parts = {"%": ".*", "_": "."}
    regex = "".join(parts.get(ch) or re.escape(ch) for ch in pattern)
    return re.fullmatch(regex, str(value), re.S) is not None


def _any(results):
    unknown = False
    for result in results:
        if result:
            return True
        unknown = unknown or result is None
    return None if unknown else False


def evaluate(node, row):
    kind = node[0]
    if kind == "or":
        return _any(evaluate(child, row) for child in node[1:])
    if kind == "and":
        inverted = _any(_not(evaluate(child, row)) for child in node[1:])
        return _not(inverted)
    if kind == "not":
        return _not(evaluate(node[1], row))
    if kind == "null":
        return row.get(node[1]) is None
    if kind == "in":
        return _any(_compare("=", row.get(node[1]), value) for value in node[2])
    if kind == "like":
        return _like(row.get(node[1]), node[2])
    return _compare(node[1], row.get(node[2]), node[3])


def _not(result):
    return None if result is None else not result


def where(rows, text):
    tree = Parser(text).parse()
    return [row for row in rows if evaluate(tree, row) is True]


def order_by(rows, col, desc=False):
    known = [row for row in rows if row.get(col) is not None]
    missing = [row for row in rows if row.get(col) is None]
    return sorted(known, key=lambda row: row[col], reverse=desc) + missing


def aggregate(rows, fn, col=None):
    if fn == "count" and col is None:
        return len(rows)
    values = [row[col] for row in rows if row.get(col) is not None]
    if fn == "count":
        return len(values)
    if not values:
        return None
    if fn == "avg":
        return sum(values) / len(values)
    return {"sum": sum, "min": min, "max": max}[fn](values)
''',
    },
    bugs=[
        [("miniq/parser.py", '            node = ("or", node, self.both())', '            node = ("or", node, self.either())'),
         ("miniq/parser.py", "        node = self.negated()\n        while self.take(\"AND\"):\n            node = (\"and\", node, self.negated())\n        return node", "        node = self.negated()\n        if self.take(\"AND\"):\n            node = (\"and\", node, self.either())\n        return node")],
        [("miniq/parser.py", 'return ("not", self.negated())', 'return ("not", self.both())')],
        [("miniq/parser.py", '        self.need("end")\n', "")],
        [("miniq/lexer.py", """raw[1:-1].replace("''", "'")""", "raw[1:-1]")],
        [("miniq/run.py", "return None if result is None else not result", "return not result")],
        [("miniq/run.py", "return None if unknown else False", "return False")],
        [("miniq/run.py", "parts.get(ch) or re.escape(ch)", "parts.get(ch, ch)")],
        [("miniq/run.py", "str(value), re.S)", "str(value))")],
        [("miniq/run.py", "    if isinstance(left, str) != isinstance(right, str):\n        raise QueryError(\"cannot order a number and a string\")\n", "")],
        [("miniq/run.py", "sorted(known, key=lambda row: row[col], reverse=desc)", "(sorted(known, key=lambda row: row[col])[::-1] if desc else sorted(known, key=lambda row: row[col]))")],
        [("miniq/run.py", "    if not values:\n        return None\n", "    if not values and fn != \"sum\":\n        return None\n")],
    ],
    checks=r'''
from miniq import *
R=[{"i":1,"a":1,"b":1,"s":"x.y"},{"i":2,"a":1,"b":2,"s":"xzy"},{"i":3,"a":2,"b":1,"s":"it's"},{"i":4,"a":None,"b":1},{"i":5,"b":None,"a":3,"s":"l1\nl2"}]
W=lambda t: [r["i"] for r in where(R,t)]
def bad(t):
    try: where(R,t)
    except QueryError: return True
    return False
def check_and_or(): assert W("a = 1 AND b = 2 OR a = 3")==[2,5] and W("a = 3 OR a = 1 and b = 2")==[2,5] and W("i = 1 AND a = 9 OR i = 2 AND a = 1")==[2]
def check_not(): assert W("NOT a = 1 AND b = 1")==[3] and W("not (a = 1 and b = 1)")==[2,3,5]
def check_not_not(): assert W("NOT NOT a = 1")==[1,2]
def check_null_cmp(): assert W("a != 1")==[3,5] and W("a = NULL")==[] and W("NOT a = NULL")==[]
def check_not_null(): assert W("NOT a = 1")==[3,5] and W("NOT s LIKE 'x%'")==[3,5]
def check_unknown(): assert W("a = 1 OR b = 1")==[1,2,3,4] and W("NOT (a = 9 AND b = 9)")==[1,2,3,4][:3]+[4]*(1)+[5]
def check_and_unknown(): assert W("NOT (a = 9 AND b = 1)")==[1,2,3,5]
def check_in(): assert W("a IN (1, 3)")==[1,2,5] and W("a NOT IN (1)")==[3,5] and W("a NOT IN (1, NULL)")==[] and W("a IN (2, NULL)")==[3]
def check_is(): assert W("a IS NULL")==[4] and W("a IS NOT NULL AND s IS NOT NULL")==[1,2,3,5]
def check_like(): assert W("s LIKE 'x.y'")==[1] and W("s LIKE 'x_y'")==[1,2] and W("s LIKE 'X%'")==[] and W("s LIKE 'y'")==[]
def check_like_nl(): assert W("s LIKE 'l1%'")==[5] and W("s LIKE 'l1_l2'")==[5]
def check_quote(): assert W("s = 'it''s'")==[3] and W("s LIKE '%''%'")==[3]
def check_trailing(): assert all(bad(t) for t in ["a = 1 b = 2","a = 1)","(a = 1","a =","","a = 1 OR","a ~ 1","1 = a"])
def check_types(): assert W("s = 1")==[] and W("s != 1")==[1,2,3,5] and bad("s < 1")
def check_order():
    r=[{"k":1,"n":0},{"k":None,"n":1},{"k":2,"n":2},{"k":1,"n":3},{"n":4}]; assert [x["n"] for x in order_by(r,"k")]==[0,3,2,1,4] and [x["n"] for x in order_by(r,"k",desc=True)]==[2,0,3,1,4]
def check_agg(): assert aggregate(R,"count")==5 and aggregate(R,"count","a")==4 and aggregate(R,"avg","a")==7/4 and aggregate(R,"max","a")==3
def check_agg_empty(): assert [aggregate([],f,"a") for f in ("count","sum","avg","min","max")]==[0,None,None,None,None]
''')

BUILD = dict(
    name="build",
    issue="After a failed build the next run skips work it should redo, and deleting an output file does not bring it back.",
    files={
"SPEC.md": """# incremental builder

`Builder(fs, state)`: `fs` is a dict of path to text, `state` a dict the builder owns between runs. `add(name, inputs, outputs, action, deps=(), version="")`
registers a target. `action(fs)` writes the outputs. `inputs` are paths; `deps` are target names, whose outputs count as inputs too.

`run(names=None)` builds the named targets (default all) and what they need, and returns a Report with `built`, `skipped`, `failed`, `blocked`
(lists of names, in the order they were handled).

- Order: dependencies first; otherwise the order of `add`.
- A target is skipped only if it succeeded before and nothing changed since: its version, the set of its inputs and outputs, the text of its inputs
  (including outputs of its deps) and the text of its own outputs. A missing or hand-edited output means rebuild.
- What matters is content: if a rebuilt dep produced the same text as before, targets above it are skipped.
- An action that raises, or that leaves one of its outputs unwritten, is `failed`. Its earlier success is forgotten, so it
  runs again next time even if everything is changed back. Targets that need it, directly or not, are `blocked` and not run; all others still run.
  A blocked target keeps its earlier record.
- A cycle or unknown dep raises BuildError before any action runs. The message for a cycle shows it, e.g. `a -> b -> a`.
- An input that does not exist when its target is reached makes that target `failed`.
""",
"incr/__init__.py": "from .errors import BuildError\nfrom .builder import Builder\n",
"incr/errors.py": "class BuildError(Exception):\n    pass\n",
"incr/graph.py": '''from .errors import BuildError


def plan(targets, names):
    order = []
    done = set()

    def visit(name, path):
        if name in path:
            raise BuildError("cycle: " + " -> ".join(path[path.index(name):] + [name]))
        if name in done:
            return
        if name not in targets:
            raise BuildError(f"unknown target {name}")
        wanted = set(targets[name].deps)
        for dep in [t for t in targets if t in wanted] + sorted(wanted - set(targets)):
            visit(dep, path + [name])
        done.add(name)
        order.append(name)

    for name in targets if names is None else [t for t in targets if t in set(names)] + sorted(set(names) - set(targets)):
        visit(name, [])
    return order
''',
"incr/stamp.py": '''import hashlib


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def snapshot(fs, paths):
    return {path: digest(fs[path]) if path in fs else None for path in paths}


def stamp(target, targets, fs):
    inputs = list(target.inputs)
    for dep in target.deps:
        inputs += targets[dep].outputs
    return {
        "version": target.version,
        "inputs": snapshot(fs, sorted(inputs)),
        "outputs": snapshot(fs, sorted(target.outputs)),
    }
''',
"incr/builder.py": '''from dataclasses import dataclass, field

from .graph import plan
from .stamp import stamp


@dataclass
class Target:
    name: str
    inputs: list
    outputs: list
    action: object
    deps: list
    version: str


@dataclass
class Report:
    built: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    failed: list = field(default_factory=list)
    blocked: list = field(default_factory=list)


class Builder:
    def __init__(self, fs, state):
        self.fs = fs
        self.state = state
        self.targets = {}

    def add(self, name, inputs, outputs, action, deps=(), version=""):
        self.targets[name] = Target(name, list(inputs), list(outputs), action, list(deps), version)

    def _build(self, target):
        before = stamp(target, self.targets, self.fs)
        if None in before["inputs"].values():
            return False
        try:
            for path in target.outputs:
                self.fs.pop(path, None)
            target.action(self.fs)
        except Exception:
            return False
        after = stamp(target, self.targets, self.fs)
        if None in after["outputs"].values():
            return False
        self.state[target.name] = {**before, "outputs": after["outputs"]}
        return True

    def run(self, names=None):
        report = Report()
        bad = set()
        for name in plan(self.targets, names):
            target = self.targets[name]
            if bad & set(target.deps):
                bad.add(name)
                report.blocked.append(name)
                continue
            now = stamp(target, self.targets, self.fs)
            missing = None in now["inputs"].values() or None in now["outputs"].values()
            if not missing and self.state.get(name) == now:
                report.skipped.append(name)
            elif self._build(target):
                report.built.append(name)
            else:
                self.state.pop(name, None)
                bad.add(name)
                report.failed.append(name)
        return report
''',
    },
    bugs=[
        [("incr/graph.py", '" -> ".join(path[path.index(name):] + [name])', '" -> ".join(path + [name])')],
        [("incr/graph.py", "[t for t in targets if t in wanted] + sorted(wanted - set(targets))", "sorted(wanted)")],
        [("incr/stamp.py", '        "version": target.version,\n', "")],
        [("incr/stamp.py", "        inputs += targets[dep].outputs\n", "        pass\n")],
        [("incr/builder.py", '            missing = None in now["inputs"].values() or None in now["outputs"].values()\n            if not missing and self.state.get(name) == now:',
          '            old = self.state.get(name)\n            if old and {**old, "outputs": 0} == {**now, "outputs": 0}:')],
        [("incr/builder.py", "                self.state.pop(name, None)\n", "")],
        [("incr/builder.py", "                bad.add(name)\n                report.blocked", "                report.blocked")],
        [("incr/builder.py", '        if None in after["outputs"].values():\n            return False\n', "")],
        [("incr/builder.py", "            for path in target.outputs:\n                self.fs.pop(path, None)\n", "")],
        [("incr/builder.py", '        if None in before["inputs"].values():\n            return False\n', "")],
        [("incr/builder.py", "            elif self._build(target):", "            elif self._build(target) or report.failed:")],
    ],
    checks=r'''
from incr import *
def cp(src,dst,f=lambda t:t):
    def act(fs): fs[dst]=f(fs[src])
    return act
def boom(fs): raise RuntimeError("x")
def three(fs,st,mid=None,version="",f=lambda t:t.strip()):
    b=Builder(fs,st); b.add("top",[],["o"],cp("m","o",str.upper),deps=["mid"]); b.add("mid",["i"],["m"],mid or cp("i","m",f),version=version); b.add("solo",["i"],["s"],cp("i","s")); return b
def T(r): return (r.built,r.skipped,r.failed,r.blocked)
def check_first():
    fs={"i":"a"}; st={}; assert T(three(fs,st).run())==(["mid","top","solo"],[],[],[]) and fs["o"]=="A"; assert T(three(fs,st).run())==([],["mid","top","solo"],[],[])
def check_cutoff():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["i"]="a "; assert T(three(fs,st).run())==(["mid","solo"],["top"],[],[])
def check_dep_change():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["i"]="b"; assert three(fs,st).run().built==["mid","top","solo"] and fs["o"]=="B"
def check_dep_only():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["i"]="c"; three(fs,st).run(["mid"]); assert T(three(fs,st).run(["top"]))==(["top"],["mid"],[],[]) and fs["o"]=="C"
def check_missing_output():
    fs={"i":"a"}; st={}; three(fs,st).run(); del fs["m"]; assert T(three(fs,st).run())==(["mid"],["top","solo"],[],[]) and fs["m"]=="a"
def check_edited_output():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["o"]="hack"; assert three(fs,st).run().built==["top"] and fs["o"]=="A"
def check_version():
    fs={"i":"a"}; st={}; three(fs,st).run(); assert three(fs,st,version="2").run().built==["mid"]
def check_fail_block():
    fs={"i":"a"}; assert T(three(fs,{},mid=boom).run())==(["solo"],[],["mid"],["top"])
def check_two_failures():
    b=Builder({"i":"a"},{}); b.add("a",["i"],["x"],boom); b.add("b",["i"],["y"],boom); b.add("c",["i"],["z"],cp("i","z")); assert T(b.run())==(["c"],[],["a","b"],[])
def check_fail_deep():
    b=Builder({"i":"a"},{}); b.add("a",["i"],["x"],boom); b.add("b",[],["y"],cp("x","y"),deps=["a"]); b.add("c",[],["z"],cp("y","z"),deps=["b"]); b.add("d",["i"],["w"],cp("i","w")); assert T(b.run())==(["d"],[],["a"],["b","c"])
def check_fail_forgets():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["i"]="b"
    def half(fs): fs["m"]="a"; raise RuntimeError()
    r=three(fs,st,mid=half).run(); assert r.failed==["mid"] and r.blocked==["top"]; fs["i"]="a"; fs["m"]="a"; r=three(fs,st).run(); assert r.built==["mid","solo"] and r.skipped==["top"],T(r)
def check_unwritten():
    fs={"i":"a"}; assert three(fs,{},mid=lambda fs:None).run().failed==["mid"]
def check_unwritten_stale():
    fs={"i":"a"}; st={}; three(fs,st).run(); fs["i"]="b"; assert three(fs,st,mid=lambda fs:None).run().failed==["mid"]
def check_missing_input():
    ran=[]; b=Builder({},{}); b.add("a",["no"],["x"],lambda fs:(ran.append(1),fs.update(x="1"))); assert T(b.run())==([],[],["a"],[]) and not ran
def check_cycle():
    ran=[]; b=Builder({},{}); b.add("s",[],["q"],lambda fs:(ran.append(1),fs.update(q="1"))); b.add("r",[],["w"],boom,deps=["a"]); b.add("a",[],["x"],boom,deps=["b"]); b.add("b",[],["y"],boom,deps=["a"])
    try: b.run()
    except BuildError as e: assert str(e).endswith("a -> b -> a") and "r ->" not in str(e) and not ran; return
    assert False
def check_unknown():
    b=Builder({},{}); b.add("a",[],["x"],boom,deps=["zz"])
    for n in (None,["nope"]):
        try: b.run(n); assert False
        except BuildError: pass
def check_order():
    b=Builder({},{}); w=lambda p: (lambda fs: fs.update({p:p}))
    b.add("z",[],["z"],w("z")); b.add("y",[],["y"],w("y")); b.add("a",[],["a"],w("a")); b.add("top",[],["t"],w("t"),deps=["a","y","z"]); assert b.run(["top"]).built==["z","y","a","top"]
''')

EVENTS = dict(
    name="events",
    issue="Stock counts drift after a snapshot is taken, and a retried request sometimes books the same order twice.",
    files={
"SPEC.md": """# event-sourced stock

`Store()` keeps an append-only log. `append(events, expected=None)` adds a batch and returns the new version, which is the number of events in the log.

- A batch is all or nothing: the whole batch is checked by applying it in order to the current state; on any error nothing is added.
- With `expected`, the current version must equal it, else ConflictError. A batch whose events are ALL already known by `id` is a retry: it returns the
  current version and adds nothing, whatever `expected` says. In a mixed batch the known ones are left out. An id repeated inside a batch counts once.
- The store keeps its own copies of events; later changes by the caller to what it passed in have no effect.

Events: `{"id", "type", "sku", "qty"}`, qty a positive int.
`received` adds to on-hand. `reserved` needs an `order` and qty <= available (on-hand minus reserved). `released` and `shipped` need an `order` and qty <= what that order has
reserved of that sku; `shipped` also lowers on-hand. A rule that is broken raises StockError.
Old events have `"v": 1` with `amount` instead of `qty` and the type `added` instead of `received`; they are accepted everywhere and
mean the same.

`state(at=None)` gives `{sku: {"on_hand", "reserved", "available"}}` after the first `at` events (default all), for every sku seen so far. `at` out of range raises ValueError.
The caller may change what it gets. `snapshot()` stores the current state so later reads and writes replay only what came after; it never changes any answer.
""",
"stock/__init__.py": "from .errors import ConflictError, StockError\nfrom .store import Store\n",
"stock/errors.py": "class StockError(Exception):\n    pass\n\n\nclass ConflictError(Exception):\n    pass\n",
"stock/model.py": '''from copy import deepcopy

from .errors import StockError


def upcast(event):
    event = deepcopy(event)
    if event.get("v") == 1:
        event["qty"] = event.pop("amount")
        if event["type"] == "added":
            event["type"] = "received"
        event["v"] = 2
    return event


class State:
    def __init__(self):
        self.on_hand = {}
        self.orders = {}
        self.ids = set()

    def copy(self):
        return deepcopy(self)

    def reserved(self, sku):
        return sum(qty for (_, item), qty in self.orders.items() if item == sku)

    def apply(self, event):
        kind, sku, qty = event["type"], event["sku"], event["qty"]
        if isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0:
            raise StockError("qty must be a positive integer")
        have = self.on_hand.get(sku, 0)
        if kind == "received":
            self.on_hand[sku] = have + qty
        elif kind in ("reserved", "released", "shipped"):
            if not event.get("order"):
                raise StockError(f"{kind} needs an order")
            key = (event["order"], sku)
            held = self.orders.get(key, 0)
            if kind == "reserved":
                if qty > have - self.reserved(sku):
                    raise StockError("not enough available")
                self.orders[key] = held + qty
            else:
                if qty > held:
                    raise StockError(f"order has only {held} reserved")
                self.orders[key] = held - qty
                if kind == "shipped":
                    self.on_hand[sku] = have - qty
        else:
            raise StockError(f"unknown event type {kind}")
        self.ids.add(event["id"])

    def view(self):
        result = {}
        for sku, have in self.on_hand.items():
            held = self.reserved(sku)
            result[sku] = {"on_hand": have, "reserved": held, "available": have - held}
        return result
''',
"stock/store.py": '''from .errors import ConflictError
from .model import State, upcast


class Store:
    def __init__(self):
        self.log = []
        self.saved = (0, State())

    def _replay(self, upto):
        start, state = self.saved
        if start > upto:
            start, state = 0, State()
        state = state.copy()
        for event in self.log[start:upto]:
            state.apply(event)
        return state

    def append(self, events, expected=None):
        state = self._replay(len(self.log))
        fresh = []
        ids = set(state.ids)
        for event in map(upcast, events):
            if event["id"] not in ids:
                ids.add(event["id"])
                fresh.append(event)
        if events and not fresh:
            return len(self.log)
        if expected is not None and expected != len(self.log):
            raise ConflictError(f"at {len(self.log)}, expected {expected}")
        for event in fresh:
            state.apply(event)
        self.log.extend(fresh)
        return len(self.log)

    def state(self, at=None):
        at = len(self.log) if at is None else at
        if not 0 <= at <= len(self.log):
            raise ValueError(f"no version {at}")
        return self._replay(at).view()

    def snapshot(self):
        self.saved = (len(self.log), self._replay(len(self.log)))
''',
    },
    bugs=[
        [("stock/model.py", "    event = deepcopy(event)\n", "")],
        [("stock/model.py", '        if event["type"] == "added":\n            event["type"] = "received"\n', "        pass\n"), ("stock/model.py", 'if kind == "received":', 'if kind in ("received", "added") and event.get("v") != 2:')],
        [("stock/model.py", "return deepcopy(self)", "other = State()\n        other.on_hand = dict(self.on_hand)\n        other.orders = dict(self.orders)\n        return other")],
        [("stock/model.py", "if qty > have - self.reserved(sku)", "if qty > have")],
        [("stock/model.py", "if qty > held:", "if qty > self.reserved(sku):")],
        [("stock/model.py", "isinstance(qty, bool) or not isinstance(qty, int) or qty <= 0", "not isinstance(qty, int) or qty < 0")],
        [("stock/store.py", "        state = state.copy()\n", "")],
        [("stock/store.py", "        if start > upto:\n            start, state = 0, State()\n", "")],
        [("stock/store.py", "                ids.add(event[\"id\"])\n", "")],
        [("stock/store.py", '        if events and not fresh:\n            return len(self.log)\n        if expected is not None and expected != len(self.log):\n            raise ConflictError(f"at {len(self.log)}, expected {expected}")\n', '        if expected is not None and expected != len(self.log):\n            raise ConflictError(f"at {len(self.log)}, expected {expected}")\n        if events and not fresh:\n            return len(self.log)\n')],
        [("stock/store.py", "        for event in fresh:\n            state.apply(event)\n        self.log.extend(fresh)\n", "        for event in fresh:\n            state.apply(event)\n            self.log.append(event)\n")],
        [("stock/store.py", "if not 0 <= at <= len(self.log)", "if at > len(self.log)")],
    ],
    checks=r'''
from stock import *
n=[0]
def E(t,q,sku="s",order=None,id=None,**k):
    n[0]+=1; e={"id":id or f"e{n[0]}","type":t,"sku":sku,"qty":q,**k}
    if order: e["order"]=order
    return e
def err(c,f,*a,**k):
    try: f(*a,**k)
    except c: return True
    return False
def V(h,r): return {"on_hand":h,"reserved":r,"available":h-r}
def base(snap=False):
    s=Store(); s.append([E("received",10),E("reserved",4,order="A")])
    if snap: s.snapshot()
    return s
def check_basic():
    s=base(); assert s.append([E("shipped",3,order="A"),E("released",1,order="A")])==4 and s.state()=={"s":V(7,0)}
def check_available(): assert err(StockError,base().append,[E("reserved",7,order="B")]) and base().append([E("reserved",6,order="B")])==3
def check_order_held():
    s=base(); s.append([E("reserved",3,order="B")]); assert err(StockError,s.append,[E("shipped",4,order="B")]) and err(StockError,s.append,[E("released",5,order="A")]) and err(StockError,s.append,[E("shipped",1,order="Z")])
def check_bad_qty(): assert all(err(StockError,Store().append,[E("received",q)]) for q in (0,-1,True,1.5,"2"))
def check_bad_type(): assert err(StockError,Store().append,[E("eaten",1)]) and err(StockError,base().append,[E("reserved",1)])
def check_atomic():
    s=base(); assert err(StockError,s.append,[E("received",5),E("reserved",99,order="B")]) and s.state()=={"s":V(10,4)} and s.append([])==2
def check_atomic_snap():
    s=base(True); err(StockError,s.append,[E("received",5),E("reserved",99,order="B")]); assert s.state()=={"s":V(10,4)}
def check_repeat_read():
    s=base(True); s.append([E("received",1)]); assert s.state()==s.state()=={"s":V(11,4)}
def check_snap_same():
    s=base(True); s.append([E("shipped",2,order="A"),E("received",5,sku="t")]); a=[s.state(i) for i in range(5)]; s.snapshot(); assert a==[s.state(i) for i in range(5)] and a[0]=={} and a[1]=={"s":V(10,0)} and a[4]=={"s":V(8,2),"t":V(5,0)}
def check_retry():
    s=Store(); b=[E("received",5,id="x")]; assert s.append(b,expected=0)==1 and s.append(b,expected=0)==1 and s.state()=={"s":V(5,0)}
def check_retry_snap():
    s=Store(); b=[E("received",5,id="x")]; s.append(b); s.snapshot(); assert s.append(b)==1 and s.state()=={"s":V(5,0)}
def check_mixed():
    s=Store(); a=E("received",5,id="x"); s.append([a]); assert s.append([a,E("received",1)],expected=1)==2 and s.state()=={"s":V(6,0)} and err(ConflictError,s.append,[a,E("received",1)],expected=1)
def check_dup_in_batch():
    s=Store(); a=E("received",5,id="x"); assert s.append([a,dict(a)])==1
def check_conflict(): assert err(ConflictError,base().append,[E("received",1)],expected=1)
def check_copy():
    s=Store(); a=E("received",5); s.append([a]); a["qty"]=99; a["sku"]="z"; assert s.state()=={"s":V(5,0)}
def check_v1():
    s=Store(); a={"id":"o1","v":1,"type":"added","sku":"s","amount":5}; k=dict(a); s.append([a,{"id":"o2","v":1,"type":"reserved","sku":"s","amount":2,"order":"A"}]); assert s.state()=={"s":V(5,2)} and a==k
def check_range(): assert all(err(ValueError,base().state,i) for i in (-1,3))
def check_view_own():
    s=base(True); s.state()["s"]["on_hand"]=0; assert s.state()=={"s":V(10,4)}
''')

TASKS = [QUERY, BUILD, EVENTS]
