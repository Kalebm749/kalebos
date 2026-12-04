"""`kaleb` command-line tool: run files, one-liners, or an interactive REPL."""
import sys

from .interp import Interpreter, KalebError
from .values import show

USAGE = """Kaleb %s
usage: kaleb [file.kb]      run a program
       kaleb --self file.kb   run it with the Kaleb-written Kaleb (lexer, parser and evaluator in Kaleb)
       kaleb --self2 file.kb  ... inside a second copy of itself (the fixed point; slow)
       kaleb -e 'code'      evaluate an expression
       kaleb --version      print the version (from the VERSION file)
       kaleb                interactive REPL"""


def autopower(it):
    """A file whose program is a circuit: switch on `Main` (or the last circuit) if nothing did."""
    cs = [c for c in it.circuits if not c.powered]
    if not cs:
        return
    main = next((c for c in cs if c.cname == 'Main'), cs[-1])
    print(main.power().to_text())


def repl(it):
    from . import __version__
    print(f'Kaleb {__version__} - the language of KalebOS. Ctrl-D to exit.')
    buf = ''
    while True:
        try:
            line = input('kaleb> ' if not buf else '  ...> ')
        except EOFError:
            print()
            return
        buf += line + '\n'
        if buf.count('{') > buf.count('}') or buf.count('(') > buf.count(')'):
            continue
        try:
            v = it.run(buf)
            if v is not None:
                print(f'res: {show(v)}')
        except KalebError as e:
            print(f'error: {e}')
        buf = ''


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    from . import __version__
    it = Interpreter()
    try:
        if not argv:
            repl(it)
        elif argv[0] in ('-V', '--version'):
            print(f'kaleb {__version__}')
        elif argv[0] in ('-h', '--help'):
            print(USAGE % __version__)
        elif argv[0] in ('--self', '--self2') and len(argv) > 1:
            from . import selfhost
            with open(argv[1]) as f:
                selfhost.run(f.read(), 2 if argv[0] == '--self2' else 1)
        elif argv[0] == '-e':
            v = it.run(argv[1])
            if v is not None:
                print(show(v))
        else:
            with open(argv[0]) as f:
                it.run(f.read())
            autopower(it)
    except KalebError as e:
        print(f'kaleb: {e}', file=sys.stderr)
        return 1
    return 0
