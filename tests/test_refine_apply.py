"""Refine's apply stage: before/after comparison (compare_impl.py) and exact per-change undo (refine_apply.py)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get('RK_TEST_SCRIPTS', ROOT / 'skills/review-kit/scripts'))

ORIGINAL = textwrap.dedent('''\
    import logging
    log = logging.getLogger("shop")

    def clean(items):
        out = []
        for i in range(len(items)):
            if items[i] is not None and items[i] != "":
                out.append(items[i].strip())
        return out

    def total(prices):
        if not prices:
            raise ValueError("no prices")
        s = 0
        for p in prices:
            s += p
        return s

    def export(rows, name="out.csv"):
        with open(name, "w") as f:
            for r in rows:
                f.write(",".join(map(str, r)) + "\\n")
        log.info("exported %d rows", len(rows))
        return len(rows)
''')

CASES = textwrap.dedent('''\
    import random

    def cases():
        rng = random.Random(0)
        for _ in range(50):
            items = [rng.choice([None, "", " a ", "b", "  "]) for _ in range(rng.randrange(6))]
            yield "shop.core:clean", (items,), {}
        for prices in ([], [1], [1, 2.5], [-3, 3]):
            yield "shop.core:total", (prices,), {}
        yield "shop.core:export", ([[1, 2], [3, 4]],), {}
        yield "shop.core:export", ([],), {"name": "x.csv"}
''')


def sh(*args, cwd=None):
    proc = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, cwd=cwd, timeout=60)
    return proc.returncode, proc.stdout, proc.stderr


class Compare(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.before, self.after = self.tmp / 'before', self.tmp / 'after'
        for side in (self.before, self.after):
            (side / 'shop').mkdir(parents=True)
            (side / 'shop' / '__init__.py').write_text('')
            (side / 'shop' / 'core.py').write_text(ORIGINAL)
        self.cases = self.tmp / 'cases_1.py'
        self.cases.write_text(CASES)

    def compare(self):
        code, out, err = sh(SCRIPTS / 'compare_impl.py', '--before', self.before, '--after', self.after, self.cases)
        return code, json.loads(out.strip().splitlines()[-1]), out

    def rewrite(self, old, new):
        p = self.after / 'shop' / 'core.py'
        text = p.read_text()
        self.assertIn(old, text)
        p.write_text(text.replace(old, new))

    def test_equivalent_rewrite_is_identical(self):
        self.rewrite('''    out = []
    for i in range(len(items)):
        if items[i] is not None and items[i] != "":
            out.append(items[i].strip())
    return out''', '    return [i.strip() for i in items if i]')
        self.rewrite('''    s = 0
    for p in prices:
        s += p
    return s''', '    return sum(prices)')
        code, summary, _ = self.compare()
        self.assertEqual(code, 0, summary)
        self.assertEqual(summary['cases'], 56)
        self.assertEqual(summary['cases_raising'], 1)

    def test_changed_exception_is_a_difference(self):
        self.rewrite('''    if not prices:
        raise ValueError("no prices")
''', '')
        code, summary, out = self.compare()
        self.assertEqual(code, 1)
        self.assertEqual(summary['difference_count'], 1)
        d = summary['differences'][0]
        self.assertEqual(d['before']['raises'], ['ValueError', 'no prices'])
        self.assertEqual(d['after']['result'], 0)
        self.assertIn('total', out)

    def test_file_and_log_effects_are_compared(self):
        self.rewrite('",".join(map(str, r))', '";".join(map(str, r))')
        self.rewrite('log.info("exported', 'log.debug("exported')
        code, summary, _ = self.compare()
        self.assertEqual(code, 1)
        fields = {f for d in summary['differences'] for f in d['fields']}
        self.assertEqual(fields, {'files', 'logs'})

    def test_in_place_mutation_is_a_difference(self):
        self.rewrite('    out = []\n', '    items.sort(key=str)\n    out = []\n')
        code, summary, _ = self.compare()
        self.assertEqual(code, 1)
        self.assertIn('args_after', summary['differences'][0]['fields'])

    def test_missing_target_is_setup_failure_not_a_difference(self):
        self.rewrite('def total(', 'def total_sum(')
        code, summary, _ = self.compare()
        self.assertEqual(code, 2)
        self.assertIn('setup failed', summary['observed'])

    def test_network_is_blocked(self):
        self.cases.write_text('def cases():\n    yield "socket:create_connection", ((\"example.com\", 80),), {"timeout": 2}\n')
        code, summary, _ = self.compare()
        self.assertEqual(code, 0)
        self.assertIn('example.com', summary['blocked_hosts'])


class Journal(unittest.TestCase):
    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.journal = Path(tempfile.mkdtemp()) / 'refine'
        (self.repo / 'a.py').write_text(''.join(f'x{i} = {i}\n' for i in range(40)))
        (self.repo / 'b.py').write_text('B = 1\n')
        (self.repo / '.venv').mkdir()
        (self.repo / '.venv' / 'big').write_text('skip me')

    def run_cmd(self, *args):
        return sh(SCRIPTS / 'refine_apply.py', args[0], '--journal', self.journal, '--root', self.repo, *args[1:])

    def edit(self, name, old, new):
        p = self.repo / name
        p.write_text(p.read_text().replace(old, new))

    def test_baseline_skips_virtualenv(self):
        code, out, _ = self.run_cmd('baseline')
        self.assertEqual(code, 0, out)
        self.assertTrue((self.journal / 'baseline' / 'a.py').exists())
        self.assertFalse((self.journal / 'baseline' / '.venv').exists())

    def test_undo_restores_only_that_change(self):
        original_a = (self.repo / 'a.py').read_bytes()
        self.assertEqual(self.run_cmd('begin', '1', 'a.py')[0], 0)
        self.edit('a.py', 'x1 = 1\n', '')
        (self.repo / 'helpers.py').write_text('def h(): pass\n')
        code, out, _ = self.run_cmd('end', '1', 'helpers.py')
        self.assertEqual(code, 0)
        self.assertIn('+1 -1', out)
        self.run_cmd('begin', '2', 'b.py')
        self.edit('b.py', 'B = 1', 'B = 2')
        self.run_cmd('end', '2')
        code, out, err = self.run_cmd('undo', '1')
        self.assertEqual(code, 0, err)
        self.assertEqual((self.repo / 'a.py').read_bytes(), original_a)
        self.assertFalse((self.repo / 'helpers.py').exists())
        self.assertEqual((self.repo / 'b.py').read_text(), 'B = 2\n')

    def test_undo_under_a_later_change_reverses_the_patch(self):
        self.run_cmd('begin', '1', 'a.py')
        self.edit('a.py', 'x1 = 1\n', 'x1 = 100\n')
        self.run_cmd('end', '1')
        self.run_cmd('begin', '2', 'a.py')
        self.edit('a.py', 'x30 = 30\n', 'x30 = 300\n')
        self.run_cmd('end', '2')
        code, out, err = self.run_cmd('undo', '1')
        self.assertEqual(code, 0, err)
        text = (self.repo / 'a.py').read_text()
        self.assertIn('x1 = 1\n', text)
        self.assertIn('x30 = 300\n', text)

    def test_overlapping_undo_is_refused_and_changes_nothing(self):
        self.run_cmd('begin', '1', 'a.py')
        self.edit('a.py', 'x1 = 1\n', 'x1 = 100\n')
        self.run_cmd('end', '1')
        self.run_cmd('begin', '2', 'a.py')
        self.edit('a.py', 'x1 = 100\n', 'x1 = 200\n')
        self.run_cmd('end', '2')
        before = (self.repo / 'a.py').read_bytes()
        code, _, err = self.run_cmd('undo', '1')
        self.assertEqual(code, 1)
        self.assertIn('Undo the later change first', err)
        self.assertEqual((self.repo / 'a.py').read_bytes(), before)
        self.assertEqual(self.run_cmd('undo', '2')[0], 0)
        self.assertEqual(self.run_cmd('undo', '1')[0], 0)
        self.assertIn('x1 = 1\n', (self.repo / 'a.py').read_text())


if __name__ == '__main__':
    unittest.main()
