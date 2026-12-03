"""Kaleb in Kaleb: the lexer, parser and evaluator written in Kaleb must agree exactly with the Python ones."""
import glob, json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import selfhost_diff as D
from kaleb import Interpreter
from kaleb import selfhost
from kaleb.lexer import tokenize, KalebError
from kaleb.parser import parse

ROOT = D.ROOT
CORPUS = sorted(glob.glob(os.path.join(ROOT, 'tests', 'selfhost', '*.kb')))
REAL = (CORPUS + sorted(glob.glob(os.path.join(ROOT, 'src', 'kalebos', '*', '*.kb'))) + sorted(glob.glob(os.path.join(ROOT, 'src', 'kaleb', 'self', '*.kb')))
        + sorted(glob.glob(os.path.join(ROOT, 'examples', '*.kb'))))


def norm(x):
    if isinstance(x, tuple):
        return tuple(norm(y) for y in x)
    if isinstance(x, list):
        return [norm(y) for y in x]
    return x


class SelfHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.it = selfhost.load()

    def test_lexer_matches_python_on_every_kaleb_file_in_the_repo(self):
        for f in REAL:
            src = open(f).read()
            self.it.globals.define('SRC', src)
            try:
                exp = tokenize(src)
            except KalebError:
                continue            # the error cases are compared in test_parse_errors_are_identical
            got = [tuple(t) if isinstance(t, tuple) else t for t in self.it.run('tokenize(SRC)')]
            self.assertEqual(exp, got, f)

    def test_parser_builds_identical_trees_on_every_kaleb_file_in_the_repo(self):
        for f in REAL:
            src = open(f).read()
            self.it.globals.define('SRC', src)
            try:
                exp = norm(parse(src))
            except KalebError:
                continue
            self.assertEqual(exp, norm(self.it.run('parseSource(SRC)')), f)

    def test_parse_errors_are_identical(self):
        for src in ('val x = (1 +\n', 'def f(x: Int) = x +* 2\n', 'val s = "abc\n', "val c = 'ab'\n", 'List(1,\n', 'x match { case }\n', 'val = 3\n'):
            self.it.globals.define('SRC', src)
            with self.assertRaises(KalebError) as a:
                parse(src)
            with self.assertRaises(KalebError) as b:
                self.it.run('parseSource(SRC)')
            self.assertEqual(str(a.exception), str(b.exception), src)

    def test_programs_behave_identically_on_the_kaleb_written_interpreter(self):
        for p in CORPUS:
            src = open(p).read()
            self.assertEqual(D.host(src), D.guest(src, 2), os.path.basename(p))

    def test_fixed_point_kaleb_in_kaleb_in_kaleb(self):
        # the implementation loads its own source as a program and runs the program inside that copy
        for name in ('t02_core', 't04_classes', 't05_control', 't08_errors2', 't15_method_error'):
            src = open(os.path.join(ROOT, 'tests', 'selfhost', name + '.kb')).read()
            self.assertEqual(D.host(src), D.guest(src, 3), name)

    def test_cli_runs_a_program_on_the_kaleb_written_kaleb(self):
        out = []
        selfhost.run('println(List(1, 2, 3).map(_ * 2).sum)', 1, out=out.append)
        self.assertEqual(''.join(out).strip(), '12')


if __name__ == '__main__':
    unittest.main(verbosity=1)
