import sys
import os
import json
import copy
import time
import signal

BASE = os.path.dirname(os.path.abspath(__file__))
PER_CALL = 1.0


class CallTimeout(Exception):
    pass


def _alarm(signum, frame):
    raise CallTimeout()


def main():
    aid = sys.argv[1]
    d = os.path.join(BASE, 'pool', aid)
    entry = open(os.path.join(d, 'entry.txt')).read().strip()
    src = open(os.path.join(d, 'cand.py')).read()
    cache_path = os.path.join(BASE, 'cache', entry + '.json')
    cache = json.load(open(cache_path))
    inputs = cache['inputs']
    refs = cache['refs']
    out_path = os.path.join(BASE, 'res', aid + '.json')

    res = {'aid': aid, 'entry': entry, 'verdict': 'SAME', 'witness': None,
           'ref_out': None, 'cand_out': None, 'n_tried': 0, 'note': ''}

    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 * 1024 * 1024, 2 * 1024 * 1024 * 1024))
    except Exception:
        pass

    signal.signal(signal.SIGALRM, _alarm)

    g = {'__name__': 'cand_' + aid, '__file__': os.path.join(d, 'cand.py')}
    try:
        exec(compile(src, '<cand>', 'exec'), g)
    except BaseException as e:
        res['verdict'] = 'INVALID'
        res['note'] = '模块加载时抛异常 ' + type(e).__name__ + ': ' + str(e)[:80]
        json.dump(res, open(out_path, 'w'))
        return

    fn = g.get(entry)
    if not callable(fn):
        res['verdict'] = 'INVALID'
        res['note'] = '入口 %s 不是可调用对象' % entry
        json.dump(res, open(out_path, 'w'))
        return

    # 跑完全部输入（不只跑到第一个不同），n_tried 记实际调用次数
    t0 = time.time()
    timeouts = 0
    budget = 120.0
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
            if timed:
                res['note'] = '候选调用超过 %d 秒未返回（第 %d 个输入）' % (int(PER_CALL), i + 1)
            else:
                res['note'] = '第 %d 个输入结果不同' % (i + 1)
        if timeouts >= 3 or (time.time() - t0) > budget:
            res['note'] = (res['note'] + '；' if res['note'] else '') + \
                '跑满 %d/%d 个输入后因超时/用时上限提前停' % (i + 1, len(inputs))
            break

    if res['verdict'] == 'SAME':
        if res['n_tried'] == len(inputs):
            res['note'] = '全部 %d 个输入结果一致' % res['n_tried']
        else:
            res['note'] = ('只跑到第 %d/%d 个输入（用时上限），未发现不同'
                           % (res['n_tried'], len(inputs)))
    json.dump(res, open(out_path, 'w'))


if __name__ == '__main__':
    main()
