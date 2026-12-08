import os
import sys
import json
import copy
import signal

BASE = os.path.dirname(os.path.abspath(__file__))
POOL = os.path.join(BASE, 'pool')
LOWER = 'abcdefghijklmnopqrstuvwxyz'


def isnum(x):
    return isinstance(x, int) and not isinstance(x, bool)


def depth_ok(v, d=1):
    if isinstance(v, list):
        if d > 4:
            return False
        return all(depth_ok(x, d + 1) for x in v)
    return isnum(v)


def pairs_ok(iv, lo, hi, sorted_disjoint=False):
    if not isinstance(iv, list) or len(iv) > 100:
        return False
    prev_end = None
    for it in iv:
        if not (isinstance(it, list) and len(it) == 2):
            return False
        s, e = it
        if not (isnum(s) and isnum(e)) or not (lo <= s <= e <= hi):
            return False
        if sorted_disjoint and prev_end is not None and s <= prev_end:
            return False
        prev_end = e
    return True


def rect_ok(m, maxd=20, vals=(-1000, 1000)):
    if not isinstance(m, list) or len(m) > maxd:
        return False
    if not m:
        return True
    if not isinstance(m[0], list) or len(m[0]) > maxd:
        return False
    w = len(m[0])
    for row in m:
        if not isinstance(row, list) or len(row) != w:
            return False
        for x in row:
            if not (isnum(x) and vals[0] <= x <= vals[1]):
                return False
    return True


def paren_ok(s, balanced=False):
    if not isinstance(s, str) or len(s) > 200:
        return False
    if any(c not in '()' for c in s):
        return False
    if balanced:
        d = 0
        for c in s:
            d += 1 if c == '(' else -1
            if d < 0:
                return False
        return d == 0
    return True


def words_ok(s, alpha):
    if not isinstance(s, str) or len(s) > 200:
        return False
    if any(c not in alpha + ' ' for c in s):
        return False
    if '  ' in s or (s and (s[0] == ' ' or s[-1] == ' ')):
        return False
    return True


ROMANS = None


def roman_set():
    global ROMANS
    if ROMANS is None:
        syms = ['M', 'CM', 'D', 'CD', 'C', 'XC', 'L', 'XL', 'X', 'IX', 'V', 'IV', 'I']
        vals = [1000, 900, 500, 400, 100, 90, 50, 40, 10, 9, 5, 4, 1]
        out = set()
        for n in range(1, 4000):
            x = n
            s = []
            i = 0
            while i < 13:
                while x >= vals[i]:
                    x -= vals[i]
                    s.append(syms[i])
                i += 1
            out.add(''.join(s))
        ROMANS = out
    return ROMANS



def valid(entry, args):
    a = args
    if entry == 'binary_gap':
        n = a[0]
        return isnum(n) and (-1000 <= n <= 10 ** 6 or n == 2 ** 31 - 1)
    if entry == 'caesar_shift':
        return isinstance(a[0], str) and len(a[0]) <= 200 and isnum(a[1]) and abs(a[1]) <= 1000
    if entry == 'clamp_list':
        return (isinstance(a[0], list) and len(a[0]) <= 200
                and all(isnum(x) and -10000 <= x <= 10000 for x in a[0])
                and isnum(a[1]) and isnum(a[2])
                and -10000 <= a[1] <= 10000 and -10000 <= a[2] <= 10000)
    if entry == 'coin_change_ways':
        c = a[0]
        return (isinstance(c, list) and len(c) <= 12 and len(set(c)) == len(c)
                and all(isnum(x) and 1 <= x <= 1000 for x in c)
                and isnum(a[1]) and 0 <= a[1] <= 200)
    if entry in ('collapse_adjacent', 'compress', 'remove_dups'):
        if not isinstance(a[0], str) or len(a[0]) > 200:
            return False
        if entry == 'compress':
            alpha = LOWER + LOWER.upper()
        else:
            alpha = LOWER
        return all(c in alpha for c in a[0])
    if entry == 'count_divisors':
        return isnum(a[0]) and -100 <= a[0] <= 10 ** 6
    if entry in ('count_inversions', 'max_gap', 'max_subarray_sum', 'second_largest', 'lis_len'):
        return (isinstance(a[0], list) and len(a[0]) <= 200
                and all(isnum(x) and -10000 <= x <= 10000 for x in a[0]))
    if entry == 'count_islands':
        g = a[0]
        if not isinstance(g, list) or len(g) > 30:
            return False
        if not g:
            return True
        w = len(g[0])
        return (w <= 30 and all(isinstance(r, list) and len(r) == w
                                and all(isnum(x) and x in (0, 1) for x in r) for r in g))
    if entry in ('count_leaves', 'flatten_sum', 'max_depth', 'sum_by_depth'):
        return isinstance(a[0], list) and depth_ok(a[0])
    if entry == 'count_primes_below':
        return isnum(a[0]) and -10 <= a[0] <= 5000
    if entry == 'count_substr':
        return (isinstance(a[0], str) and isinstance(a[1], str) and len(a[0]) <= 200
                and len(a[1]) <= 10 and all(c in LOWER for c in a[0] + a[1]))
    if entry in ('count_vowels', 'swap_case'):
        return isinstance(a[0], str) and len(a[0]) <= 200
    if entry in ('digit_root', 'digit_sum'):
        return isnum(a[0]) and abs(a[0]) < 2 ** 31
    if entry == 'edit_distance':
        return (isinstance(a[0], str) and isinstance(a[1], str) and len(a[0]) <= 40
                and len(a[1]) <= 40 and all(c in LOWER for c in a[0] + a[1]))
    if entry == 'eval_expr':
        e = a[0]
        if not isinstance(e, str) or not 1 <= len(e) <= 120:
            return False
        if any(c not in '0123456789+-*/()' for c in e):
            return False
        d = 0
        for c in e:
            if c == '(':
                d += 1
            elif c == ')':
                d -= 1
                if d < 0:
                    return False
        return d == 0
    if entry == 'insert_interval':
        return (pairs_ok(a[0], -1000, 1000, True)
                and isinstance(a[1], list) and len(a[1]) == 2
                and isnum(a[1][0]) and isnum(a[1][1])
                and -1000 <= a[1][0] <= a[1][1] <= 1000)
    if entry == 'int_to_base':
        return isnum(a[0]) and abs(a[0]) <= 10 ** 6 and isnum(a[1]) and 2 <= a[1] <= 36
    if entry == 'int_to_roman':
        return isnum(a[0]) and 1 <= a[0] <= 3999
    if entry == 'interval_intersection':
        return (pairs_ok(a[0], -1000, 1000, True) and pairs_ok(a[1], -1000, 1000, True)
                and len(a[0]) <= 5 and len(a[1]) <= 5)
    if entry == 'is_armstrong':
        return isnum(a[0]) and -1000 <= a[0] <= 100000
    if entry == 'is_palindrome':
        return (isinstance(a[0], str) and len(a[0]) <= 200
                and all(c in LOWER + LOWER.upper() + ' ' for c in a[0]))
    if entry == 'justify_lines':
        w = a[0]
        if not (isinstance(w, list) and len(w) <= 40 and isnum(a[1]) and 5 <= a[1] <= 80):
            return False
        return all(isinstance(x, str) and 1 <= len(x) <= a[1]
                   and all(c in LOWER for c in x) for x in w)
    if entry == 'lcm':
        return isnum(a[0]) and isnum(a[1]) and -20 <= a[0] <= 1000 and -20 <= a[1] <= 1000
    if entry in ('lcs_len',):
        return (isinstance(a[0], str) and isinstance(a[1], str) and len(a[0]) <= 60
                and len(a[1]) <= 60 and all(c in LOWER for c in a[0] + a[1]))
    if entry == 'longest_common_prefix':
        w = a[0]
        return (isinstance(w, list) and len(w) <= 50
                and all(isinstance(x, str) and len(x) <= 100
                        and all(c in LOWER for c in x) for x in w))
    if entry == 'longest_palindrome_len':
        return (isinstance(a[0], str) and len(a[0]) <= 200
                and all(c in LOWER for c in a[0]))
    if entry in ('longest_valid_parens', 'min_add_to_valid'):
        return paren_ok(a[0])
    if entry in ('longest_word', 'reverse_words'):
        return words_ok(a[0], LOWER)
    if entry == 'title_words':
        return words_ok(a[0], LOWER + LOWER.upper())
    if entry in ('merge_intervals', 'total_covered'):
        return pairs_ok(a[0], -1000, 1000) and len(a[0]) <= 100
    if entry == 'remove_outer_parens':
        return paren_ok(a[0], True)
    if entry == 'roman_to_int':
        return (isinstance(a[0], str) and 1 <= len(a[0]) <= 15
                and a[0] in roman_set())
    if entry in ('rotate90', 'spiral_order', 'transpose'):
        return rect_ok(a[0])
    if entry == 'run_length_encode':
        return (isinstance(a[0], str) and len(a[0]) <= 200
                and all(c in LOWER + LOWER.upper() for c in a[0]))
    if entry == 'simplify_path':
        return (isinstance(a[0], str) and 1 <= len(a[0]) <= 200 and a[0][0] == '/'
                and all(c in LOWER + '0123456789./' for c in a[0]))
    if entry == 'sum_multiples':
        return (isnum(a[0]) and isnum(a[1]) and -20 <= a[0] <= 2000
                and -20 <= a[1] <= 50)
    return False


def run(src, entry, args):
    g = {'__name__': 'v'}
    exec(compile(src, '<x>', 'exec'), g)
    fn = g[entry]

    def _alarm(signum, frame):
        raise TimeoutError()
    signal.signal(signal.SIGALRM, _alarm)
    signal.setitimer(signal.ITIMER_REAL, 2.0)
    try:
        out = fn(*copy.deepcopy(args))
        return type(out).__name__ + ':' + repr(out)
    except TimeoutError:
        return 'TIMEOUT'
    except BaseException as e:
        return 'EXC:' + type(e).__name__
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)


def main():
    rows = [json.loads(l) for l in open(os.path.join(BASE, 'verdict.jsonl'))]
    bad = []
    nd = 0
    for r in rows:
        if r['verdict'] != 'DIFF':
            continue
        nd += 1
        w = r['witness']
        e = open(os.path.join(POOL, r['aid'], 'entry.txt')).read().strip()
        if not valid(e, w):
            bad.append((r['aid'], '见证不在 spec 范围', w))
            continue
        cand = open(os.path.join(POOL, r['aid'], 'cand.py')).read()
        ref = open(os.path.join(POOL, r['aid'], 'ref.py')).read()
        got = run(cand, e, w)
        exp = run(ref, e, w)
        if got != r['cand_out']:
            bad.append((r['aid'], '重跑 cand 不一致 %s != %s' % (got, r['cand_out']), w))
        elif exp != r['ref_out']:
            bad.append((r['aid'], '重跑 ref 不一致 %s != %s' % (exp, r['ref_out']), w))
        elif got == exp:
            bad.append((r['aid'], '两边相同 %s' % got, w))
    print('checked DIFF:', nd, 'problems:', len(bad))
    for b in bad[:20]:
        print(b)


if __name__ == '__main__':
    main()
