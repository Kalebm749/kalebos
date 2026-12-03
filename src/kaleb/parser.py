"""Kaleb parser: tokens -> tuple-based AST."""
from .lexer import tokenize, KalebError, MODIFIERS

BINPREC = {
    '-->': 1,
    '||': 2, '&&': 3, '==': 4, '!=': 4, '<': 5, '>': 5, '<=': 5, '>=': 5,
    '::': 6, ':+': 6, '+': 7, '-': 7, '++': 7, '->': 7, '*': 8, '/': 8, '%': 8,
}
EXPR_START_OPS = {'(', '{', '-', '!', '_', '['}


TYPES = {}          # id(val/def node) -> declared type name (first token), for the static checker
PTYPES = {}         # id(params list) -> [declared parameter type names]
LINES = {}          # id(statement node) -> source line, so runtime errors can say where


class Parser:
    def __init__(self, src):
        self.t = tokenize(src)
        self.p = 0
        self.ph = 0  # placeholder counter

    # ---- token helpers ----
    def peek(self, k=0):
        return self.t[min(self.p + k, len(self.t) - 1)]

    def next(self):
        tok = self.t[self.p]
        if tok[0] != 'eof':
            self.p += 1
        return tok

    def is_op(self, v, k=0):
        t = self.peek(k)
        return t[0] == 'op' and t[1] == v

    def is_kw(self, v, k=0):
        t = self.peek(k)
        return t[0] == 'kw' and t[1] == v

    def accept_op(self, v):
        if self.is_op(v):
            self.p += 1
            return True
        return False

    def accept_kw(self, v):
        if self.is_kw(v):
            self.p += 1
            return True
        return False

    def err(self, msg):
        t = self.peek()
        raise KalebError(f'line {t[2]}: {msg} (near {t[1]!r})')

    def expect_op(self, v):
        if not self.accept_op(v):
            self.err(f'expected {v!r}')

    def expect_id(self):
        t = self.peek()
        if t[0] != 'id':
            self.err('expected identifier')
        self.p += 1
        return t[1]

    def skip_nl(self):
        while self.peek()[0] == 'nl':
            self.p += 1

    # ---- program / statements ----
    def parse_program(self):
        stmts = self.parse_stmts(lambda: self.peek()[0] == 'eof')
        return ('block', stmts, False)

    def parse_stmts(self, stop):
        stmts = []
        self.skip_nl()
        while not stop():
            if self.peek()[0] == 'eof':
                self.err('unexpected end of input')
            ln = self.peek()[2]
            st = self.parse_stmt()
            LINES[id(st)] = ln
            stmts.append(st)
            if not stop() and self.peek()[0] != 'nl':
                self.err('expected end of statement')
            self.skip_nl()
        return stmts

    def parse_stmt(self):
        t0 = self.peek()
        if t0[0] == 'id' and t0[1] in ('circuit', 'component') and self.peek(1)[0] == 'id' \
                and (self.is_op('{', 2) or self.is_op('(', 2)):
            return self.parse_circuit()
        while self.peek()[0] == 'id' and self.peek()[1] in MODIFIERS:
            self.p += 1
        t = self.peek()
        if t[0] == 'kw':
            k = t[1]
            if k == 'import':
                parts = []
                while self.peek()[0] not in ('nl', 'eof'):
                    parts.append(str(self.peek()[1]))
                    self.p += 1
                return ('import', ''.join(parts[1:]) if parts[:1] == ['import'] else ''.join(parts))
            if k in ('val', 'var'):
                return self.parse_val()
            if k == 'def':
                return self.parse_def()
            if k in ('class', 'object', 'trait'):
                return self.parse_class(False)
            if k == 'case' and (self.is_kw('class', 1) or self.is_kw('object', 1)):
                self.p += 1
                return self.parse_class(True)
            if k == 'type':
                while self.peek()[0] not in ('nl', 'eof'):
                    self.p += 1
                return ('nop',)
        return self.parse_expr_stmt()

    def parse_circuit(self):
        self.p += 1
        name = self.expect_id()
        params = self.parse_params() if self.is_op('(') else []
        self.skip_nl()
        self.expect_op('{')
        body = self.parse_stmts(lambda: self.is_op('}'))
        self.expect_op('}')
        return ('circuit', name, params, body)

    def parse_val(self):
        mutable = self.next()[1] == 'var'
        if self.peek()[0] == 'id' and (self.is_op(':', 1) or self.is_op('=', 1)):
            pat = ('pvar', self.next()[1])
        else:
            pat = self.parse_pattern()
        ann = None
        if self.accept_op(':'):
            ann = self.skip_type()
        self.expect_op('=')
        self.skip_nl()
        e = self.parse_expr()
        node = ('val', pat, e, mutable)
        if ann:
            TYPES[id(node)] = ann
        return node

    def parse_expr_stmt(self):
        e = self.parse_expr()
        t = self.peek()
        if t[0] == 'op' and t[1] in ('=', '+=', '-=', '*=', '/='):
            if e[0] not in ('id', 'member'):
                self.err('invalid assignment target')
            self.p += 1
            self.skip_nl()
            rhs = self.parse_expr()
            if t[1] != '=':
                rhs = ('bin', t[1][0], e, rhs)
            return ('assign', e, rhs)
        return e

    # ---- types (parsed and discarded) ----
    def skip_type(self):
        first = None
        while True:
            if self.accept_op('('):
                depth = 1
                while depth:
                    t = self.next()
                    if t[0] == 'eof':
                        self.err('bad type')
                    if t[0] == 'op' and t[1] == '(':
                        depth += 1
                    elif t[0] == 'op' and t[1] == ')':
                        depth -= 1
            else:
                t = self.peek()
                if t[0] not in ('id', 'kw') or t[1] in ('val',):
                    self.err('expected type')
                self.p += 1
                if first is None:
                    first = t[1]
                while self.is_op('.') and self.peek(1)[0] == 'id':
                    self.p += 2
                if self.is_op('['):
                    self.skip_brackets()
            if self.accept_op('*'):
                pass
            if self.is_op('=>'):
                self.p += 1
                continue
            if self.is_kw('with'):
                self.p += 1
                continue
            break
        return first

    def skip_brackets(self):
        depth = 0
        while True:
            t = self.next()
            if t[0] == 'eof':
                self.err('unbalanced [')
            if t[0] == 'op' and t[1] == '[':
                depth += 1
            elif t[0] == 'op' and t[1] == ']':
                depth -= 1
                if depth == 0:
                    return

    # ---- definitions ----
    def parse_params(self):
        params, ptypes = [], []
        self.expect_op('(')
        while not self.is_op(')'):
            while self.peek()[0] == 'id' and self.peek()[1] in MODIFIERS:
                self.p += 1
            if self.peek()[0] == 'kw' and self.peek()[1] in ('val', 'var'):
                self.p += 1
            name = self.expect_id()
            default = None
            pt = None
            if self.accept_op(':'):
                pt = self.skip_type()
            if self.accept_op('='):
                default = self.parse_expr()
            params.append((name, default))
            ptypes.append(pt)
            if not self.accept_op(','):
                break
        self.expect_op(')')
        PTYPES[id(params)] = ptypes
        return params

    def parse_def(self):
        self.next()
        t = self.next()
        if t[0] not in ('id', 'op'):
            self.err('expected method name')
        name = t[1]
        if self.is_op('['):
            self.skip_brackets()
        lists = []
        while self.is_op('('):
            lists.append(self.parse_params())
        ret = None
        if self.accept_op(':'):
            ret = self.skip_type()
        if not self.accept_op('='):
            return ('nop',)  # abstract
        self.skip_nl()
        body = self.parse_expr()
        # curried defs become nested lambdas
        for params in reversed(lists[1:]):
            body = ('lambda', params, body)
        first = lists[0] if lists else None
        node = ('def', name, first, body)
        if ret:
            TYPES[id(node)] = ret
        return node

    def parse_class(self, is_case):
        kind = self.next()[1]
        name = self.expect_id()
        if self.is_op('['):
            self.skip_brackets()
        params = self.parse_params() if self.is_op('(') else []
        parent, pargs, traits = None, [], []
        if self.accept_kw('extends'):
            parent = self.expect_id()
            while self.accept_op('.'):
                parent = self.expect_id()
            if self.is_op('['):
                self.skip_brackets()
            if self.is_op('('):
                pargs = self.parse_args()
        while self.accept_kw('with'):
            traits.append(self.expect_id())
            if self.is_op('['):
                self.skip_brackets()
        body = []
        if self.is_op('{'):
            self.p += 1
            body = self.parse_stmts(lambda: self.is_op('}'))
            self.expect_op('}')
        if kind == 'object':
            return ('object', name, parent, pargs, traits, body, is_case)
        return ('class', name, params, parent, pargs, traits, body, is_case)

    # ---- expressions ----
    def parse_args(self):
        self.expect_op('(')
        args = []
        while not self.is_op(')'):
            if self.peek()[0] == 'id' and self.is_op('=', 1):
                name = self.next()[1]
                self.p += 1
                args.append(('named', name, self.parse_arg()))
            else:
                args.append(self.parse_arg())
            if not self.accept_op(','):
                break
        self.expect_op(')')
        return args

    def parse_arg(self):
        save = self.ph
        e = self.parse_expr()
        if self.ph != save:
            e, self.ph = self.wrap_placeholders(e), save
        return e

    def wrap_placeholders(self, e):
        names = []

        def walk(n):
            if isinstance(n, tuple):
                if n and n[0] == 'ph':
                    nm = f'$p{len(names)}'
                    names.append(nm)
                    return ('id', nm)
                if n and n[0] == 'lambda':
                    return n  # nested lambda owns its own placeholders
                return tuple(walk(x) for x in n)
            if isinstance(n, list):
                return [walk(x) for x in n]
            return n

        body = walk(e)
        return ('lambda', [(nm, None) for nm in names], body)

    def parse_expr(self):
        t = self.peek()
        # lambdas
        if t[0] == 'id' and self.is_op('=>', 1):
            self.p += 2
            self.skip_nl()
            return ('lambda', [(t[1], None)], self.parse_expr())
        if t[0] == 'op' and t[1] == '(' and self.lambda_ahead():
            params = self.parse_params()
            self.expect_op('=>')
            self.skip_nl()
            return ('lambda', params, self.parse_expr())
        if t[0] == 'kw':
            k = t[1]
            if k == 'if':
                return self.parse_if()
            if k == 'while':
                self.p += 1
                self.expect_op('(')
                c = self.parse_expr()
                self.expect_op(')')
                self.skip_nl()
                return ('while', c, self.parse_expr())
            if k == 'for':
                return self.parse_for()
            if k == 'try':
                return self.parse_try()
            if k == 'throw':
                self.p += 1
                return ('throw', self.parse_expr())
            if k == 'return':
                self.p += 1
                if self.peek()[0] in ('nl', 'eof') or self.is_op('}'):
                    return ('return', None)
                return ('return', self.parse_expr())
        e = self.parse_binary(0)
        if self.is_kw('match'):
            self.p += 1
            e = ('match', e, self.parse_cases())
        return e

    def lambda_ahead(self):
        depth, k = 0, 0
        while True:
            t = self.peek(k)
            if t[0] == 'eof':
                return False
            if t[0] == 'op':
                if t[1] == '(':
                    depth += 1
                elif t[1] == ')':
                    depth -= 1
                    if depth == 0:
                        return self.is_op('=>', k + 1)
            k += 1

    def parse_if(self):
        self.p += 1
        self.expect_op('(')
        c = self.parse_expr()
        self.expect_op(')')
        self.skip_nl()
        a = self.parse_expr()
        save = self.p
        self.skip_nl()
        if self.accept_kw('else'):
            self.skip_nl()
            return ('if', c, a, self.parse_expr())
        self.p = save
        return ('if', c, a, None)

    def parse_for(self):
        self.p += 1
        close = ')' if self.is_op('(') else '}'
        if close == '}' and not self.is_op('{'):
            self.err('expected ( or { after for')
        self.p += 1
        items = []
        self.skip_nl()
        while not self.is_op(close):
            if self.accept_kw('if'):
                items.append(('guard', self.parse_expr()))
            elif self.is_kw('val'):
                self.p += 1
                pat = self.parse_pattern()
                self.expect_op('=')
                items.append(('let', pat, self.parse_expr()))
            else:
                pat = self.parse_pattern()
                self.expect_op('<-')
                items.append(('gen', pat, self.parse_expr()))
            while self.peek()[0] == 'nl':
                self.p += 1
        self.expect_op(close)
        self.skip_nl()
        is_yield = self.accept_kw('yield')
        self.skip_nl()
        return ('for', items, self.parse_expr(), is_yield)

    def parse_try(self):
        self.p += 1
        body = self.parse_expr()
        cases, fin = None, None
        save = self.p
        self.skip_nl()
        if self.accept_kw('catch'):
            cases = self.parse_cases()
            save = self.p
            self.skip_nl()
        if self.accept_kw('finally'):
            fin = self.parse_expr()
        else:
            self.p = save
        return ('try', body, cases, fin)

    def parse_cases(self):
        self.skip_nl()
        self.expect_op('{')
        cases = []
        self.skip_nl()
        while self.is_kw('case'):
            self.p += 1
            pat = self.parse_pattern()
            guard = None
            if self.accept_kw('if'):
                guard = self.parse_expr()
            self.expect_op('=>')
            body = self.parse_stmts(lambda: self.is_kw('case') or self.is_op('}'))
            cases.append((pat, guard, ('block', body, True)))
        self.expect_op('}')
        return cases

    def parse_binary(self, minp):
        left = self.parse_unary()
        while True:
            t = self.peek()
            if t[0] == 'op' and t[1] in BINPREC:
                op, prec = t[1], BINPREC[t[1]]
                if prec < minp:
                    break
                self.p += 1
                self.skip_nl()
                right = self.parse_binary(prec if op == '::' else prec + 1)
                left = ('bin', op, left, right)
            elif (t[0] == 'id' and minp <= 1 and self.infix_operand_ahead()):
                self.p += 1
                right = self.parse_binary(2)
                left = ('call', ('member', left, t[1]), [right])
            else:
                break
        return left

    def infix_operand_ahead(self):
        n = self.peek(1)
        if n[0] in ('num', 'str', 'istr', 'id'):
            return True
        if n[0] == 'kw' and n[1] in ('true', 'false', 'null', 'this', 'new', 'if'):
            return True
        return n[0] == 'op' and n[1] in EXPR_START_OPS

    def parse_unary(self):
        t = self.peek()
        if t[0] == 'op' and t[1] in ('-', '!', '+'):
            self.p += 1
            operand = self.parse_unary()
            if t[1] == '-' and operand[0] == 'num':
                return ('num', -operand[1])
            return ('un', t[1], operand)
        return self.parse_postfix()

    def parse_postfix(self):
        e = self.parse_primary()
        while True:
            t = self.peek()
            if t[0] != 'op':
                break
            v = t[1]
            if v == '.':
                self.p += 1
                nt = self.next()
                if nt[0] not in ('id', 'kw'):
                    self.err('expected member name')
                e = ('member', e, nt[1])
            elif v == '(':
                e = ('call', e, self.parse_args())
            elif v == '[':
                self.skip_brackets()
            elif v == '{' and e[0] in ('call', 'member', 'id') and self.block_lambda_ahead():
                e = ('call', e, [self.parse_block_lambda()])
            else:
                break
        return e

    def block_lambda_ahead(self):
        # only treat `{` as a trailing lambda block when it starts a lambda or cases
        t1, t2 = self.peek(1), self.peek(2)
        k = 1
        while self.peek(k)[0] == 'nl':
            k += 1
        t1, t2 = self.peek(k), self.peek(k + 1)
        if t1[0] == 'kw' and t1[1] == 'case':
            return True
        if t1[0] == 'id' and t2[0] == 'op' and t2[1] == '=>':
            return True
        if t1[0] == 'op' and t1[1] == '(':
            save = self.p
            self.p += k
            ok = self.lambda_ahead()
            self.p = save
            return ok
        return False

    def parse_block_lambda(self):
        start = self.p
        self.expect_op('{')
        self.skip_nl()
        if self.is_kw('case'):
            self.p = start
            cases = self.parse_cases()
            return ('lambda', [('$c', None)], ('match', ('id', '$c'), cases))
        if self.peek()[0] == 'id' and self.is_op('=>', 1):
            params = [(self.next()[1], None)]
            self.p += 1
        else:
            params = self.parse_params()
            self.expect_op('=>')
        body = self.parse_stmts(lambda: self.is_op('}'))
        self.expect_op('}')
        return ('lambda', params, ('block', body, True))

    def parse_primary(self):
        t = self.next()
        k, v = t[0], t[1]
        if k == 'num':
            return ('num', v)
        if k == 'str':
            return ('str', v)
        if k == 'istr':
            parts = []
            for kind, text in v:
                if kind == 'lit':
                    parts.append(text)
                else:
                    sub = Parser(text)
                    sub.skip_nl()
                    parts.append(sub.parse_expr())
            return ('istr', parts)
        if k == 'id':
            return ('id', v)
        if k == 'kw':
            if v == 'true': return ('bool', True)
            if v == 'false': return ('bool', False)
            if v == 'null': return ('null',)
            if v == 'this': return ('id', 'this')
            if v == 'new':
                name = self.expect_id()
                while self.accept_op('.'):
                    name = self.expect_id()
                if self.is_op('['):
                    self.skip_brackets()
                args = self.parse_args() if self.is_op('(') else []
                return ('call', ('id', name), args)
            if v in ('if', 'while', 'for', 'try', 'throw', 'return'):
                self.p -= 1
                return self.parse_expr()
        if k == 'op':
            if v == '_':
                self.ph += 1
                return ('ph',)
            if v == '(':
                if self.accept_op(')'):
                    return ('unit',)
                first = self.parse_arg()
                if self.is_op(','):
                    items = [first]
                    while self.accept_op(','):
                        items.append(self.parse_arg())
                    self.expect_op(')')
                    return ('tuple', items)
                self.expect_op(')')
                return first
            if v == '{':
                if self.block_lambda_ahead_at_open():
                    self.p -= 1
                    return self.parse_block_lambda()
                stmts = self.parse_stmts(lambda: self.is_op('}'))
                self.expect_op('}')
                return ('block', stmts, True)
        self.p -= 1
        self.err('unexpected token')

    def block_lambda_ahead_at_open(self):
        # we've consumed `{`; check for `x =>` / `(a, b) =>` / `case`
        k = 0
        while self.peek(k)[0] == 'nl':
            k += 1
        t1, t2 = self.peek(k), self.peek(k + 1)
        if t1[0] == 'kw' and t1[1] == 'case':
            return True
        if t1[0] == 'id' and t2[0] == 'op' and t2[1] == '=>':
            return True
        if t1[0] == 'op' and t1[1] == '(':
            save = self.p
            self.p += k
            ok = self.lambda_ahead()
            self.p = save
            return ok
        return False

    # ---- patterns ----
    def parse_pattern(self):
        p = self.parse_pat_cons()
        if self.is_op('|'):
            alts = [p]
            while self.accept_op('|'):
                alts.append(self.parse_pat_cons())
            return ('palt', alts)
        return p

    def parse_pat_cons(self):
        p = self.parse_pat_simple()
        if self.accept_op('::'):
            return ('pcons', p, self.parse_pat_cons())
        return p

    def parse_pat_simple(self):
        t = self.next()
        k, v = t[0], t[1]
        if k == 'num':
            return ('plit', v)
        if k == 'str':
            return ('plit', v)
        if k == 'kw' and v in ('true', 'false'):
            return ('plit', v == 'true')
        if k == 'kw' and v == 'null':
            return ('plit', None)
        if k == 'op' and v == '-' and self.peek()[0] == 'num':
            return ('plit', -self.next()[1])
        if k == 'op' and v == '_':
            if self.accept_op(':'):
                self.p += 1
                if self.is_op('['):
                    self.skip_brackets()
            return ('pwild',)
        if k == 'op' and v == '(':
            items = [self.parse_pattern()]
            while self.accept_op(','):
                items.append(self.parse_pattern())
            self.expect_op(')')
            return items[0] if len(items) == 1 else ('ptuple', items)
        if k == 'id':
            name = v
            if self.is_op('('):
                self.p += 1
                subs = []
                while not self.is_op(')'):
                    subs.append(self.parse_pattern())
                    if not self.accept_op(','):
                        break
                self.expect_op(')')
                return ('pctor', name, subs)
            if self.is_op(':') and not self.is_op('::'):
                self.p += 1
                tname = self.peek()[1]
                self.p += 1
                while self.is_op('.') and self.peek(1)[0] == 'id':
                    self.p += 1
                    tname = self.next()[1]
                if self.is_op('['):
                    self.skip_brackets()
                return ('ptype', name, tname)
            if self.is_op('@'):
                self.p += 1
                return ('pbind', name, self.parse_pat_simple())
            if name[0].isupper():
                return ('pconst', name)
            return ('pvar', name)
        self.p -= 1
        self.err('bad pattern')


def parse(src):
    return Parser(src).parse_program()
