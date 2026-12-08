#!/usr/bin/python3
"""S2-28 infer_client.py -- raw completions against ONE llama-server.

Resume rules (Gary 续跑节):
  * a raw file that exists and is non-empty is skipped, never re-run;
  * an HTTP/connection failure writes NO raw file, only a line in
    fail-<model>.log; the item is retried later, up to MAX_TRY times;
  * an empty 200 body counts as an infrastructure failure too (no raw file);
  * model output is written byte for byte, never edited, never retried.

cmd.txt gets one line per planned request (parameters of the final attempt),
each target path appearing exactly once, plus a per-model summary line.

    python3 infer_client.py 0.5b 8080 [workers=2]
"""
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(HERE, "raw")
HB = "~/.cline/data/workspaces/chat/learning-loop/00-状态/心跳.md"
MAX_TRY = 3

PARAMS = {0: {"temperature": 0, "seed": 0},
          1: {"temperature": 0.8, "seed": 1},
          2: {"temperature": 0.8, "seed": 2},
          3: {"temperature": 0.8, "seed": 3}}


def hb(line):
    with open(HB, "a", encoding="utf-8") as h:
        h.write("[%s][Logos]%s\n" % (time.strftime("%Y-%m-%d %H:%M"), line))


def healthy(port, wait=0.0):
    """Poll /health once; with wait>0 keep polling until it answers or wait runs out."""
    t0 = time.time()
    while True:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=5) as r:
                if r.status == 200:
                    return True
        except Exception:
            pass
        if time.time() - t0 >= wait:
            return False
        time.sleep(5)


def post(port, body, timeout=900):
    req = urllib.request.Request(
        "http://127.0.0.1:%d/completion" % port,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def log_fail(tag, name, why):
    with open(os.path.join(HERE, "fail-%s.log" % tag), "a", encoding="utf-8") as f:
        f.write("%s FAIL %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), name, why))


def cmd_line(pid, k, tag):
    p = PARAMS[k]
    return ('POST /completion {"prompt": "prompt/%s.txt", "n_predict": 1024, '
            '"temperature": %s, "top_k": 40, "top_p": 0.95, "min_p": 0.05, '
            '"repeat_penalty": 1.0, "seed": %d, "cache_prompt": false} '
            '-> raw/%s/%s-%d.txt' % (pid, p["temperature"], p["seed"], tag, pid, k))


def main():
    tag = sys.argv[1]
    port = int(sys.argv[2])
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 2
    d = os.path.join(RAW, tag)
    os.makedirs(d, exist_ok=True)
    pids = sorted(f[:-4] for f in os.listdir(os.path.join(HERE, "prompt"))
                  if f.startswith("P") and f.endswith(".txt"))
    total = len(pids) * 4

    cmdp = os.path.join(HERE, "cmd.txt")
    seen = set()
    if os.path.exists(cmdp):
        for line in open(cmdp, encoding="utf-8"):
            if "-> raw/" in line:
                seen.add(line.rsplit("-> ", 1)[1].strip())

    todo = []
    skipped = 0
    with open(cmdp, "a", encoding="utf-8") as cf:
        for pid in pids:
            prompt = open(os.path.join(HERE, "prompt", pid + ".txt"), encoding="utf-8").read()
            for k in range(4):
                out = os.path.join(d, "%s-%d.txt" % (pid, k))
                line = cmd_line(pid, k, tag)
                if line.rsplit("-> ", 1)[1] not in seen:
                    cf.write(line + "\n")
                    seen.add(line.rsplit("-> ", 1)[1])
                if os.path.exists(out) and os.path.getsize(out) > 0:
                    skipped += 1
                    continue
                p = PARAMS[k]
                body = {"prompt": prompt, "n_predict": 1024,
                        "temperature": p["temperature"], "top_k": 40, "top_p": 0.95,
                        "min_p": 0.05, "repeat_penalty": 1.0, "seed": p["seed"],
                        "cache_prompt": False, "stream": False}
                todo.append((pid, k, out, body))

    print("tag=%s total=%d skipped_nonempty=%d todo=%d workers=%d"
          % (tag, total, skipped, len(todo), workers), flush=True)
    hb("S2-28 %s 开工：%d/%d 待跑（已有非空 %d 跳过），workers=%d，server 127.0.0.1:%d"
       % (tag, len(todo), total, skipped, workers, port))

    if not todo:
        hb("S2-28 %s 无需重跑，%d/%d 已齐" % (tag, skipped, total))
        print("DONE %s nothing to do" % tag)
        return 0

    import concurrent.futures
    import threading
    lock = threading.Lock()
    st = {"ok": 0, "fail": 0, "t0": time.time(), "estimate_written": False}

    def one(item):
        pid, k, out, body = item
        name = "%s-%d" % (pid, k)
        why = None
        for attempt in range(1, MAX_TRY + 1):
            if not healthy(port, wait=120 if attempt > 1 else 15):
                why = "health not 200 (attempt %d)" % attempt
                time.sleep(10)
                continue
            try:
                r = post(port, body)
                text = r.get("content", "")
                if not text:
                    why = "empty content (attempt %d)" % attempt
                    time.sleep(5)
                    continue
            except Exception as e:
                why = "%r (attempt %d)" % (e, attempt)
                time.sleep(10)
                continue
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
            with lock:
                st["ok"] += 1
                n = st["ok"]
                if n % 8 == 0:
                    el = (time.time() - st["t0"]) / 60.0
                    hb("S2-28 推理中 %s %d/%d（%s，已 %.0f 分钟）" % (tag, n, total, name, el))
                if n == 8 and not st["estimate_written"]:
                    st["estimate_written"] = True
                    el8 = (time.time() - st["t0"]) / 60.0
                    remain = (total - skipped) - 8
                    est = el8 / 8.0 * remain
                    hb("S2-28 开始 %s 推理，首 8 份 %.1f 分钟，预计共 N≈%.0f 分钟" % (tag, el8, est))
            return
        with lock:
            st["fail"] += 1
        log_fail(tag, name, why or "unknown")

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, todo))

    el = (time.time() - st["t0"]) / 60.0
    print("DONE %s ok=%d fail=%d skipped=%d %.1f min" % (tag, st["ok"], st["fail"], skipped, el))
    hb("S2-28 %s 推理跑完：本次 +%d 份，失败 %d 份，跳过非空 %d，用时 %.0f 分钟；raw/%s 现有 %d 份非空"
       % (tag, st["ok"], st["fail"], skipped, el, tag,
          sum(1 for f in os.listdir(d) if os.path.getsize(os.path.join(d, f)) > 0)))
    return 0 if st["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
