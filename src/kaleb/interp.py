"""Kaleb tree-walking interpreter."""
import sys
import threading

from . import values as V
from .lexer import KalebError
from .parser import parse, LINES
from .values import (Env, KFunc, Builtin, Prop, HostModule, BoundMethod, KClass, KObj,
                     KSome, NONE, KExc, KalebThrow, ReturnEx, show)
from .stdlib import StdMixin
from . import circuit as C


class Interpreter(StdMixin):
    def __init__(self, out=None):
        V.INTERP = self
        self.out = out or sys.stdout.write
        self.globals = Env()
        self._disp = {}
        self.install_builtins()
        C.install(self)
        from . import meta
        meta.install(self)

    # ---------- public API ----------
    def register(self, name, value):
        self.globals.define(name, value)

    def register_module(self, name, members):
        self.globals.define(name, HostModule(name, members))

    def run(self, src, env=None):
        """Parse and run `src` (in a big-stack thread). Returns last value."""
        env = env or self.globals
        res = {}

        def target():
            try:
                res['v'] = self.ev(parse(src), env)
            except KalebThrow as t:
                res['e'] = KalebError('Uncaught exception: ' + show(t.value))
            except ReturnEx as r:
                res['v'] = r.value
            except RecursionError:
                res['e'] = KalebError('stack overflow')
            except KalebError as e:
                res['e'] = e
            except ZeroDivisionError:
                res['e'] = KalebError('Uncaught exception: ArithmeticException: / by zero')
            except BaseException as e:  # noqa
                res['e'] = KalebError(f'internal error: {type(e).__name__}: {e}')

        sys.setrecursionlimit(400000)
        old = threading.stack_size()
        threading.stack_size(1024 * 1024 * 1024)
        th = threading.Thread(target=target)
        th.start()
        threading.stack_size(old)
        th.join()
        if 'e' in res:
            raise res['e']
        return res.get('v')

    def call(self, f, *args):
        return self.call_value(f, list(args), {})

    # ---------- evaluation ----------
    def ev(self, n, env):
        h = self._disp.get(n[0])
        if h is None:
            h = self._disp[n[0]] = getattr(self, 'e_' + n[0])
        return h(n, env)

    def e_nop(self, n, env): return None
    def e_hostcall(self, n, env): return self.call_value(n[1], [], {})
    def e_num(self, n, env): return n[1]
    def e_str(self, n, env): return n[1]
    def e_bool(self, n, env): return n[1]
    def e_null(self, n, env): return None
    def e_unit(self, n, env): return None

    def e_istr(self, n, env):
        return ''.join(p if isinstance(p, str) else show(self.ev(p, env)) for p in n[1])

    def e_tuple(self, n, env):
        return tuple(self.ev(x, env) for x in n[1])

    def e_ph(self, n, env):
        raise KalebError('misplaced _')

    def e_block(self, n, env):
        scope = Env(env) if n[2] else env
        r = None
        for s in n[1]:
            try:
                r = self.ev(s, scope)
            except KalebError as e:
                ln = LINES.get(id(s))
                if ln is not None and not getattr(e, 'lined', False) and not str(e).startswith('line '):
                    ne = KalebError(f"line {ln}: {e}")
                    ne.lined = True
                    raise ne from None
                raise
        return r

    def e_import(self, n, env):
        hook = getattr(self, 'import_hook', None)
        if hook is not None and n[1]:
            hook(n[1])
        return None

    def e_id(self, n, env):
        v = env.lookup(n[1])
        if isinstance(v, KFunc) and v.nullary:
            return self.call_func(v, [], {})
        return v

    def e_val(self, n, env):
        pat, val = n[1], self.ev(n[2], env)
        if pat[0] == 'pvar':
            if hasattr(val, 'kb_set_label'):
                val.kb_set_label(pat[1])
            env.define(pat[1], val, n[3])
        else:
            tmp = Env()
            if not self.match_pat(pat, val, tmp):
                raise KalebThrow(KExc('MatchError', show(val)))
            for k, x in tmp.vars.items():
                env.define(k, x, n[3])
        return None

    def e_def(self, n, env):
        env.define(n[1], KFunc(n[1], n[2], n[3], env))
        return None

    def e_lambda(self, n, env):
        return KFunc(None, n[1], n[2], env)

    def e_class(self, n, env):
        _, name, params, parent, pargs, traits, body, is_case = n
        env.define(name, KClass(name, params, parent, pargs, traits, body, env, is_case))
        return None

    def e_circuit(self, n, env):
        _, name, params, body = n
        d = C.CircuitDef(self, name, params, body, env)
        v = d if params else d.build([])
        env.define(name, v)
        if env is self.globals and isinstance(v, C.Circuit):
            self.circuits = [c for c in self.circuits if c.cname != name] + [v]
        return v if isinstance(v, C.Circuit) else None

    def e_object(self, n, env):
        _, name, parent, pargs, traits, body, is_case = n
        cls = KClass(name, [], parent, pargs, traits, body, env, is_case, True)
        env.define(name, self.instantiate(cls, [], {}))
        return None

    def e_assign(self, n, env):
        tgt, val = n[1], self.ev(n[2], env)
        if tgt[0] == 'id':
            env.assign(tgt[1], val)
        else:
            obj = self.ev(tgt[1], env)
            if not isinstance(obj, KObj):
                raise KalebError('cannot assign to member of ' + show(obj))
            obj.env.assign(tgt[2], val)
        return None

    def cond(self, v):
        if v is True:
            return True
        if v is False:
            return False
        raise KalebError(f'expected Boolean, got {show(v)}')

    def e_if(self, n, env):
        if self.cond(self.ev(n[1], env)):
            return self.ev(n[2], env)
        return self.ev(n[3], env) if n[3] is not None else None

    def e_while(self, n, env):
        while self.cond(self.ev(n[1], env)):
            self.ev(n[2], env)
        return None

    def e_for(self, n, env):
        _, items, body, is_yield = n
        out = []
        for e2 in self.for_envs(items, env):
            r = self.ev(body, Env(e2))
            if is_yield:
                out.append(r)
        return out if is_yield else None

    def for_envs(self, items, env):
        if not items:
            yield env
            return
        it, rest = items[0], items[1:]
        if it[0] == 'gen':
            for v in self.iterate(self.ev(it[2], env)):
                e2 = Env(env)
                if self.match_pat(it[1], v, e2):
                    yield from self.for_envs(rest, e2)
        elif it[0] == 'guard':
            if self.cond(self.ev(it[1], env)):
                yield from self.for_envs(rest, env)
        else:
            e2 = Env(env)
            self.match_pat(it[1], self.ev(it[2], env), e2)
            yield from self.for_envs(rest, e2)

    def e_match(self, n, env):
        v = self.ev(n[1], env)
        for pat, guard, body in n[2]:
            e2 = Env(env)
            if self.match_pat(pat, v, e2) and (guard is None or self.cond(self.ev(guard, e2))):
                return self.ev(body, e2)
        raise KalebThrow(KExc('MatchError', show(v)))

    def e_throw(self, n, env):
        v = self.ev(n[1], env)
        raise KalebThrow(v)

    def e_return(self, n, env):
        raise ReturnEx(self.ev(n[1], env) if n[1] is not None else None)

    def e_try(self, n, env):
        _, body, cases, fin = n
        try:
            try:
                return self.ev(body, env)
            except (ReturnEx, RecursionError):
                raise
            except KalebThrow as t:
                exc = t.value
            except ZeroDivisionError:
                exc = KExc('ArithmeticException', '/ by zero')
            except KalebError as e:
                exc = KExc('RuntimeException', str(e))
                exc.final = getattr(e, 'final', False)
                exc.lvl = 0
            if cases:
                for pat, guard, b in cases:
                    e2 = Env(env)
                    if self.match_pat(pat, exc, e2) and (guard is None or self.cond(self.ev(guard, e2))):
                        return self.ev(b, e2)
            raise KalebThrow(exc)
        finally:
            if fin is not None:
                self.ev(fin, env)

    # ---------- operators ----------
    def e_un(self, n, env):
        v = self.ev(n[2], env)
        op = n[1]
        if op == '!':
            return not self.cond(v)
        if isinstance(v, KObj):
            return self.call_method(v, 'unary_' + op, [], {})
        return -v if op == '-' else v

    def e_bin(self, n, env):
        op = n[1]
        if op == '&&':
            return self.cond(self.ev(n[2], env)) and self.cond(self.ev(n[3], env))
        if op == '||':
            return self.cond(self.ev(n[2], env)) or self.cond(self.ev(n[3], env))
        a, b = self.ev(n[2], env), self.ev(n[3], env)
        return self.binop(op, a, b)

    def binop(self, op, a, b):
        if op == '==':
            return a == b and isinstance(a, bool) == isinstance(b, bool)
        if op == '!=':
            return not (a == b and isinstance(a, bool) == isinstance(b, bool))
        if op == '->':
            return (a, b)
        if op == '-->':
            return C.wire(a, b)
        if op == '::':
            return [a] + list(b)
        if op == ':+':
            return list(a) + [b]
        if isinstance(a, KObj):
            return self.call_method(a, op, [b], {})
        try:
            if op == '+':
                if isinstance(a, str) or isinstance(b, str):
                    return show(a) + show(b)
                if isinstance(a, dict) and isinstance(b, tuple) and len(b) == 2:
                    return {**a, b[0]: b[1]}
                return a + b
            if op == '-':
                if isinstance(a, dict):
                    return {k: v for k, v in a.items() if k != b}
                return a - b
            if op == '*':
                if isinstance(a, str):
                    return a * b
                return a * b
            if op == '/':
                if isinstance(a, int) and isinstance(b, int):
                    if b == 0:
                        raise ZeroDivisionError
                    q = abs(a) // abs(b)
                    return q if (a < 0) == (b < 0) else -q
                return a / b if b != 0 else (float('inf') if a > 0 else float('-inf') if a < 0 else float('nan'))
            if op == '%':
                if isinstance(a, int) and isinstance(b, int):
                    if b == 0:
                        raise ZeroDivisionError
                    return a - b * (abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1))
                import math
                return math.fmod(a, b)
            if op == '<': return a < b
            if op == '>': return a > b
            if op == '<=': return a <= b
            if op == '>=': return a >= b
            if op == '++':
                if isinstance(a, str):
                    return a + show(b)
                return list(a) + list(b)
        except TypeError:
            raise KalebError(f'type error: {show(a)} {op} {show(b)}')
        raise KalebError(f'unknown operator {op}')

    # ---------- members & calls ----------
    def e_member(self, n, env):
        obj = self.ev(n[1], env)
        return self.get_member(obj, n[2])

    def get_member(self, obj, name):
        if hasattr(obj, 'kb_member'):
            return obj.kb_member(name)
        if isinstance(obj, Builtin) and obj.name in ('List', 'Seq', 'Vector', 'Array'):      # companion helpers: List.fill(n)(x), List.range(a, b)
            if name == 'fill':
                return Builtin('fill', lambda n: Builtin('fill', lambda x: [x for _ in range(int(n))]))
            if name == 'range':
                return Builtin('range', lambda a, b, st=1: list(range(a, b, st)))
            if name == 'empty':
                return []
            if name == 'tabulate':
                return Builtin('tabulate', lambda n: Builtin('tabulate', lambda f: [self.call(f, i) for i in range(int(n))]))
        if isinstance(obj, KObj):
            if name in obj.env.vars:
                v = obj.env.vars[name]
                if isinstance(v, KFunc) and v.nullary:
                    return self.call_func(v, [], {})
                return v
            if name in ('copy', 'toString', 'equals', 'hashCode'):
                return self.call_method(obj, name, [], {}) if name != 'copy' else BoundMethod(obj, name)
            raise KalebError(f'{obj.cls.name} has no member {name}')
        if isinstance(obj, HostModule):
            if name not in obj.members:
                raise KalebError(f'{obj.name} has no member {name}')
            v = obj.members[name]
            return v.fn() if isinstance(v, Prop) else v
        if isinstance(obj, KClass):
            if name == 'apply':
                return BoundMethod(obj, name)
            raise KalebError(f'class {obj.name} has no member {name}')
        if isinstance(obj, tuple) and name[:1] == '_' and name[1:].isdigit():
            return obj[int(name[1:]) - 1]
        if name in self.NULLARY:
            return self.call_method(obj, name, [], {})
        return BoundMethod(obj, name)

    def e_call(self, n, env):
        callee, argn = n[1], n[2]
        args, kwargs = [], {}
        for a in argn:
            if a[0] == 'named':
                kwargs[a[1]] = self.ev(a[2], env)
            else:
                args.append(self.ev(a, env))
        if callee[0] == 'member':
            return self.call_method(self.ev(callee[1], env), callee[2], args, kwargs)
        if callee[0] == 'id':
            f = env.lookup(callee[1])
        else:
            f = self.ev(callee, env)
        return self.call_value(f, args, kwargs)

    def call_method(self, obj, name, args, kwargs):
        if isinstance(obj, Builtin) and obj.name in ('List', 'Seq', 'Vector', 'Array') and name in ('fill', 'range', 'empty', 'tabulate'):
            return self.call_value(self.get_member(obj, name), args, kwargs)
        if hasattr(obj, 'kb_member'):
            return self.call_value(obj.kb_member(name), args, kwargs)
        if isinstance(obj, KObj):
            if name in obj.env.vars:
                return self.call_value(obj.env.vars[name], args, kwargs)
            return self.obj_builtin(obj, name, args, kwargs)
        if isinstance(obj, HostModule):
            if name not in obj.members:
                raise KalebError(f'{obj.name} has no member {name}')
            v = obj.members[name]
            if isinstance(v, Prop):
                v = v.fn()
                return self.call_value(v, args, kwargs) if args else v
            return self.call_value(v, args, kwargs)
        if isinstance(obj, KClass):
            if name == 'apply':
                return self.instantiate(obj, args, kwargs)
            raise KalebError(f'class {obj.name} has no member {name}')
        return self.std_method(obj, name, args, kwargs)

    def call_value(self, f, args, kwargs):
        if isinstance(f, KFunc):
            if f.nullary and (args or kwargs):
                return self.call_value(self.call_func(f, [], {}), args, kwargs)
            return self.call_func(f, args, kwargs)
        if isinstance(f, Builtin):
            return f.fn(*args, **kwargs) if f.kw else f.fn(*args)
        if isinstance(f, KClass):
            return self.instantiate(f, args, kwargs)
        if isinstance(f, BoundMethod):
            return self.call_method(f.obj, f.name, args, kwargs)
        if isinstance(f, (list, str)):
            if len(args) == 1 and isinstance(args[0], int):
                try:
                    return f[args[0]] if isinstance(f, list) else f[args[0]]
                except IndexError:
                    raise KalebThrow(KExc('IndexOutOfBoundsException', str(args[0])))
        if isinstance(f, dict) and len(args) == 1:
            if args[0] in f:
                return f[args[0]]
            raise KalebThrow(KExc('NoSuchElementException', f'key not found: {show(args[0])}'))
        if isinstance(f, KObj):
            return self.call_method(f, 'apply', args, kwargs)
        if callable(f):
            return f(*args)
        raise KalebError(f'not callable: {show(f)}')

    def call_func(self, f, args, kwargs):
        params = f.params or []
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
        try:
            return self.ev(f.body, env)
        except ReturnEx as r:
            return r.value

    # ---------- classes ----------
    def instantiate(self, cls, args, kwargs):
        ctor = getattr(cls, 'ctor', None)
        if ctor is not None:
            return self.call_value(ctor, [list(args), dict(kwargs)], {})
        obj = KObj(cls, Env(cls.env))
        obj.env.vars['this'] = obj
        self.init_class(cls, obj, args, kwargs)
        return obj

    def init_class(self, cls, obj, args, kwargs):
        env = obj.env
        for i, (name, default) in enumerate(cls.params):
            if i < len(args):
                env.define(name, args[i], True)
            elif name in kwargs:
                env.define(name, kwargs[name], True)
            elif default is not None:
                env.define(name, self.ev(default, env), True)
            else:
                raise KalebError(f'missing argument {name} for {cls.name}')
        if len(args) > len(cls.params):
            raise KalebError(f'too many arguments for {cls.name}')
        if cls.parent:
            pc = cls.env.lookup(cls.parent)
            if isinstance(pc, KClass):
                self.init_class(pc, obj, [self.ev(a, env) for a in cls.pargs], {})
        for t in cls.traits:
            tc = cls.env.lookup(t)
            if isinstance(tc, KClass):
                self.init_class(tc, obj, [], {})
        for s in cls.body:
            self.ev(s, env)

    def obj_builtin(self, obj, name, args, kwargs):
        if name == 'copy':
            vals = dict(zip([p[0] for p in obj.cls.params], obj.fields()))
            for i, a in enumerate(args):
                vals[obj.cls.params[i][0]] = a
            vals.update(kwargs)
            return self.instantiate(obj.cls, [vals[p[0]] for p in obj.cls.params], {})
        if name == 'toString':
            return show(obj)
        if name == 'equals':
            return obj == args[0]
        if name == 'hashCode':
            return hash(obj) & 0x7fffffff
        raise KalebError(f'{obj.cls.name} has no member {name}')

    # ---------- patterns ----------
    TYPES = {
        'Int': lambda v: isinstance(v, int) and not isinstance(v, bool),
        'Long': lambda v: isinstance(v, int) and not isinstance(v, bool),
        'Double': lambda v: isinstance(v, float),
        'Float': lambda v: isinstance(v, float),
        'String': lambda v: isinstance(v, str),
        'Char': lambda v: isinstance(v, str) and len(v) == 1,
        'Boolean': lambda v: isinstance(v, bool),
        'List': lambda v: isinstance(v, list), 'Seq': lambda v: isinstance(v, list),
        'Vector': lambda v: isinstance(v, list), 'Array': lambda v: isinstance(v, list),
        'Map': lambda v: isinstance(v, dict),
        'Option': lambda v: isinstance(v, KSome) or v is NONE,
        'Some': lambda v: isinstance(v, KSome),
        'Unit': lambda v: v is None,
        'Any': lambda v: True, 'AnyRef': lambda v: True, 'Object': lambda v: True,
        'AnyVal': lambda v: True, 'Nothing': lambda v: False,
        'Function': lambda v: isinstance(v, (KFunc, Builtin)),
        'Tuple': lambda v: isinstance(v, tuple),
    }

    def type_ok(self, v, tname, env):
        t = self.TYPES.get(tname)
        if t:
            return t(v)
        if isinstance(v, KExc):
            return tname in ('Exception', 'Throwable') or v.name == tname
        if isinstance(v, KObj):
            return v.cls.is_a(tname)
        return False

    def match_pat(self, p, v, env):
        k = p[0]
        if k == 'pwild':
            return True
        if k == 'pvar':
            env.define(p[1], v)
            return True
        if k == 'plit':
            return v == p[1] and isinstance(v, bool) == isinstance(p[1], bool)
        if k == 'pconst':
            try:
                return self.eq_const(env.lookup(p[1]), v)
            except KalebError:
                return False
        if k == 'pbind':
            env.define(p[1], v)
            return self.match_pat(p[2], v, env)
        if k == 'ptuple':
            return (isinstance(v, tuple) and len(v) == len(p[1])
                    and all(self.match_pat(sp, x, env) for sp, x in zip(p[1], v)))
        if k == 'pcons':
            return (isinstance(v, list) and len(v) > 0 and self.match_pat(p[1], v[0], env)
                    and self.match_pat(p[2], v[1:], env))
        if k == 'palt':
            return any(self.match_pat(sp, v, env) for sp in p[1])
        if k == 'ptype':
            if not self.type_ok(v, p[2], env):
                return False
            if p[1] != '_':
                env.define(p[1], v)
            return True
        if k == 'pctor':
            name, subs = p[1], p[2]
            if name in ('List', 'Seq', 'Vector', 'Array'):
                return (isinstance(v, list) and len(v) == len(subs)
                        and all(self.match_pat(sp, x, env) for sp, x in zip(subs, v)))
            if name == 'Some':
                return isinstance(v, KSome) and len(subs) == 1 and self.match_pat(subs[0], v.value, env)
            try:
                cls = env.lookup(name)
            except KalebError:
                return False
            if isinstance(cls, KClass) and isinstance(v, KObj) and v.cls.is_a(cls.name):
                fs = v.fields() if v.cls is cls else [v.env.vars.get(q[0]) for q in cls.params]
                return len(fs) == len(subs) and all(self.match_pat(sp, x, env) for sp, x in zip(subs, fs))
            if isinstance(cls, KObj):  # custom extractor object with unapply
                r = self.call_method(cls, 'unapply', [v], {})
                if isinstance(r, KSome):
                    r = r.value
                elif r is NONE or r is False:
                    return False
                items = list(r) if isinstance(r, tuple) else [r]
                return len(items) == len(subs) and all(self.match_pat(sp, x, env) for sp, x in zip(subs, items))
            return False
        raise KalebError(f'bad pattern {k}')

    @staticmethod
    def eq_const(c, v):
        return c is v or (c == v and isinstance(c, bool) == isinstance(v, bool))
