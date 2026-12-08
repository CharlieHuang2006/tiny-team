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
IN = os.path.join(BASE, 'in')
CODE_DIR = os.path.join(os.path.dirname(os.path.dirname(BASE)), 'code')

BANNED_NAMES = ['open', 'eval', 'exec', 'compile', 'getattr', 'setattr', 'delattr',
                'hasattr', 'globals', 'locals', 'vars', 'dir', '__build_class__',
                'memoryview', 'input', 'help', 'breakpoint']
BANNED_ATTRS = ['bit_length', 'capitalize', 'title', 'swapcase', 'ljust']

# 返回 str / list 的方法（派活模板 §2：这两个列表之外的方法拿不准就不判）
STR_RET_METHODS = frozenset(('upper', 'lower', 'strip', 'lstrip', 'rstrip',
                             'replace', 'join', 'center', 'zfill'))
SEQ_RET_METHODS = frozenset(('split', 'splitlines'))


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


def task_cases(aid):
    """aid = M<task_id>；返回 in/<task_id>.json 的 cases（该份的全部用例），没有就 None。"""
    if not (aid.startswith('M') and aid[1:].isdigit()):
        return None
    path = os.path.join(IN, aid[1:] + '.json')
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f).get('cases')
    except (ValueError, OSError):
        return None


def arg_types(aid):
    """每个参数位置在**该题全部用例**里的类型（'str'/'list'/'tuple'），定不了是 None。"""
    cases = task_cases(aid) or []
    width = 0
    for c in cases:
        width = max(width, len(c.get('args') or []))
    out = []
    for i in range(width):
        kinds = set()
        for c in cases:
            args = c.get('args') or []
            kinds.add(type(args[i]).__name__ if i < len(args) else 'missing')
        if len(kinds) == 1:
            k = next(iter(kinds))
            out.append(k if k in ('str', 'list', 'tuple') else None)
        else:
            out.append(None)
    return tuple(out)


def _arg_names(args):
    names = [a.arg for a in getattr(args, 'posonlyargs', [])]
    names += [a.arg for a in args.args]
    names += [a.arg for a in getattr(args, 'kwonlyargs', [])]
    return names


def _infer(node, env):
    """尽量判一个表达式是 str / list / tuple；判不出返回 None（不是猜，是不知道）。"""
    if isinstance(node, ast.Constant):
        return 'str' if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return 'str'
    if isinstance(node, ast.List):
        return 'list'
    if isinstance(node, ast.Tuple):
        return 'tuple'
    if isinstance(node, ast.ListComp):
        return 'list'
    if isinstance(node, ast.Name):
        return env.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = _infer(node.left, env), _infer(node.right, env)
        if a == b and a in ('str', 'list'):
            return a
        return None
    if isinstance(node, ast.Call):
        f = node.func
        if isinstance(f, ast.Name):
            return {'str': 'str', 'list': 'list', 'tuple': 'tuple',
                    'sorted': 'list'}.get(f.id)
        if isinstance(f, ast.Attribute):
            if f.attr in STR_RET_METHODS:
                return 'str'
            if f.attr in SEQ_RET_METHODS:
                return 'list'
        return None
    if isinstance(node, ast.Subscript):
        v = _infer(node.value, env)
        return 'str' if v == 'str' else None
    return None


def _scan_exprs(node, env, out):
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(n, ast.Subscript):
            sl = n.slice
            if isinstance(sl, ast.Slice) and sl.step is not None:
                out.append((n.lineno, _infer(n.value, env)))
        stack.extend(ast.iter_child_nodes(n))


def _assigned_names(stmts):
    names = set()
    for st in stmts:
        for n in ast.walk(st):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                names.add(n.id)
    return names


def _scan_stmts(stmts, env, out):
    for st in stmts:
        if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner = dict((a, None) for a in _arg_names(st.args))
            _scan_stmts(st.body, inner, out)
            continue
        if isinstance(st, ast.Assign):
            _scan_exprs(st.value, env, out)
            kind = _infer(st.value, env)
            for t in st.targets:
                _scan_exprs(t, env, out)
                if isinstance(t, ast.Name):
                    env[t.id] = kind
                else:
                    for n in ast.walk(t):
                        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                            env[n.id] = None
            continue
        if isinstance(st, ast.AugAssign):
            _scan_exprs(st.value, env, out)
            _scan_exprs(st.target, env, out)
            if isinstance(st.target, ast.Name):
                env[st.target.id] = None
            continue
        if isinstance(st, (ast.For, ast.AsyncFor)):
            _scan_exprs(st.iter, env, out)
            if isinstance(st.target, ast.Name):
                env[st.target.id] = None
            _scan_stmts(st.body, env, out)
            _scan_stmts(st.orelse, env, out)
            continue
        if isinstance(st, (ast.While, ast.If)):
            _scan_exprs(st.test, env, out)
            before = dict(env)
            _scan_stmts(st.body, dict(before), out)
            _scan_stmts(st.orelse, dict(before), out)
            for n in _assigned_names(list(st.body) + list(st.orelse)):
                env[n] = None
            continue
        if isinstance(st, ast.Try):
            before = dict(env)
            _scan_stmts(st.body, dict(before), out)
            for h in st.handlers:
                _scan_stmts(h.body, dict(before), out)
            _scan_stmts(st.orelse, dict(before), out)
            _scan_stmts(st.finalbody, dict(before), out)
            for n in _assigned_names(list(st.body) + list(st.finalbody)):
                env[n] = None
            continue
        _scan_exprs(st, env, out)


def slice_report(tree, arg_types_):
    """带步长切片按对象类型分三路：str（静态 SUBSET）/ list|tuple（不判）/ 定不了（交给运行时）。"""
    found = []
    for f in tree.body:
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            env = {}
            for i, name in enumerate(_arg_names(f.args)):
                env[name] = arg_types_[i] if i < len(arg_types_) else None
            _scan_stmts(f.body, env, found)
    rep = {'str': [], 'seq': [], 'unknown': []}
    for ln, kind in found:
        if kind == 'str':
            rep['str'].append(ln)
        elif kind in ('list', 'tuple'):
            rep['seq'].append(ln)
        else:
            rep['unknown'].append(ln)
    for k in rep:
        rep[k] = sorted(rep[k])
    return rep


def static_check_detail(aid, entry, types=None):
    """-> ((verdict, note) 或 None, slice_report)。"""
    d = os.path.join(POOL, aid)
    with open(os.path.join(d, 'cand.py'), encoding='utf-8') as f:
        src = f.read()
    empty = {'str': [], 'seq': [], 'unknown': []}
    try:
        tree = compile(src, '<cand>', 'exec', ast.PyCF_ONLY_AST)
    except SyntaxError as e:
        return ('INVALID', '不能编译：第 %s 行 %s' % (e.lineno, e.msg)), empty

    rep = slice_report(tree, arg_types(aid) if types is None else types)

    defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    if not any(f.name == entry for f in defs):
        return ('INVALID', '没有定义入口函数 %s' % entry), rep
    if defs[0].name != entry:
        return ('INVALID', '入口不是第一个 def：第一个 def 是 %s' % defs[0].name), rep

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
    if rep['str']:
        issues.append((rep['str'][0],
                       '字符串带步长切片 s[::step]（子集没有，板上 NotImplementedError）'))
    if issues:
        issues.sort()
        ln, what = issues[0]
        return ('SUBSET', '第 %d 行：%s' % (ln, what)), rep
    return None, rep


def static_check(aid, entry, types=None):
    return static_check_detail(aid, entry, types)[0]


def runtime_slice_note(src, entry, cases):
    """定不了类型的带步长切片：用 mpy_sandbox 的 unix 模型（板子同一份配置）跑该份全部用例。

    出 NotImplementedError 就返回 SUBSET 说明（板上字符串负步长切片就是这个错），否则 None。
    """
    if CODE_DIR not in sys.path:
        sys.path.insert(0, CODE_DIR)
    import task_model
    rows = task_model.run_task({'entry': entry, 'src': src, 'cases': cases})
    hits = [(x.get('case_id'), x.get('exc_line')) for x in rows
            if x.get('exc_type') == 'NotImplementedError']
    if not hits:
        return None
    cid, line = hits[0]
    where = ('第 %d 行' % line) if line else '行号未取到'
    return ('%s：字符串带步长切片（板上 NotImplementedError；'
            'MicroPython unix 模型跑了该份全部 %d 个用例，第 %d 个用例报错）'
            % (where, len(rows), cid))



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
    runtime = {}
    paths = {'static_str': [], 'static_seq': [], 'runtime': [],
             'runtime_subset': [], 'other_static': []}
    slice_detail = {}
    for r in rows:
        sc, rep = static_check_detail(r['aid'], r['entry'])
        slice_detail[r['aid']] = rep
        if sc is not None:
            verdicts[r['aid']] = {'aid': r['aid'], 'entry': r['entry'], 'verdict': sc[0],
                                  'witness': None, 'ref_out': None, 'cand_out': None,
                                  'n_tried': 0, 'note': sc[1], 'elapsed': 0.0}
            static[r['aid']] = sc[1]
            if sc[0] == 'SUBSET' and '步长切片' in sc[1]:
                paths['static_str'].append(r['aid'])
            else:
                paths['other_static'].append(r['aid'])
            if sc[0] == 'SUBSET':
                todo.append(r)
        else:
            todo.append(r)
            if rep['unknown']:
                paths['runtime'].append(r['aid'])
                runtime[r['aid']] = rep['unknown']
            elif rep['seq']:
                paths['static_seq'].append(r['aid'])

    print('static done: %d flagged, %d to run' % (len(verdicts), len(todo)), flush=True)
    print('slice paths: str=%d seq=%d runtime=%d' %
          (len(paths['static_str']), len(paths['static_seq']),
           len(paths['runtime'])), flush=True)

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
            if r['aid'] in runtime:
                try:
                    with open(os.path.join(POOL, r['aid'], 'cand.py'), encoding='utf-8') as f:
                        src = f.read()
                    note = runtime_slice_note(src, r['entry'], task_cases(r['aid']) or [])
                except Exception as e:
                    note = None
                    res['note'] = (res.get('note') or '') + '；运行时切片检查失败：%r' % (e,)
                if note:
                    res['verdict'] = 'SUBSET'
                    res['witness'] = None
                    res['ref_out'] = None
                    res['cand_out'] = None
                    res['note'] = note
                    paths['runtime_subset'].append(r['aid'])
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
    slice_paths = {'paths': paths, 'detail': slice_detail,
                   'note': 'paths 每条按 aid 记一份：static_str=静态判字符串切片；'
                           'static_seq=静态判 list/tuple 不判；runtime=定不了，交给 '
                           'MicroPython unix 模型跑该份全部用例；runtime_subset=runtime 里'
                           '模型报 NotImplementedError 判成 SUBSET 的'}
    with open(os.path.join(BASE, 'slice-paths-S2-32.json'), 'w', encoding='utf-8') as f:
        json.dump(slice_paths, f, ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
