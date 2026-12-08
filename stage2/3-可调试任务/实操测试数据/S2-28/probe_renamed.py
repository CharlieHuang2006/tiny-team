#!/usr/bin/python3
"""S2-28 probe_renamed.py -- 附录测量，不进 verdict.jsonl。

judge 按原题入口名判（pool/entry.txt = 原题 entry）：模型把函数改名成 f / count_primes 之类
的，judge 只能判 INVALID（'没有定义入口函数 <原题 entry>'）。这里只回答一个问题：
**这些改名份，如果按模型自己写的第一个 def 名字调用，行为对不对？**

做法（机械、不改任何输入文件）：
  cand.py 解析出第一个 def 名；cache/<原题 entry>.json 里的 inputs/refs 直接用；
  逐输入调那个 def，结果和 refs 比。规则跟 runner.py 一致（PER_CALL 秒、连续 3 次超时停）。
输出 probe-renamed.jsonl：{aid, problem_entry, model_entry, verdict, witness, ref_out, cand_out, n_tried}
"""
import ast
import json
import os
import signal
import sys
import time
import copy
import concurrent.futures

BASE = os.path.dirname(os.path.abspath(__file__))
POOL = os.path.join(BASE, 'pool')
CACHE = os.path.join(BASE, 'cache')
OUT = os.path.join(BASE, 'probe-renamed.jsonl')

PER_CALL = 1.0
BUDGET = 30.0


class CallTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise CallTimeout()


def first_def(src):
    tree = ast.parse(src)
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return n.name
    return None


def probe(aid):
    d = os.path.join(POOL, aid)
    problem_entry = open(os.path.join(d, 'entry.txt')).read().strip()
    src = open(os.path.join(d, 'cand.py'), encoding='utf-8').read()
    try:
        model_entry = first_def(src)
    except SyntaxError:
        return {'aid': aid, 'problem_entry': problem_entry, 'model_entry': None,
                'verdict': 'INVALID', 'witness': None, 'ref_out': None,
                'cand_out': None, 'n_tried': 0}
    if model_entry is None:
        return {'aid': aid, 'problem_entry': problem_entry, 'model_entry': None,
                'verdict': 'INVALID', 'witness': None, 'ref_out': None,
                'cand_out': None, 'n_tried': 0}

    cache = json.load(open(os.path.join(CACHE, problem_entry + '.json')))
    inputs, refs = cache['inputs'], cache['refs']

    g = {'__name__': 'probe_' + aid}
    try:
        exec(compile(src, '<cand>', 'exec'), g)
    except BaseException:
        return {'aid': aid, 'problem_entry': problem_entry, 'model_entry': model_entry,
                'verdict': 'INVALID', 'witness': None, 'ref_out': None,
                'cand_out': None, 'n_tried': 0}

    fn = g.get(model_entry)
    if not callable(fn):
        return {'aid': aid, 'problem_entry': problem_entry, 'model_entry': model_entry,
                'verdict': 'INVALID', 'witness': None, 'ref_out': None,
                'cand_out': None, 'n_tried': 0}

    signal.signal(signal.SIGALRM, _alarm)
    t0 = time.time()
    timeouts = 0
    res = {'aid': aid, 'problem_entry': problem_entry, 'model_entry': model_entry,
           'verdict': 'SAME', 'witness': None, 'ref_out': None, 'cand_out': None,
           'n_tried': 0}
    for i in range(len(inputs)):
        args = copy.deepcopy(inputs[i])
        timed = False
        signal.setitimer(signal.ITIMER_REAL, PER_CALL)
        try:
            out = fn(*args)
            got = type(out).__name__ + ':' + repr(out)
        except CallTimeout:
            got = 'TIMEOUT'
            timed = True
        except BaseException as e:
            got = 'EXC:' + type(e).__name__
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        res['n_tried'] = i + 1
        if timed:
            timeouts += 1
        if got != refs[i] and res['verdict'] == 'SAME':
            res['verdict'] = 'DIFF'
            res['witness'] = inputs[i]
            res['ref_out'] = refs[i]
            res['cand_out'] = got
        if timeouts >= 3 or (time.time() - t0) > BUDGET:
            break
    return res


def main():
    rows = [json.loads(l) for l in open(os.path.join(BASE, 'judge-verdict.jsonl'),
                                         encoding='utf-8') if l.strip()]
    todo = [r['aid'] for r in rows
            if r['verdict'] == 'INVALID' and (r.get('note') or '').startswith('没有定义入口函数')]
    print('INVALID(no-entry) candidates:', len(todo), flush=True)
    out = []
    # signal.setitimer 只能在主线程用，所以每个候选一个子进程
    with concurrent.futures.ProcessPoolExecutor(max_workers=6) as ex:
        for res in ex.map(probe, todo):
            out.append(res)
    with open(OUT, 'w', encoding='utf-8') as f:
        for r in sorted(out, key=lambda x: x['aid']):
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    dist = {}
    for r in out:
        dist[r['verdict']] = dist.get(r['verdict'], 0) + 1
    print('probe verdicts:', dist, flush=True)


if __name__ == '__main__':
    sys.exit(main())
