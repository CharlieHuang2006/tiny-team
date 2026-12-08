#!/usr/bin/python3
"""S2-28 extract.py -- mechanical: pull the task JSON out of a raw completion.

No repair, no retry: a raw file that has no JSON object carrying a string
"src" is EXTRACT_FAIL.  Every record keeps the sha256 of the raw file so the
extract can be re-run and compared byte for byte.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
MODELS = ["0.5b", "1.5b"]


def json_objects(text):
    """Yield every balanced {...} span, string/escape aware (mechanical)."""
    i = 0
    n = len(text)
    while True:
        j = text.find("{", i)
        if j < 0:
            return
        depth = 0
        in_str = False
        esc = False
        for k in range(j, n):
            c = text[k]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        yield text[j:k + 1]
                        i = k + 1
                        break
        else:
            return


def pick(text):
    """-> (task_dict or None, note)"""
    cands = []
    bad = 0
    for span in json_objects(text):
        try:
            obj = json.loads(span)
        except Exception:
            bad += 1
            continue
        if isinstance(obj, dict) and isinstance(obj.get("src"), str):
            cands.append(obj)
    if not cands:
        return None, "no JSON object with a string 'src' (%d unparsable objects, %d bytes)" % (
            bad, len(text))
    full = [o for o in cands if {"task_id", "entry", "src", "cases"} <= set(o)]
    return (full or cands)[0], "ok (%d json objects, %d with src)" % (len(cands), len(cands))


def main():
    out = open(os.path.join(HERE, "extract.jsonl"), "w", encoding="utf-8")
    n_ok = n_fail = 0
    for model in MODELS:
        d = os.path.join(RAW, model)
        for name in sorted(os.listdir(d)):
            if not name.endswith(".txt"):
                continue
            stem = name[:-4]
            pid, k = stem.split("-")
            raw = open(os.path.join(d, name), "rb").read()
            text = raw.decode("utf-8", "replace")
            obj, note = pick(text)
            rec = {"model": model, "pid": pid, "k": int(k),
                   "raw": "raw/%s/%s" % (model, name),
                   "raw_sha256": hashlib.sha256(raw).hexdigest(),
                   "raw_bytes": len(raw)}
            if obj is None:
                rec.update({"status": "EXTRACT_FAIL", "note": note, "entry": None,
                            "task_id_model": None, "src": None, "cases_model": None})
                n_fail += 1
            else:
                rec.update({"status": "OK", "note": note,
                            "entry": obj.get("entry"),
                            "task_id_model": obj.get("task_id"),
                            "src": obj["src"],
                            "cases_model": obj.get("cases")})
                n_ok += 1
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    out.close()
    print("OK %d EXTRACT_FAIL %d total %d" % (n_ok, n_fail, n_ok + n_fail))


if __name__ == "__main__":
    sys.exit(main())
