"""The first answer bank: ten small tasks with deterministic output.

Each task has a reference solution and two known-wrong solutions.  The wrong
ones are chosen to straddle the one line that matters:

  * ``trailing`` adds spaces at the end of every line and ``crlf`` changes the
    newline style -- under ``rstrip_lines`` these are *forgiven*, so their
    ground truth is PASS, and a judge that fails them is wrong in the harmless
    direction;
  * ``drop_last`` / ``off_by_one`` / ``upper`` change content -- these must be
    FAIL, and a judge that passes them is a false PASS, the metric that decides
    whether the whole thing is usable.

The expected outputs are produced by running the reference solution, never
written by hand: a hand-written expectation is just a second program with no
tests.
"""
import json

CASES = {}


def task(tid, name, norm, fn, cases, wrong):
    CASES[tid] = dict(id=tid, name=name, norm=norm, solve=fn, cases=cases,
                      wrong=wrong)


def sum_ints(s):
    total = 0
    for line in s.splitlines():
        line = line.strip()
        if line:
            total += int(line)
    return "%d\n" % total


def reverse_words(s):
    out = []
    for line in s.splitlines():
        out.append(" ".join(reversed(line.split())))
    return "\n".join(out) + "\n"


def sort_ints(s):
    nums = sorted(int(x) for x in s.split())
    return " ".join(str(n) for n in nums) + "\n"


def json_field(s):
    obj = json.loads(s.strip())
    return "%s\n" % obj["k"]


def date_diff(s):
    from datetime import date
    a, b = s.split()
    d1 = date.fromisoformat(a)
    d2 = date.fromisoformat(b)
    return "%d\n" % (d2 - d1).days


def count_vowels(s):
    return "%d\n" % sum(ch.lower() in "aeiou" for ch in s)


def caesar(s):
    out = []
    for ch in s:
        if "a" <= ch <= "z":
            out.append(chr((ord(ch) - 97 + 3) % 26 + 97))
        elif "A" <= ch <= "Z":
            out.append(chr((ord(ch) - 65 + 3) % 26 + 65))
        else:
            out.append(ch)
    return "".join(out)


def dedupe(s):
    seen, out = set(), []
    for line in s.splitlines():
        if line not in seen:
            seen.add(line)
            out.append(line)
    return "\n".join(out) + "\n"


def kadane(s):
    best = None
    cur = 0
    for line in s.splitlines():
        line = line.strip()
        if not line:
            continue
        cur = max(int(line), cur + int(line))
        best = cur if best is None else max(best, cur)
    return "%d\n" % (0 if best is None else best)


def table(s):
    rows = [ln.split(",") for ln in s.splitlines() if ln]
    w = [max(len(r[i]) for r in rows) for i in range(max(len(r) for r in rows))]
    out = []
    for r in rows:
        out.append(" | ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip())
    return "\n".join(out) + "\n"


# --- wrong solutions -------------------------------------------------------
def trailing(fn):
    def g(s):
        return "".join(ln + "   \n" for ln in fn(s).splitlines())
    return g


def crlf(fn):
    def g(s):
        return fn(s).replace("\n", "\r\n")
    return g


def drop_last(fn):
    def g(s):
        lines = fn(s).splitlines()
        return "\n".join(lines[:-1]) + "\n" if len(lines) > 1 else ""
    return g


def off_by_one(fn):
    def g(s):
        return fn(s[:-1] if s.endswith("\n") else s) if False else fn(s)
    return g


def upper(fn):
    def g(s):
        return fn(s).upper()
    return g


task(1, "sum_ints", "exact", sum_ints,
     ["1\n2\n3\n", "0\n", "-5\n5\n", "10\n20\n-3\n", "7\n"],
     [drop_last(sum_ints), trailing(sum_ints)])

task(2, "reverse_words", "exact", reverse_words,
     ["a b c\n", "one\n", "hello world\n", "  x  y  \n", "a\nb c\n"],
     [upper(reverse_words), crlf(reverse_words)])

task(3, "sort_ints", "rstrip_lines", sort_ints,
     ["3 1 2\n", "5\n", "10 -1 0\n", "2 2 1\n", "9 8 7 6\n"],
     [trailing(sort_ints), drop_last(sort_ints)])

task(4, "json_field", "exact", json_field,
     ['{"k": 1}\n', '{"k": "abc"}\n', '{"j": 2, "k": [1,2]}\n',
      '{"k": null}\n', '{"k": true}\n'],
     [upper(json_field), drop_last(json_field)])

task(5, "date_diff", "exact", date_diff,
     ["2026-01-01 2026-01-02\n", "2024-02-28 2024-03-01\n",
      "2026-11-29 2026-11-29\n", "2025-12-31 2026-01-01\n",
      "2020-02-29 2021-03-01\n"],
     [drop_last(date_diff), upper(date_diff)])

task(6, "count_vowels", "exact", count_vowels,
     ["hello\n", "AEIOU\n", "\n", "xyz\n", "a e i o u\n"],
     [upper(count_vowels), drop_last(count_vowels)])

task(7, "caesar3", "exact", caesar,
     ["abc\n", "xyz\n", "ABC xyz 123\n", "Hello, World!\n", "\n"],
     [upper(caesar), crlf(caesar)])

task(8, "dedupe_lines", "rstrip_lines", dedupe,
     ["a\na\nb\n", "x\n", "1\n2\n1\n3\n", "\n\n\n", "z\nz\nz\n"],
     [trailing(dedupe), upper(dedupe)])

task(9, "max_subarray", "exact", kadane,
     ["-1\n-2\n-3\n", "1\n2\n3\n", "5\n-10\n5\n", "0\n", "-2\n1\n-3\n4\n"],
     [drop_last(kadane), upper(kadane)])

task(10, "table", "rstrip_lines", table,
     ["a,b\n1,22\n", "x\n", "name,age\nal,9\nbo,10\n", "a,b\n", ",,\n"],
     [trailing(table), drop_last(table)])
