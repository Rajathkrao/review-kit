"""run_repro.py, safe_because validation and how both show up in the HTML page and PR comment."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(os.environ.get('RK_TEST_SCRIPTS', ROOT / 'skills/review-kit/scripts'))
RUN = SCRIPTS / 'run_repro.py'
sys.path.insert(0, str(SCRIPTS))
import review_data


def run(source, *files, timeout='20'):
    proc = subprocess.run([sys.executable, str(RUN), '--source', str(source), '--timeout', timeout, *map(str, files)],
                          capture_output=True, text=True, timeout=60)
    return proc.returncode, json.loads(proc.stdout.strip().splitlines()[-1])


class RunRepro(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        pkg = self.tmp / 'src' / 'shop'
        pkg.mkdir(parents=True)
        (pkg / '__init__.py').write_text('')
        (pkg / 'money.py').write_text('def split(total, n):\n    return [total // n] * n\n')
        self.repro = self.tmp / 'repro'
        self.repro.mkdir()

    def write(self, name, body):
        path = self.repro / name
        path.write_text(body)
        return path

    def test_failing_assert_shows_the_bug(self):
        f = self.write('test_F1_split.py', 'from shop.money import split\n'
                       'def test_total():\n    p = split(1000, 3)\n    assert sum(p) == 1000, f"sum {sum(p)}"\n')
        code, [r] = run(self.tmp / 'src', f)
        self.assertEqual((code, r['exit_code']), (1, 1))
        self.assertIn('sum 999', r['observed'])
        self.assertTrue(r['setup_succeeded'])

    def test_passing_repro_clears_the_trigger(self):
        f = self.write('test_F2.py', 'from shop.money import split\ndef test_even():\n    assert split(9, 3) == [3, 3, 3]\n')
        code, [r] = run(self.tmp / 'src', f)
        self.assertEqual(code, 0)
        self.assertIn('1 passed', r['observed'])

    def test_import_failure_is_setup_not_bug(self):
        f = self.write('test_F3.py', 'from shop.missing import x\ndef test_a():\n    pass\n')
        code, [r] = run(self.tmp / 'src', f)
        self.assertEqual(code, 2)
        self.assertFalse(r['setup_succeeded'])

    def test_file_without_tests_is_setup_failure(self):
        f = self.write('test_F4.py', 'x = 1\n')
        self.assertEqual(run(self.tmp / 'src', f)[0], 2)

    def test_outside_network_is_refused_and_reported(self):
        f = self.write('test_F5.py', 'import socket\ndef test_net():\n    socket.create_connection(("example.com", 80), timeout=2)\n')
        code, [r] = run(self.tmp / 'src', f)
        self.assertEqual(code, 1)
        self.assertIn('blocked', r['observed'])
        self.assertEqual(r['blocked_hosts'], ['example.com'])

    def test_timeout(self):
        f = self.write('test_F6.py', 'import time\ndef test_slow():\n    time.sleep(10)\n')
        code, [r] = run(self.tmp / 'src', f, timeout='1')
        self.assertEqual(code, 3)

    def test_files_run_in_parallel_and_report_each(self):
        a = self.write('test_A.py', 'import time\ndef test_a():\n    time.sleep(1)\n')
        b = self.write('test_B.py', 'import time\ndef test_b():\n    time.sleep(1)\n')
        import time
        start = time.perf_counter()
        code, results = run(self.tmp / 'src', a, b)
        self.assertLess(time.perf_counter() - start, 1.9)
        self.assertEqual([r['exit_code'] for r in results], [0, 0])

    def test_cwd_is_a_temp_folder_not_the_repo(self):
        f = self.write('test_F7.py', 'from pathlib import Path\ndef test_write():\n    Path("out.txt").write_text("x")\n')
        run(self.tmp / 'src', f)
        self.assertFalse((self.tmp / 'out.txt').exists())
        self.assertFalse((self.repro / 'out.txt').exists())


def review(**extra):
    f = dict(title='Split loses a cent', body='b', file='shop/money.py', line_start=2, line_end=2,
             severity='important', confidence=95, recommendation='r', evidence='e',
             evidence_status='test-reproduced',
             test_evidence=dict(command='python3 repro/test_F1.py', exit_code=1, observed='sum 999',
                                setup_succeeded=True, target_exercised=True, repro='/tmp/pkg/repro/test_F1.py'))
    return dict(execution_status='completed', verdict='ship-after-fixes', summary='s', findings=[f], **extra)


class SafeBecause(unittest.TestCase):
    def test_valid_and_optional(self):
        review_data.validate_review(review())
        review_data.validate_review(review(safe_because=dict(fact='key has tenant id', proof='traced', evidence='cache.py:4')))

    def test_rejects_bad_proof_or_empty_fact(self):
        for bad in (dict(fact='x', proof='guessed'), dict(fact=' ', proof='ran'), dict(proof='ran')):
            with self.assertRaises(ValueError):
                review_data.validate_review(review(safe_because=bad))

    def test_shown_in_pr_summary_and_html(self):
        import post_review
        import render_html
        pkg = Path(tempfile.mkdtemp())
        data = review(safe_because=dict(fact='only dead cache entries are dropped', proof='ran', evidence='`python3 repro/test_safe.py` passed'))
        data['findings'][0]['id'] = 'F1'
        (pkg / 'findings.json').write_text(json.dumps(data))
        (pkg / 'meta.json').write_text(json.dumps({}))
        body = post_review.evidence_text(data['findings'][0])
        self.assertIn('test_F1.py', body)
        out, _ = render_html.render(pkg)
        html = Path(out).read_text()
        self.assertIn('Safe because:', html)
        self.assertIn('proven by a run', html)
        self.assertIn('test_F1.py', html)


if __name__ == '__main__':
    unittest.main()
