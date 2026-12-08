"""S2-32：judge 静态 SUBSET 规则对齐派活模板 §2（切片 / swapcase / ljust）。

对谁跑：默认 judge.py；`JUDGE_PATH=judge.v1.py python3 -m unittest test_judge_subset`
可以拿旧版（v1）跑出红，证明这些用例真的能看出差别。

三条切片路径：
  A 能确定是字符串 -> 静态判 SUBSET
  B 能确定是 list/tuple -> 不静态判
  C 定不了类型 -> 不静态判，交给 MicroPython unix 模型跑该份全部用例
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'code')


def load_judge():
    path = os.environ.get('JUDGE_PATH', os.path.join(HERE, 'judge.py'))
    if not os.path.isabs(path):
        path = os.path.join(HERE, path)
    spec = importlib.util.spec_from_file_location('judge_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


judge = load_judge()
if CODE not in sys.path:
    sys.path.insert(0, CODE)


def verdict_of(res):
    return None if res is None else res[0]


class StaticCheckBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='s232-')
        self.pool = os.path.join(self.tmp, 'pool')
        self.indir = os.path.join(self.tmp, 'in')
        os.makedirs(self.pool)
        os.makedirs(self.indir)
        judge.POOL = self.pool
        if hasattr(judge, 'IN'):
            judge.IN = self.indir

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, src, entry, cases):
        aid = str(cases[0]['case_id']) if cases else 'x'
        d = os.path.join(self.pool, 'M' + aid)
        os.makedirs(d)
        with open(os.path.join(d, 'cand.py'), 'w', encoding='utf-8') as f:
            f.write(src)
        with open(os.path.join(d, 'entry.txt'), 'w', encoding='utf-8') as f:
            f.write(entry + '\n')
        with open(os.path.join(self.indir, aid + '.json'), 'w', encoding='utf-8') as f:
            json.dump({'task_id': int(aid) if aid.isdigit() else 0,
                       'entry': entry, 'src': src, 'cases': cases}, f)
        return judge.static_check('M' + aid, entry)


def case(args, expect=0, cid=1):
    return {'case_id': cid, 'args': args, 'expect': expect}


class TestSteppedSlice(StaticCheckBase):
    def test_list_param_reverse_is_not_subset(self):
        # xs 的每个用例参数都是 list：板上 lst[::-1] 可用，不能判 SUBSET
        res = self.check('def f(xs):\n    return xs[::-1]\n', 'f',
                         [case([[1, 2, 3]], [3, 2, 1])])
        self.assertIsNone(verdict_of(res), res)

    def test_string_literal_reverse_is_subset(self):
        res = self.check('def f(s):\n    return "ab"[::-1]\n', 'f',
                         [case(['ab'], 'ba')])
        self.assertEqual(verdict_of(res), 'SUBSET', res)

    def test_str_param_reverse_is_subset(self):
        # 入口参数，用例里全是 str -> 静态 SUBSET
        res = self.check('def f(s):\n    return s[::-1]\n', 'f',
                         [case(['ab'], 'ba'), case(['xyz'], 'zyx')])
        self.assertEqual(verdict_of(res), 'SUBSET', res)

    def test_unknown_param_type_is_not_static_subset(self):
        # 参数类型定不了（全是 int）：不静态判，留给运行时
        res = self.check('def f(x):\n    return x[::-1]\n', 'f',
                         [case([7], 7)])
        self.assertIsNone(verdict_of(res), res)


class TestBannedAttrs(StaticCheckBase):
    def test_swapcase_is_subset(self):
        res = self.check('def f(s):\n    return s.swapcase()\n', 'f',
                         [case(['aB'], 'Ab')])
        self.assertEqual(verdict_of(res), 'SUBSET', res)

    def test_ljust_is_subset(self):
        res = self.check('def f(s):\n    return s.ljust(3)\n', 'f',
                         [case(['a'], 'a  ')])
        self.assertEqual(verdict_of(res), 'SUBSET', res)

    def test_title_still_subset(self):
        res = self.check('def f(s):\n    return s.title()\n', 'f',
                         [case(['ab'], 'Ab')])
        self.assertEqual(verdict_of(res), 'SUBSET', res)


class TestRegressions(StaticCheckBase):
    def test_float_division_still_subset(self):
        res = self.check('def f(a):\n    return a / 2\n', 'f', [case([4], 2)])
        self.assertEqual(verdict_of(res), 'SUBSET', res)

    def test_import_still_subset(self):
        res = self.check('import os\n\n\ndef f(a):\n    return a\n', 'f',
                         [case([4], 4)])
        self.assertEqual(verdict_of(res), 'SUBSET', res)


class TestRuntimeSlice(unittest.TestCase):
    """路径 C：定不了类型的带步长切片，用 MicroPython unix 模型跑全部用例。"""

    def test_runtime_string_slice_is_subset(self):
        note = judge.runtime_slice_note(
            'def f(s):\n    return s[::-1]\n', 'f',
            [{'case_id': 0, 'args': ['abc'], 'expect': 'cba'}])
        self.assertIsNotNone(note)
        self.assertIn('NotImplementedError', note)
        self.assertIn('第 2 行', note)

    def test_runtime_list_slice_is_not_subset(self):
        note = judge.runtime_slice_note(
            'def f(xs):\n    return xs[::-1]\n', 'f',
            [{'case_id': 0, 'args': [[1, 2, 3]], 'expect': [3, 2, 1]}])
        self.assertIsNone(note)


if __name__ == '__main__':
    unittest.main()
