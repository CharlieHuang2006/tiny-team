import os
import sys
import json
import ast
import time
import signal
import hashlib
import importlib.util
import subprocess
import concurrent.futures

BASE = os.path.dirname(os.path.abspath(__file__))
GEN = os.path.join(BASE, 'gen')
POOL = os.path.join(BASE, 'pool')
CACHE = os.path.join(BASE, 'cache')
RES = os.path.join(BASE, 'res')

BANNED_NAMES = ['open', 'eval', 'exec', 'compile', 'getattr', 'setattr', 'delattr',
                'hasattr', 'globals', 'locals', 'vars', 'dir', '__build_class__',
                'memoryview', 'input', 'help', 'breakpoint']
BANNED_ATTRS = ['bit_length', 'capitalize', 'title']


def load_pool():
    rows = []
    for aid in sorted(os.listdir(POOL)):
        d = os.path.join(POOL, aid)
        if not os.path.isdir(d):
            continue
        entry = open(os.path.join(d, 'entry.txt')).read().strip()
        spec = open(os.path.join(d, 'spec.md')).read()
        rows.append({'aid': aid, 'entry': entry,
                     'spec': hashlib.md5(spec.encode()).hexdigest()})
    return rows


def static_check(aid, entry):
    d = os.path.join(POOL, aid)
    src = open(os.path.join(d, 'cand.py')).read()
    try:
        tree = compile(src, '<cand>', 'exec', ast.PyCF_ONLY_AST)
    except SyntaxError as e:
        return ('INVALID', '不能编译：第 %s 行 %s' % (e.lineno, e.msg))

    defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not any(f.name == entry for f in defs):
        return ('INVALID', '没有定义入口函数 %s' % entry)
    if defs[0].name != entry:
        return ('INVALID', '入口不是第一个 def：第一个 def 是 %s' % defs[0].name)

    issues = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            issues.append((node.lineno, 'import'))
        elif isinstance(node, ast.ClassDef):
            issues.append((node.lineno, 'class'))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            issues.append((node.lineno, "'/' 浮点除法（应用 //）"))
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Div):
            issues.append((node.lineno, "'/=' 浮点除法（应用 //=）"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, float):
            issues.append((node.lineno, '浮点字面量 %r' % (node.value,)))
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            issues.append((node.lineno, '用了 %s' % node.id))
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_ATTRS:
            issues.append((node.lineno, '用了 .%s()（MicroPython 子集没有）' % node.attr))
        elif isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Slice) and sl.step is not None:
                issues.append((node.lineno, '带步长切片 s[::step]（子集没有）'))
    if issues:
        issues.sort()
        ln, what = issues[0]
        return ('SUBSET', '第 %d 行：%s' % (ln, what))
    return None



def compute_ref(entry):
    path = os.path.join(GEN, entry + '.py')
    if not os.path.exists(path):
        raise RuntimeError('缺少生成器 gen/%s.py' % entry)
    if GEN not in sys.path:
        sys.path.insert(0, GEN)
    spec = importlib.util.spec_from_file_location('gen_' + entry, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    inputs = mod.gen()

    # 生成器自检：必须是 list of tuple，且能 JSON 序列化
    assert isinstance(inputs, list) and len(inputs) >= 2000, (entry, len(inputs))
    norm = []
    for it in inputs:
        assert isinstance(it, tuple), (entry, it)
        json.dumps(list(it))
        norm.append(list(it))

    refsrc = None
    for aid in sorted(os.listdir(POOL)):
        d = os.path.join(POOL, aid)
        if not os.path.isdir(d):
            continue
        if open(os.path.join(d, 'entry.txt')).read().strip() == entry:
            refsrc = open(os.path.join(d, 'ref.py')).read()
            break
    g = {'__name__': 'ref_' + entry}
    exec(compile(refsrc, '<ref>', 'exec'), g)
    fn = g[entry]

    def _alarm(signum, frame):
        raise TimeoutError('ref timeout')

    signal.signal(signal.SIGALRM, _alarm)

    refs = []
    for args in norm:
        signal.setitimer(signal.ITIMER_REAL, 5.0)
        try:
            out = fn(*json.loads(json.dumps(args)))
            refs.append(type(out).__name__ + ':' + repr(out))
        except BaseException as e:
            refs.append('EXC:' + type(e).__name__)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)

    os.makedirs(CACHE, exist_ok=True)
    json.dump({'entry': entry, 'inputs': norm, 'refs': refs},
              open(os.path.join(CACHE, entry + '.json'), 'w'))
    return len(norm)


def run_candidate(aid):
    out = os.path.join(RES, aid + '.json')
    if os.path.exists(out):
        os.remove(out)
    t0 = time.time()
    try:
        p = subprocess.run([sys.executable, os.path.join(BASE, 'runner.py'), aid],
                           cwd=BASE, timeout=3600,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        err = p.stderr.decode()[-300:]
    except subprocess.TimeoutExpired:
        return {'aid': aid, 'verdict': 'DIFF', 'note': '整个候选超过 3600 秒',
                'witness': None, 'ref_out': None, 'cand_out': 'TIMEOUT',
                'n_tried': 0, 'elapsed': time.time() - t0}
    if not os.path.exists(out):
        return {'aid': aid, 'verdict': 'INVALID', 'note': '子进程无结果：' + err,
                'witness': None, 'ref_out': None, 'cand_out': None,
                'n_tried': 0, 'elapsed': time.time() - t0}
    res = json.load(open(out))
    res['elapsed'] = time.time() - t0
    return res


def main():
    os.makedirs(RES, exist_ok=True)
    rows = load_pool()

    # 同一 entry 的 spec 必须一致
    specof = {}
    for r in rows:
        if r['entry'] in specof:
            assert specof[r['entry']] == r['spec'], '同题 spec 不一致: ' + r['entry']
        specof[r['entry']] = r['spec']

    entries = sorted(set(r['entry'] for r in rows))
    print('entries:', len(entries), 'candidates:', len(rows), flush=True)

    counts = {}
    for e in entries:
        t0 = time.time()
        n = compute_ref(e)
        counts[e] = n
        print('ref %-24s inputs=%d %.1fs' % (e, n, time.time() - t0), flush=True)
    json.dump(counts, open(os.path.join(BASE, 'n_inputs.json'), 'w'), indent=1)

    verdicts = {}
    todo = []
    static = {}
    for r in rows:
        sc = static_check(r['aid'], r['entry'])
        if sc is not None:
            verdicts[r['aid']] = {'aid': r['aid'], 'entry': r['entry'], 'verdict': sc[0],
                                  'witness': None, 'ref_out': None, 'cand_out': None,
                                  'n_tried': 0, 'note': sc[1], 'elapsed': 0.0}
            static[r['aid']] = sc[1]
            if sc[0] == 'SUBSET':
                todo.append(r)
        else:
            todo.append(r)

    print('static done: %d flagged, %d to run' % (len(verdicts), len(todo)), flush=True)

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = {ex.submit(run_candidate, r['aid']): r for r in todo}
        for fut in concurrent.futures.as_completed(futs):
            r = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                res = {'aid': r['aid'], 'verdict': 'INVALID',
                       'note': '判定脚本异常：%r' % (e,), 'witness': None,
                       'ref_out': None, 'cand_out': None, 'n_tried': 0,
                       'elapsed': 0.0}
            res['entry'] = r['entry']
            if r['aid'] in static:
                note = static[r['aid']]
                res['verdict'] = 'SUBSET'
                res['witness'] = None
                res['ref_out'] = None
                res['cand_out'] = None
                res['note'] = note + '；能在 CPython 跑（跑了 %d 个输入，不计入判定）' % res.get('n_tried', 0)
            verdicts[r['aid']] = res
            done += 1
            if done % 20 == 0:
                print('ran %d/%d' % (done, len(todo)), flush=True)

    order = ['aid', 'verdict', 'witness', 'ref_out', 'cand_out', 'n_tried', 'note']
    with open(os.path.join(BASE, 'verdict.jsonl'), 'w') as f:
        for aid in sorted(verdicts):
            v = verdicts[aid]
            rec = {}
            for k in order:
                rec[k] = v.get(k)
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')

    dist = {}
    for v in verdicts.values():
        dist[v['verdict']] = dist.get(v['verdict'], 0) + 1
    print('verdicts:', dist, flush=True)
    json.dump(dist, open(os.path.join(BASE, 'dist.json'), 'w'))


if __name__ == '__main__':
    main()
