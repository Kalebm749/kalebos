"""Differential test: every program in tests/selfhost/ must behave identically on the Python interpreter and on
the Kaleb-written one (src/kaleb/self/*.kb running on the Python interpreter). Usage: python3 tests/selfhost_diff.py [name...]"""
import glob, json, os, sys, time
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
sys.path.insert(0, os.path.join(ROOT, 'src'))
from kaleb import Interpreter
from kaleb.lexer import KalebError
SELF = os.path.join(ROOT, 'src', 'kaleb', 'self')


def host(src):
    out = []
    i = Interpreter(out=out.append)
    try:
        v = i.run(src)
        return ''.join(out), repr(v), ''
    except KalebError as e:
        return ''.join(out), '', str(e)


def make(stage=1):
    out = []
    i = Interpreter(out=out.append)
    files = ['eval'] if stage == 1 else ['lex', 'parse', 'eval', 'driver']
    for f in files:
        with open(os.path.join(SELF, f + '.kb')) as fh:
            i.run(fh.read())
    return i, out


def guest(src, stage=1):
    i, out = make(stage)
    if stage == 1:
        i.run('def kbRunHost(src: String): Any = { val ast = try { Meta.parse(src) } catch { case e: RuntimeException => Meta.failFinal(Meta.excMsg(e)) }; evalAst(ast) }')
    call = {1: 'kbRunHost(%s)', 2: 'kbRun(%s)', 3: 'bootstrap(%s)'}[stage]
    try:
        v = i.run(call % json.dumps(src))
        return ''.join(out), repr(v), ''
    except KalebError as e:
        return ''.join(out), '', str(e)


def main(names, stage=1):
    bad = 0
    for p in sorted(glob.glob(os.path.join(ROOT, 'tests', 'selfhost', '*.kb'))):
        if names and not any(n in p for n in names):
            continue
        src = open(p).read()
        t = time.time()
        h, g = host(src), guest(src, stage)
        ok = h == g
        print(('ok  ' if ok else 'DIFF'), os.path.basename(p), '%.1fs' % (time.time() - t))
        if not ok:
            bad += 1
            print('  host :', h); print('  guest:', g)
    return bad


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    stage = 3 if '--stage3' in sys.argv else 2 if '--stage2' in sys.argv else 1
    sys.exit(1 if main(args, max(stage, 2)) else 0)
