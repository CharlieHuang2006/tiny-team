"""task_check -- decide whether a task may be packed at all.

    from task_check import check
    reasons = check(task)        # [] means accepted

Every rejection carries a sentence a coding agent can act on ("src line 3:
'/' is float division"), because this file is also the format teacher
(prompt/派活模板.md points here).

Schema (框架.md §2):
  {task_id:int, entry:str, src:str,
   cases:[{case_id:int, args:[...], expect:<value>}, ...]}

Values: int with |x| < 2**31, str, bool, None, and list/tuple of those
(depth <= 4, <= 64 items per level, str <= 256 chars).  No float anywhere.

Depth is counted per value, from the value itself (a scalar is 0, each
list/tuple around it is 1).  `args` is a list of 0..MAX_ARGS values and is
NOT a level of its own (S2-27): every argument and `expect` each get their own
4 levels.
"""
import ast
import io
import re
import token
import tokenize

MAX_SRC = 1024
MAX_CASES = 32
MAX_ARGS = 8
MAX_INT = 2 ** 31
MAX_STR = 256
MAX_DEPTH = 4
MAX_ITEMS = 64

# Names removed from the task's namespace by the board and the model, plus the
# statements that would need them.  One list, two implementations (框架.md §3).
BANNED_NAMES = {
    "open", "eval", "exec", "compile", "execfile",
    "globals", "locals", "vars", "dir",
    "getattr", "setattr", "delattr", "hasattr",
    "input", "help", "breakpoint", "memoryview",
    "__import__", "__build_class__", "__loader__", "__spec__",
    "import", "from", "class",
}


def _type_name(v):
    return type(v).__name__


def check_value(v, path="value", depth=0):
    """-> list of reasons (empty = ok)."""
    t = type(v)
    if v is None or t is bool:
        return []
    if t is int:
        if not (-MAX_INT < v < MAX_INT):
            return ["%s: int %d outside |x| < 2**31" % (path, v)]
        return []
    if t is str:
        if len(v) > MAX_STR:
            return ["%s: str longer than %d chars" % (path, MAX_STR)]
        return []
    if t in (list, tuple):
        why = []
        if depth >= MAX_DEPTH:
            why.append("%s: nested deeper than %d" % (path, MAX_DEPTH))
        if len(v) > MAX_ITEMS:
            why.append("%s: more than %d items" % (path, MAX_ITEMS))
        for i, item in enumerate(v):
            why.extend(check_value(item, "%s[%d]" % (path, i), depth + 1))
        return why
    return ["%s: type %s is not one of int/str/bool/None/list/tuple"
            % (path, _type_name(v))]


def _src_reasons(src):
    why = []
    try:
        toks = list(tokenize.generate_tokens(io.StringIO(src).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError) as e:
        return ["src: not tokenisable (%s)" % e]

    saw_def = False
    for tok in toks:
        kind, text = tok.type, tok.string
        if kind == token.NAME:
            if text in BANNED_NAMES:
                why.append("src line %d: %r is banned (no import, no IO, "
                           "no introspection, no class)"
                           % (tok.start[0], text))
            if text == "def":
                saw_def = True
        elif kind == token.OP and text == "/":
            why.append("src line %d: '/' is float division; use '//' for ints"
                       % tok.start[0])
        elif kind == token.NUMBER:
            low = text.lower()
            is_hex = low.startswith("0x")
            if "." in text or (not is_hex and "e" in low):
                why.append("src line %d: float literal %r" % (tok.start[0], text))
    if not saw_def:
        why.append("src: no function definition at all")
    return why


def first_def(src):
    """The first `def NAME(` in the source, or None.

    This is the board's rule: the wire carries no entry field (框架.md §2), so
    the runner calls the first function the source defines.  check() refuses a
    task whose declared entry is anything else, instead of letting the board
    silently call a different function than the Mac tested.
    """
    m = re.search(r"(?m)^[ \t]*def[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*\(", src)
    return m.group(1) if m else None


# Payload literals (S2-09): the case payload is `repr((args, expect))` and it
# travels on the same wire as the source, so the board refuses anything that is
# not a literal before it evaluates it.  This is the identical rule on the Mac
# side, so a payload that the board would refuse is refused here first -- and a
# test can prove it without a board.
_LITERAL_SCALARS = (bool, int, str, type(None))


def literal_payload_reasons(text):
    """-> list of reasons; empty means the text is a literal-only payload.

    The payload is `repr((tuple(args), expect))`, so its outer tuple and the
    args tuple are *packaging*, not value levels: each argument and `expect`
    is checked from its own 0 (S2-27), and the args arm only has to hold at
    most MAX_ARGS values.  Anything else in the payload is checked whole.
    """
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as e:
        return ["payload: not parseable (%s)" % e.msg]
    why = []

    def value(node, depth):
        if isinstance(node, ast.Constant):
            v = node.value
            if not isinstance(v, _LITERAL_SCALARS):
                why.append("payload: %r is not int/str/bool/None"
                           % (v,))
            elif type(v) is int and not (-MAX_INT < v < MAX_INT):
                why.append("payload: int %d outside |x| < 2**31" % v)
            elif type(v) is str and len(v) > MAX_STR:
                why.append("payload: str longer than %d chars" % MAX_STR)
            return
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            if (isinstance(node.operand, ast.Constant)
                    and type(node.operand.value) is int):
                value(node.operand, depth)   # -3 is one int literal
                return
            why.append("payload: unary minus only applies to an int literal")
            return
        if isinstance(node, (ast.List, ast.Tuple)):
            if depth >= MAX_DEPTH:
                why.append("payload: nested deeper than %d" % MAX_DEPTH)
            if len(node.elts) > MAX_ITEMS:
                why.append("payload: more than %d items" % MAX_ITEMS)
            for item in node.elts:
                value(item, depth + 1)
            return
        why.append("payload: %s is not a literal (names, calls, attributes, "
                   "subscripts, operators, comprehensions and dicts are "
                   "refused)" % type(node).__name__)

    body = tree.body
    if (isinstance(body, ast.Tuple) and len(body.elts) == 2
            and isinstance(body.elts[0], (ast.Tuple, ast.List))):
        args_node, expect_node = body.elts
        if len(args_node.elts) > MAX_ARGS:
            why.append("payload: args has more than %d items" % MAX_ARGS)
        for item in args_node.elts:
            value(item, 0)
        value(expect_node, 0)
    else:
        value(body, 0)
    return why


def check(task):
    """-> list of human-readable reasons; empty means accepted."""
    if not isinstance(task, dict):
        return ["task: top level must be a JSON object"]
    why = []
    extra = set(task) - {"task_id", "entry", "src", "cases"}
    if extra:
        why.append("task: unknown keys %s" % sorted(extra))
    tid = task.get("task_id")
    if type(tid) is not int or not (0 < tid < MAX_INT):
        why.append("task_id: must be an int in 1..2**31-1")
    entry = task.get("entry")
    if not isinstance(entry, str) or not entry.isidentifier():
        why.append("entry: must be a Python identifier")
        entry = None
    src = task.get("src")
    if not isinstance(src, str) or not src:
        why.append("src: must be a non-empty string")
        src = None
    elif len(src.encode("utf-8")) > MAX_SRC:
        why.append("src: %d bytes, limit %d"
                   % (len(src.encode("utf-8")), MAX_SRC))
    if src is not None:
        why.extend(_src_reasons(src))
        if entry and not re.search(
                r"(?m)^[ \t]*def[ \t]+%s[ \t]*\(" % re.escape(entry), src):
            why.append("src: no 'def %s(...)' found" % entry)
        elif entry:
            fd = first_def(src)
            if fd != entry:
                why.append("entry: the board calls the first def in src (%r); "
                           "entry=%r would never run.  Rename or reorder."
                           % (fd, entry))

    cases = task.get("cases")
    if not isinstance(cases, list) or not cases:
        why.append("cases: must be a non-empty list")
        return why
    if len(cases) > MAX_CASES:
        why.append("cases: %d cases, limit %d" % (len(cases), MAX_CASES))
    seen = set()
    for i, c in enumerate(cases):
        p = "cases[%d]" % i
        if not isinstance(c, dict):
            why.append("%s: must be an object" % p)
            continue
        cextra = set(c) - {"case_id", "args", "expect"}
        if cextra:
            why.append("%s: unknown keys %s" % (p, sorted(cextra)))
        cid = c.get("case_id")
        if type(cid) is not int or cid < 0:
            why.append("%s.case_id: must be a non-negative int" % p)
        elif cid in seen:
            why.append("%s.case_id: duplicate %d" % (p, cid))
        else:
            seen.add(cid)
        args = c.get("args")
        if not isinstance(args, list):
            why.append("%s.args: must be a list" % p)
        elif len(args) > MAX_ARGS:
            why.append("%s.args: %d items, limit %d" % (p, len(args), MAX_ARGS))
        else:
            # Per value, from 0: the `args` list is a container of values,
            # not a level of the value (S2-27).
            for j, arg in enumerate(args):
                why.extend(check_value(arg, "%s.args[%d]" % (p, j), 0))
        if "expect" not in c:
            why.append("%s: missing expect" % p)
        else:
            why.extend(check_value(c["expect"], "%s.expect" % p))
    return why


def main(argv=None):
    import argparse
    import json
    ap = argparse.ArgumentParser(description="check a task JSON file")
    ap.add_argument("task")
    args = ap.parse_args(argv)
    with open(args.task, "r", encoding="utf-8") as f:
        task = json.load(f)
    why = check(task)
    if why:
        for r in why:
            print("REJECT " + r)
        return 1
    print("OK %d cases" % len(task["cases"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

