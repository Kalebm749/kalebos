"""Kaleb's static checker: a type *foundation*, not a full type system. It checks what it can prove from the source:
declared types of val/var/def against literal and obvious expressions, call arity and argument types for functions
defined in the same program, string arithmetic, and circuits (unknown ports, unwired inputs, wiring to undefined names).
Everything it cannot prove it leaves alone; anything it reports is a real problem in the text."""
from .parser import parse, LINES, TYPES, PTYPES
from .lexer import KalebError
from . import circuit as C

NUMERIC = {'Int', 'Long', 'Double', 'Float'}


def compatible(want, got):
    if want is None or got is None or want == got or want in ('Any', 'AnyVal', 'AnyRef', 'Unit'):
        return True
    if want in NUMERIC and got in NUMERIC:
        return not (want == 'Int' and got in ('Double', 'Float')) and not (want == 'Long' and got in ('Double', 'Float'))
    return False


class Checker:
    def __init__(self):
        self.issues = []
        self.defs = {}              # name -> (params, ptypes, ret)
        self.vars = {}              # name -> declared/inferred type

    def add(self, line, level, msg):
        self.issues.append((line, level, msg))

    def typeof(self, e):
        if not isinstance(e, tuple) or not e:
            return None
        k = e[0]
        if k == 'num':
            return 'Int' if isinstance(e[1], int) else 'Double'
        if k in ('str', 'istr'):
            return 'String'
        if k == 'bool':
            return 'Boolean'
        if k == 'id':
            return self.vars.get(e[1])
        if k == 'call' and isinstance(e[1], tuple) and e[1][0] == 'id':
            n = e[1][1]
            if n in self.defs:
                return self.defs[n][2]
            if n == 'List':
                return 'List'
            return None
        if k == 'bin':
            op, a, b = e[1], self.typeof(e[2]), self.typeof(e[3])
            if op in ('==', '!=', '<', '>', '<=', '>=', '&&', '||'):
                return 'Boolean'
            if op == '+' and 'String' in (a, b):
                return 'String'
            if a in NUMERIC and b in NUMERIC and op in '+-*/%':
                return 'Double' if 'Double' in (a, b) or 'Float' in (a, b) else a if a == b else 'Long' if 'Long' in (a, b) else 'Int'
        return None

    def walk(self, n, line=0):
        if isinstance(n, list):
            for x in n:
                self.walk(x, line)
            return
        if not isinstance(n, tuple) or not n:
            return
        k = n[0]
        if k == 'block':
            for s in n[1]:
                self.stmt(s, LINES.get(id(s), line))
            return
        self.node(n, line)

    def stmt(self, s, line):
        k = s[0] if isinstance(s, tuple) and s else None
        if k == 'val':
            decl = TYPES.get(id(s))
            got = self.typeof(s[2])
            if decl and not compatible(decl, got):
                self.add(line, 'error', f"type mismatch: declared {decl} but the value is {got}")
            if s[1][0] == 'pvar':
                self.vars[s[1][1]] = decl or got
            self.walk(s[2], line)
        elif k == 'def':
            params = s[2] or []
            pts = PTYPES.get(id(params), [None] * len(params))
            ret = TYPES.get(id(s))
            self.defs[s[1]] = (params, pts, ret)
            saved = dict(self.vars)
            for (nm, _), t in zip(params, pts):
                self.vars[nm] = t
            body = s[3]
            got = self.typeof(body) if not (isinstance(body, tuple) and body[0] == 'block') else None
            if ret and not compatible(ret, got):
                self.add(line, 'error', f"def {s[1]}: declared to return {ret} but returns {got}")
            self.walk(body, line)
            self.vars = saved
        elif k == 'circuit':
            self.circuit(s, line)
        else:
            self.node(s, line)

    def node(self, n, line):
        k = n[0]
        if k == 'call' and isinstance(n[1], tuple) and n[1][0] == 'id' and n[1][1] in self.defs:
            params, pts, _ = self.defs[n[1][1]]
            args = n[2] if isinstance(n[2], list) else []
            need = sum(1 for _, d in params if d is None)
            if not (need <= len(args) <= len(params)):
                self.add(line, 'error', f"{n[1][1]} takes {need if need == len(params) else f'{need} to {len(params)}'} argument(s), given {len(args)}")
            else:
                for i, a in enumerate(args):
                    got = self.typeof(a)
                    if i < len(pts) and not compatible(pts[i], got):
                        self.add(line, 'error', f"{n[1][1]}: argument {i + 1} ({params[i][0]}) should be {pts[i]}, got {got}")
        if k == 'bin' and n[1] in ('-', '*', '/', '%'):
            a, b = self.typeof(n[2]), self.typeof(n[3])
            if 'String' in (a, b) and not (n[1] == '*' and 'Int' in (a, b)):
                self.add(line, 'error', f"cannot use '{n[1]}' on a String")
        for x in n[1:]:
            if isinstance(x, (tuple, list)):
                self.walk(x, line)

    def circuit(self, s, line):
        _, name, params, body = s
        kinds, wired_in, names = {}, set(), set()
        for st in body:
            ln = LINES.get(id(st), line)
            if st[0] == 'val' and st[1][0] == 'pvar':
                names.add(st[1][1])
                e = st[2]
                if e[0] == 'call' and e[1][0] == 'id' and e[1][1] in C.SPEC:
                    kinds[st[1][1]] = e[1][1]
        for st in body:
            ln = LINES.get(id(st), line)
            if st[0] == 'bin' and st[1] == '-->':
                self.edge(st, kinds, names, wired_in, ln)
            elif st[0] == 'call' and isinstance(st[1], tuple) and st[1][0] == 'id' and st[1][1] == 'at':
                pass
        for nm, kind in kinds.items():
            if C.SPEC[kind][0] and nm not in wired_in and kind not in ('Ground', 'Button', 'In', 'Input'):
                self.add(LINES.get(id(next((x for x in body if x[0] == 'val' and x[1] == ('pvar', nm)), body[0])), line), 'warning',
                         f"{name}: {kind} '{nm}' has no input wired")

    def edge(self, e, kinds, names, wired_in, ln):
        for side, node in (('l', e[2]), ('r', e[3])):
            if node[0] == 'bin' and node[1] == '-->':
                self.edge(node, kinds, names, wired_in, ln)
        for node in (e[2], e[3]):
            for leaf in self.leaves(node):
                if leaf[0] == 'id' and leaf[1] not in names and leaf[1] not in kinds and leaf[1][:1].islower() and leaf[1] not in ('sc',):
                    self.add(ln, 'warning', f"wire to unknown name '{leaf[1]}'")
        tgt = e[3]
        for leaf in self.leaves(tgt, inputs=True):
            if leaf[0] == 'id':
                wired_in.add(leaf[1])
            elif leaf[0] == 'member' and leaf[1][0] == 'id':
                wired_in.add(leaf[1][1])
                kind = kinds.get(leaf[1][1])
                if kind and leaf[2] not in C.SPEC[kind][1] and not (leaf[2] == 'in' or (leaf[2].startswith('in') and leaf[2][2:].isdigit())):
                    al = C.SPEC[kind][1]
                    self.add(ln, 'error', f"{kind} '{leaf[1][1]}' has no port '{leaf[2]}'" + (f" (ports: {', '.join(al)})" if al else ' (it has a single input)'))

    def leaves(self, n, inputs=False):
        if n[0] == 'tuple':
            r = []
            for x in n[1]:
                r += self.leaves(x, inputs)
            return r
        if n[0] == 'bin' and n[1] == '-->':
            return self.leaves(n[2] if not inputs else n[2], inputs) if not inputs else self.leaves(n[3], inputs)
        return [n]


def check(src):
    """Return [(line, 'error'|'warning', message)] for a Kaleb source text."""
    c = Checker()
    try:
        tree = parse(src)
    except KalebError as e:
        import re
        m = re.match(r'line (\d+): (.*)', str(e))
        return [(int(m.group(1)) if m else 0, 'error', m.group(2) if m else str(e))]
    c.walk(tree)
    return sorted(set(c.issues))
