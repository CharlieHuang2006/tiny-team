# S2-08 reference-model runner.  Executed inside the sandboxed MicroPython
# binary by mpy_sandbox/build_unix_model.sh's output; the wrapper (task_model.py)
# prepends three literals: SRC, ENTRY, ARGS, EXPECT.
#
# Prints exactly one result line (or dies without one, which the host records
# as TIMEOUT).  Everything the task can see is removed from builtins first;
# the runner keeps its own references.

import builtins
import sys
import time
import gc

_LIMIT_MS = 200
_MAX_REPR = 256
_MAX_INT = 2147483648  # |x| < 2**31
_MAX_STR = 256
_MAX_DEPTH = 4
_MAX_ITEMS = 64
_MAX_ARGS = 8

# Captured before the lockdown, so the task cannot use them through us.
_exec = exec
_repr = repr
_setattr = setattr
_types = (int, str, bool, type(None), list, tuple)


def _blocked(*a, **k):
    raise ImportError("sandbox: name is blocked")


def _lock():
    names = (
        "__import__", "open", "eval", "exec", "compile", "globals", "locals",
        "getattr", "setattr", "delattr", "vars", "input", "help",
        "__build_class__", "memoryview", "breakpoint",
    )
    for n in names:
        _setattr(builtins, n, _blocked)


def _ok(v, depth):
    t = type(v)
    if t is bool or v is None:
        return True
    if t is int:
        return -_MAX_INT < v < _MAX_INT
    if t is str:
        return len(v) <= _MAX_STR
    if t is list or t is tuple:
        if depth >= _MAX_DEPTH or len(v) > _MAX_ITEMS:
            return False
        for x in v:
            if not _ok(x, depth + 1):
                return False
        return True
    return False


def _eq(a, b):
    if type(a) is not type(b):
        return False
    if type(a) is list or type(a) is tuple:
        if len(a) != len(b):
            return False
        i = 0
        while i < len(a):
            if not _eq(a[i], b[i]):
                return False
            i += 1
        return True
    return a == b


def _hex(s):
    out = ""
    for c in s.encode():
        out += "%02x" % c
    return out


def _emit(verdict, got, exc, ms, trunc):
    if got is None:
        h = "-"
    else:
        h = _hex(got)
    print("M|%d|%s|%s|%s|%d|%d" % (CASE, verdict, h, exc, ms, trunc))


# --- lockdown, then the task runs with no way back -------------------------
_lock()

# The args tuple is packaging, not a value level (S2-27): only its item count
# and each argument's own depth are checked, exactly like task_check/board.
if len(ARGS) > _MAX_ARGS:
    _emit("REJECTED", None, "bad_arg", 0, 0)
    raise SystemExit(0)

_i = 0
while _i < len(ARGS):
    if not _ok(ARGS[_i], 0):
        _emit("REJECTED", None, "bad_arg", 0, 0)
        raise SystemExit(0)
    _i += 1

_glb = {}
_t0 = time.ticks_us()
try:
    _exec(SRC, _glb)
    _fn = _glb.get(ENTRY)
    if _fn is None:
        _emit("REJECTED", None, "no_entry", 0, 0)
        raise SystemExit(0)
    _got = _fn(*ARGS)
    _ms = (time.ticks_us() - _t0) // 1000
except MemoryError:
    _emit("MEMORY", None, "MemoryError", (time.ticks_us() - _t0) // 1000, 0)
    raise SystemExit(0)
except Exception as _e:
    _ms = (time.ticks_us() - _t0) // 1000
    _name = type(_e).__name__
    # The host reads the line number from this traceback on stderr.
    sys.print_exception(_e)
    _emit("ERROR", None, _name, _ms, 0)
    raise SystemExit(0)

if _ms > _LIMIT_MS:
    _emit("TIMEOUT", None, "", _ms, 0)
    raise SystemExit(0)

if not _ok(_got, 0):
    _emit("REJECTED", None, "bad_result", _ms, 0)
    raise SystemExit(0)

_g = _repr(_got)
_trunc = 0
if len(_g) > _MAX_REPR:
    _g = _g[:_MAX_REPR]
    _trunc = 1

if _eq(_got, EXPECT):
    _emit("PASS", _g, "", _ms, _trunc)
else:
    _emit("FAIL", _g, "", _ms, _trunc)
