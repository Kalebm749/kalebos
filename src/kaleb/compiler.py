"""Closure compiler: turns AST nodes into Python closures `fn(env)`.

The tree-walker in interp.py defines the semantics; this module only removes its per-node dispatch.
Hot node kinds get specialised closures; everything else falls back to the matching `e_*` method,
whose children are evaluated through `ev`, which is itself compiled and cached.
Compiled closures are cached per node identity, so every function body is compiled once."""
from . import values as V
from .lexer import KalebError
from .parser import LINES
from .values import Env, KFunc, KObj, KalebThrow, ReturnEx, show


class CompMixin:
    def ev(self, n, env):
        c = self._cc.get(id(n))
        if c is None:
            c = self.comp(n)
        return c(env)

    def comp(self, n):
        ent = self._cc.get(id(n))
        if ent is not None:
            return ent
        m = getattr(self, 'c_' + n[0], None)
        fn = m(n) if m is not None else self.c_fallback(n)
        self._cc[id(n)] = fn
        self._keep.append(n)           # keep the node alive so its id is never reused
        return fn

    def c_fallback(self, n):
        h = getattr(self, 'e_' + n[0])
        return lambda env: h(n, env)

    # ---------- tail position: a trailing `return e` needs no exception ----------
    def comp_tail(self, n):
        key = ('t', id(n))
        ent = self._cc.get(key)
        if ent is not None:
            return ent
        k = n[0]
        if k == 'return':
            fn = self.comp(n[1]) if n[1] is not None else (lambda env: None)
        elif k == 'block' and n[1]:
            fn = self.c_block(n, tail=True)
        elif k == 'if' and n[3] is not None:
            fn = self.c_if(n, tail=True)
        else:
            fn = self.comp(n)
        self._cc[key] = fn
        self._keep.append(n)
        return fn

    # ---------- leaves ----------
    def c_num(self, n):
        v = n[1]
        return lambda env: v
    c_str = c_bool = c_num

    def c_null(self, n):
        return lambda env: None
    c_unit = c_null

    def c_id(self, n):
        name = n[1]

        def f(env):
            e = env
            while e is not None:
                vs = e.vars
                if name in vs:
                    v = vs[name]
                    if type(v) is KFunc and v.nullary:
                        return self.call_func(v, [], {})
                    return v
                e = e.parent
            raise KalebError(f'not found: {name}')
        return f

    def c_istr(self, n):
        parts = [p if isinstance(p, str) else self.comp(p) for p in n[1]]

        def f(env):
            return ''.join(p if p.__class__ is str else show(p(env)) for p in parts)
        return f

    def c_tuple(self, n):
        fs = [self.comp(x) for x in n[1]]
        return lambda env: tuple([f(env) for f in fs])

    # ---------- statements ----------
    def c_block(self, n, tail=False):
        stmts, scoped = n[1], n[2]
        last = len(stmts) - 1
        items = []
        for i, s in enumerate(stmts):
            fn = self.comp_tail(s) if (tail and i == last) else self.comp(s)
            items.append((fn, s))
        if not items:
            return lambda env: None
        if len(items) == 1 and not scoped:
            fn0, s0 = items[0]

            def one(env):
                try:
                    return fn0(env)
                except KalebError as e:
                    self._line_err(e, s0)
            return one

        def f(env):
            scope = Env(env) if scoped else env
            r = None
            for fn, s in items:
                try:
                    r = fn(scope)
                except KalebError as e:
                    self._line_err(e, s)
            return r
        return f

    @staticmethod
    def _line_err(e, s):
        ln = LINES.get(id(s))
        if ln is not None and not getattr(e, 'lined', False) and not str(e).startswith('line '):
            ne = KalebError(f"line {ln}: {e}")
            ne.lined = True
            raise ne from None
        raise e

    def c_val(self, n):
        pat = n[1]
        if pat[0] != 'pvar':
            return self.c_fallback(n)
        name, vf, mutable = pat[1], self.comp(n[2]), n[3]
        plain = (int, float, str, bool, list, dict, tuple)

        def f(env):
            v = vf(env)
            if v.__class__ not in plain and hasattr(v, 'kb_set_label'):
                v.kb_set_label(name)
            env.vars[name] = v
            if mutable:
                env.mut.add(name)
            else:
                env.mut.discard(name)
        return f

    def c_assign(self, n):
        tgt = n[1]
        if tgt[0] != 'id':
            return self.c_fallback(n)
        name, vf = tgt[1], self.comp(n[2])

        def f(env):
            val = vf(env)
            e = env
            while e is not None:
                vs = e.vars
                if name in vs:
                    if name not in e.mut:
                        raise KalebError(f"reassignment to val '{name}'")
                    vs[name] = val
                    return None
                e = e.parent
            raise KalebError(f'not found: {name}')
        return f

    def c_if(self, n, tail=False):
        cf = self.comp(n[1])
        if tail:
            tf = self.comp_tail(n[2])
            ef = self.comp_tail(n[3]) if n[3] is not None else None
        else:
            tf = self.comp(n[2])
            ef = self.comp(n[3]) if n[3] is not None else None

        def f(env):
            c = cf(env)
            if c is True:
                return tf(env)
            if c is False:
                return ef(env) if ef is not None else None
            raise KalebError(f'expected Boolean, got {show(c)}')
        return f

    def c_while(self, n):
        cf, bf = self.comp(n[1]), self.comp(n[2])

        def f(env):
            while True:
                c = cf(env)
                if c is True:
                    bf(env)
                elif c is False:
                    return None
                else:
                    raise KalebError(f'expected Boolean, got {show(c)}')
        return f

    def c_return(self, n):
        vf = self.comp(n[1]) if n[1] is not None else (lambda env: None)

        def f(env):
            raise ReturnEx(vf(env))
        return f

    def c_lambda(self, n):
        params, body = n[1], n[2]
        return lambda env: KFunc(None, params, body, env)

    def c_def(self, n):
        name, params, body = n[1], n[2], n[3]

        def f(env):
            env.define(name, KFunc(name, params, body, env))
        return f

    # ---------- operators ----------
    def c_un(self, n):
        op, vf = n[1], self.comp(n[2])
        if op == '-':
            def neg(env):
                v = vf(env)
                if v.__class__ is int or v.__class__ is float:
                    return -v
                if isinstance(v, KObj):
                    return self.call_method(v, 'unary_-', [], {})
                return -v
            return neg
        return self.c_fallback(n)

    def c_bin(self, n):
        op = n[1]
        af, bf = self.comp(n[2]), self.comp(n[3])
        binop = self.binop
        cond = self.cond
        if op == '&&':
            def f(env):
                a = af(env)
                if a is True:
                    b = bf(env)
                    if b is True or b is False:
                        return b
                    return cond(b)
                if a is False:
                    return False
                return cond(a)
            return f
        if op == '||':
            def f(env):
                a = af(env)
                if a is False:
                    b = bf(env)
                    if b is True or b is False:
                        return b
                    return cond(b)
                if a is True:
                    return True
                return cond(a)
            return f
        # numeric fast paths; anything unusual (KObj overloads, strings, mixed, bools) goes to binop
        if op == '+':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a + b
                return binop(op, a, b)
        elif op == '-':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a - b
                return binop(op, a, b)
        elif op == '*':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a * b
                return binop(op, a, b)
        elif op == '<':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a < b
                return binop(op, a, b)
        elif op == '>':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a > b
                return binop(op, a, b)
        elif op == '<=':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a <= b
                return binop(op, a, b)
        elif op == '>=':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is float) and b.__class__ is ta:
                    return a >= b
                return binop(op, a, b)
        elif op == '==':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is str) and b.__class__ is ta:
                    return a == b
                return binop(op, a, b)
        elif op == '!=':
            def f(env):
                a, b = af(env), bf(env)
                ta = a.__class__
                if (ta is int or ta is str) and b.__class__ is ta:
                    return a != b
                return binop(op, a, b)
        elif op == '%':
            def f(env):
                a, b = af(env), bf(env)
                if a.__class__ is int and b.__class__ is int and b > 0 and a >= 0:
                    return a % b
                return binop(op, a, b)
        else:
            def f(env):
                return binop(op, af(env), bf(env))
        return f

    # ---------- members & calls ----------
    def c_member(self, n):
        of, name = self.comp(n[1]), n[2]
        get = self.get_member
        return lambda env: get(of(env), name)

    def c_call(self, n):
        callee, argn = n[1], n[2]
        if any(a[0] == 'named' for a in argn):
            return self.c_fallback(n)
        afs = [self.comp(a) for a in argn]
        nargs = len(afs)
        call_value, call_method = self.call_value, self.call_method
        if callee[0] == 'member':
            of, name = self.comp(callee[1]), callee[2]

            def mcall(env):
                obj = of(env)
                return call_method(obj, name, [a(env) for a in afs], {})
            return mcall
        if callee[0] == 'id':
            name = callee[1]

            def icall(env):
                args = [a(env) for a in afs]
                e = env
                while e is not None:
                    vs = e.vars
                    if name in vs:
                        f = vs[name]
                        break
                    e = e.parent
                else:
                    raise KalebError(f'not found: {name}')
                if f.__class__ is KFunc and not f.nullary:
                    ps = f.params
                    if ps is not None and len(ps) == nargs and f.simple:
                        ne = Env(f.env)
                        vs = ne.vars
                        for i in range(nargs):
                            vs[ps[i][0]] = args[i]
                        cb = f.cb
                        if cb is None:
                            cb = f.cb = self.comp_tail(f.body)
                        try:
                            return cb(ne)
                        except ReturnEx as r:
                            return r.value
                return call_value(f, args, {})
            return icall
        cf = self.comp(callee)
        return lambda env: call_value(cf(env), [a(env) for a in afs], {})

    def call_func(self, f, args, kwargs):
        params = f.params
        if f.simple and not kwargs and len(params) == len(args):
            env = Env(f.env)
            vs = env.vars
            for i in range(len(args)):
                vs[params[i][0]] = args[i]
            cb = f.cb
            if cb is None:
                cb = f.cb = self.comp_tail(f.body)
            try:
                return cb(env)
            except ReturnEx as r:
                return r.value
        params = params or []
        if len(params) > 1 and len(args) == 1 and isinstance(args[0], tuple) \
                and len(args[0]) == len(params):
            args = list(args[0])
        env = Env(f.env)
        for i, (name, default) in enumerate(params):
            if i < len(args):
                env.define(name, args[i])
            elif name in kwargs:
                env.define(name, kwargs[name])
            elif default is not None:
                env.define(name, self.ev(default, env))
            else:
                raise KalebError(f'missing argument {name} in call to {f.name or "<lambda>"}')
        if len(args) > len(params):
            raise KalebError(f'too many arguments for {f.name or "<lambda>"}')
        cb = f.cb
        if cb is None:
            cb = f.cb = self.comp_tail(f.body)
        try:
            return cb(env)
        except ReturnEx as r:
            return r.value
