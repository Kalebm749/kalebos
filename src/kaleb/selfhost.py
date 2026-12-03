"""Run Kaleb programs with the implementation of Kaleb that is itself written in Kaleb (src/kaleb/self/*.kb).

depth 1: the Kaleb-written lexer, parser and evaluator run on the Python host.
depth 2: that implementation loads its own source as a program and runs the program inside the copy (the fixed point).
The Python interpreter stays as the bootstrap: it provides the data types, standard library, circuit engine and the primitives of the Meta module."""
import json
import os

from .interp import Interpreter

SELF = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'self')
FILES = ('lex', 'parse', 'eval', 'driver')


def load(interp=None, out=None):
    """An interpreter with the Kaleb-written implementation loaded."""
    it = interp or Interpreter(out=out)
    for name in FILES:
        with open(os.path.join(SELF, name + '.kb')) as fh:
            it.run(fh.read())
    return it


def run(src, depth=1, out=None, interp=None):
    it = load(interp, out)
    it.globals.define('SELF_SRC', src)
    return it.run('bootstrap(SELF_SRC)' if depth >= 2 else 'kbRun(SELF_SRC)')
