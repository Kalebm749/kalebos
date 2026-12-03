"""Kaleb standard library: builtins and methods on built-in types."""
import functools
import math
import random
import time

from .lexer import KalebError
from .values import (Builtin, HostModule, Prop, BoundMethod, KFunc, KObj, KSome, NONE, KExc,
                     KalebThrow, show)

NUM = (int, float)


def _opt(x):
    return NONE if x is None else KSome(x)


def _nse(msg):
    return KalebThrow(KExc('NoSuchElementException', msg))


class StdMixin:
    NULLARY = {
        'length', 'size', 'head', 'tail', 'last', 'init', 'isEmpty', 'nonEmpty', 'reverse',
        'toUpperCase', 'toLowerCase', 'trim', 'toInt', 'toDouble', 'toLong', 'toString',
        'toList', 'toSeq', 'toVector', 'toArray', 'keys', 'values', 'headOption', 'lastOption',
        'distinct', 'flatten', 'sorted', 'sum', 'product', 'min', 'max', 'zipWithIndex',
        'toMap', 'toSet', 'isDefined', 'get', 'capitalize', 'lines', 'abs', 'indices',
        'unzip', 'swap', 'getMessage', 'message', 'mkString', 'toBoolean', 'isNaN',
        'floor', 'ceil', 'round', 'sqrt', 'iterator', 'keySet', 'chars', 'toChar',
        'isDigit', 'isLetter', 'name', 'isUpper', 'isLower', 'isWhitespace', 'isLetterOrDigit', 'trimStart', 'trimEnd',
    }

    # ---------- builtins ----------
    def install_builtins(self):
        g = self.globals

        def println(*a):
            self.out((show(a[0]) if a else '') + '\n')

        def pr(*a):
            self.out(''.join(show(x) for x in a))

        def mk_map(*pairs):
            d = {}
            for p in pairs:
                if not (isinstance(p, tuple) and len(p) == 2):
                    raise KalebError('Map(...) expects key -> value pairs')
                d[p[0]] = p[1]
            return d

        def require(c, msg=None):
            if c is not True:
                raise KalebThrow(KExc('IllegalArgumentException', 'requirement failed' + (f': {msg}' if msg else '')))

        def assert_(c, msg=None):
            if c is not True:
                raise KalebThrow(KExc('AssertionError', f'assertion failed' + (f': {msg}' if msg else '')))

        def regs(name, fn, **kw):
            g.define(name, Builtin(name, fn, **kw))

        regs('println', println)
        regs('print', pr)
        for n in ('List', 'Seq', 'Vector', 'Array', 'Set'):
            regs(n, (lambda *a: list(dict.fromkeys(a))) if n == 'Set' else (lambda *a: list(a)))
        g.define('Nil', [])
        regs('Map', mk_map)
        regs('Some', lambda v: KSome(v))
        g.define('None', NONE)
        regs('Option', lambda v: NONE if v is None else KSome(v))
        regs('require', require)
        regs('assert', assert_)
        regs('identity', lambda x: x)
        regs('readLine', lambda *a: input())
        regs('math_', lambda: None)
        for n in ('Exception', 'RuntimeException', 'IllegalArgumentException',
                  'IllegalStateException', 'NoSuchElementException', 'ArithmeticException',
                  'UnsupportedOperationException', 'Error'):
            regs(n, (lambda nm: (lambda msg='': KExc(nm, msg)))(n))
        self.register_module('math', {
            'sqrt': Builtin('sqrt', math.sqrt), 'pow': Builtin('pow', lambda a, b: float(a) ** b),
            'abs': Builtin('abs', abs), 'max': Builtin('max', max), 'min': Builtin('min', min),
            'floor': Builtin('floor', lambda x: int(math.floor(x))),
            'ceil': Builtin('ceil', lambda x: int(math.ceil(x))),
            'round': Builtin('round', lambda x: int(math.floor(x + 0.5))),
            'log': Builtin('log', math.log), 'sin': Builtin('sin', math.sin),
            'cos': Builtin('cos', math.cos), 'pi': math.pi, 'e': math.e,
            'random': Builtin('random', random.random),
            'randomInt': Builtin('randomInt', lambda n: random.randrange(n)),
        })
        g.define('Math', g.vars['math'])
        self.register_module('Time', {
            'nowMillis': Prop(lambda: int(time.time() * 1000)),
            'nowSeconds': Prop(lambda: int(time.time())),
        })

    # ---------- helpers ----------
    def iterate(self, v):
        if isinstance(v, list):
            return list(v)
        if isinstance(v, dict):
            return list(v.items())
        if isinstance(v, str):
            return list(v)
        if isinstance(v, KSome):
            return [v.value]
        if v is NONE:
            return []
        if isinstance(v, tuple):
            return list(v)
        raise KalebError(f'cannot iterate over {show(v)}')

    def _f(self, f):
        return lambda *x: self.call_value(f, list(x), {})

    def _p(self, f):
        g = self._f(f)
        return lambda *x: g(*x) is True

    @staticmethod
    def _key(v):
        return v if not isinstance(v, bool) else int(v)

    # ---------- dispatch ----------
    def std_method(self, obj, name, a, kw):
        try:
            if isinstance(obj, bool):
                pass
            elif isinstance(obj, str):
                return self.str_method(obj, name, a)
            elif isinstance(obj, NUM):
                return self.num_method(obj, name, a)
            elif isinstance(obj, list):
                return self.list_method(obj, name, a)
            elif isinstance(obj, dict):
                return self.map_method(obj, name, a)
            elif isinstance(obj, (KSome,)) or obj is NONE:
                return self.opt_method(obj, name, a)
            elif isinstance(obj, tuple):
                if name == 'swap':
                    return (obj[1], obj[0])
                if name[:1] == '_' and name[1:].isdigit():
                    return obj[int(name[1:]) - 1]
            elif isinstance(obj, KExc):
                if name in ('getMessage', 'message'):
                    return obj.msg
                if name in ('name', 'getClass'):
                    return obj.name
            elif isinstance(obj, (KFunc, Builtin, BoundMethod)):
                if name == 'apply':
                    return self.call_value(obj, a, kw)
                if name == 'andThen':
                    return Builtin('andThen', lambda *x: self.call_value(a[0], [self.call_value(obj, list(x), {})], {}))
                if name == 'compose':
                    return Builtin('compose', lambda *x: self.call_value(obj, [self.call_value(a[0], list(x), {})], {}))
            if name == 'toString':
                return show(obj)
            if name == 'equals':
                return obj == a[0]
            if name == 'hashCode':
                return hash(obj) & 0x7fffffff
            if name == 'isInstanceOf':
                raise KalebError('isInstanceOf unsupported; use pattern matching')
        except (IndexError, TypeError, ValueError, KeyError) as e:
            raise KalebError(f'{name} failed on {show(obj)}: {e}')
        raise KalebError(f'{show(obj)} has no member {name}')

    # ---------- numbers ----------
    def num_method(self, n, name, a):
        if name == 'to':
            return list(range(n, a[0] + 1))
        if name == 'until':
            return list(range(n, a[0]))
        if name == 'max': return max(n, a[0])
        if name == 'min': return min(n, a[0])
        if name == 'abs': return abs(n)
        if name == 'toInt' or name == 'toLong': return int(n)
        if name == 'toDouble': return float(n)
        if name == 'toString': return show(n)
        if name == 'toChar': return chr(n)
        if name == 'floor': return float(math.floor(n)) if isinstance(n, float) else n
        if name == 'ceil': return float(math.ceil(n)) if isinstance(n, float) else n
        if name == 'round': return int(math.floor(n + 0.5))
        if name == 'sqrt': return math.sqrt(n)
        if name == 'isNaN': return n != n
        if name == 'pow': return float(n) ** a[0]
        if name == 'format': raise KalebError('use "%d".format(n)')
        raise KalebError(f'{show(n)} has no member {name}')

    # ---------- strings ----------
    def str_method(self, s, name, a):
        if name in ('length', 'size'): return len(s)
        if name == 'toUpperCase': return s.upper()
        if name == 'toLowerCase': return s.lower()
        if name == 'trim': return s.strip()
        if name == 'capitalize': return s[:1].upper() + s[1:]
        if name == 'isEmpty': return not s
        if name == 'nonEmpty': return bool(s)
        if name == 'toInt':
            try: return int(s.strip())
            except ValueError: raise KalebThrow(KExc('NumberFormatException', f'For input string: "{s}"'))
        if name == 'toDouble':
            try: return float(s.strip())
            except ValueError: raise KalebThrow(KExc('NumberFormatException', f'For input string: "{s}"'))
        if name == 'toBoolean': return s.strip().lower() == 'true'
        if name == 'split':
            return s.split(a[0]) if a[0] else list(s)
        if name == 'lines': return s.splitlines()
        if name == 'matches':
            import re
            return re.fullmatch(a[0], s) is not None
        if name == 'contains': return a[0] in s
        if name == 'startsWith': return s.startswith(a[0])
        if name == 'endsWith': return s.endswith(a[0])
        if name == 'replace': return s.replace(a[0], a[1])
        if name == 'substring': return s[a[0]:a[1]] if len(a) > 1 else s[a[0]:]
        if name == 'indexOf': return s.find(a[0], a[1]) if len(a) > 1 else s.find(a[0])
        if name == 'lastIndexOf': return s.rfind(a[0])
        if name == 'slice': return s[a[0]:a[1]]
        if name == 'replaceAll':
            import re
            return re.sub(a[0], a[1], s)
        if name == 'compareTo': return (s > a[0]) - (s < a[0])
        if name == 'trimStart': return s.lstrip()
        if name == 'trimEnd': return s.rstrip()
        if name == 'stripSuffix': return s[:-len(a[0])] if a[0] and s.endswith(a[0]) else s
        if name == 'isUpper': return s.isupper()
        if name == 'isLower': return s.islower()
        if name == 'isWhitespace': return s.isspace()
        if name == 'isLetterOrDigit': return s.isalnum()
        if name == 'charAt': return s[a[0]]
        if name == 'reverse': return s[::-1]
        if name == 'take': return s[:a[0]]
        if name == 'drop': return s[a[0]:]
        if name == 'head': return s[0]
        if name == 'last': return s[-1]
        if name == 'format': return s % tuple(a)
        if name == 'toList' or name == 'chars': return list(s)
        if name == 'toString': return s
        if name == 'isDigit': return s.isdigit()
        if name == 'isLetter': return s.isalpha()
        if name == 'padTo': return s.ljust(a[0], a[1] if len(a) > 1 else ' ')
        if name == 'mkString': return s
        if name in ('map', 'filter', 'foreach', 'exists', 'forall', 'count'):
            r = self.list_method(list(s), name, a)
            return ''.join(r) if name in ('filter',) else r
        if name == 'stripPrefix': return s[len(a[0]):] if s.startswith(a[0]) else s
        raise KalebError(f'String has no member {name}')

    # ---------- options ----------
    def opt_method(self, o, name, a):
        some = isinstance(o, KSome)
        if name == 'isDefined': return some
        if name == 'isEmpty': return not some
        if name == 'nonEmpty': return some
        if name == 'get':
            if some: return o.value
            raise _nse('None.get')
        if name == 'getOrElse':
            return o.value if some else (self.call_value(a[0], [], {}) if isinstance(a[0], KFunc) and a[0].params == [] else a[0])
        if name == 'orElse': return o if some else a[0]
        if name == 'map': return KSome(self.call(a[0], o.value)) if some else NONE
        if name == 'flatMap': return self.call(a[0], o.value) if some else NONE
        if name == 'filter': return o if some and self.call(a[0], o.value) is True else NONE
        if name == 'foreach':
            if some: self.call(a[0], o.value)
            return None
        if name == 'exists': return some and self.call(a[0], o.value) is True
        if name == 'contains': return some and o.value == a[0]
        if name == 'fold': return self.call(a[1], o.value) if some else a[0]
        if name == 'toList': return [o.value] if some else []
        raise KalebError(f'Option has no member {name}')

    # ---------- maps ----------
    def map_method(self, d, name, a):
        if name in ('size', 'length'): return len(d)
        if name == 'isEmpty': return not d
        if name == 'nonEmpty': return bool(d)
        if name == 'get': return KSome(d[a[0]]) if a[0] in d else NONE
        if name == 'getOrElse': return d[a[0]] if a[0] in d else a[1]
        if name == 'apply':
            if a[0] in d: return d[a[0]]
            raise _nse(f'key not found: {show(a[0])}')
        if name in ('contains', 'isDefinedAt'): return a[0] in d
        if name in ('keys', 'keySet'): return list(d.keys())
        if name == 'values': return list(d.values())
        if name == 'toList' or name == 'toSeq': return list(d.items())
        if name == 'updated': return {**d, a[0]: a[1]}
        if name == '+':
            return {**d, a[0][0]: a[0][1]}
        if name == '-': return {k: v for k, v in d.items() if k != a[0]}
        if name == 'mapValues': return {k: self.call(a[0], v) for k, v in d.items()}
        if name == 'toMap': return d
        if name == 'foreach':
            for k, v in list(d.items()): self.call(a[0], (k, v))
            return None
        if name in ('filter', 'filterNot'):
            keep = name == 'filter'
            return {k: v for k, v in d.items() if (self.call(a[0], (k, v)) is True) == keep}
        if name == 'map':
            r = [self.call(a[0], (k, v)) for k, v in d.items()]
            if r and all(isinstance(x, tuple) and len(x) == 2 for x in r):
                return dict(r)
            return r
        return self.list_method(list(d.items()), name, a)

    # ---------- lists ----------
    def list_method(self, xs, name, a):
        f = self._f(a[0]) if a else None
        p = self._p(a[0]) if a else None
        if name == 'map': return [f(x) for x in xs]
        if name == 'flatMap':
            r = []
            for x in xs: r.extend(self.iterate(f(x)))
            return r
        if name in ('filter', 'withFilter'): return [x for x in xs if p(x)]
        if name == 'filterNot': return [x for x in xs if not p(x)]
        if name == 'foreach':
            for x in xs: f(x)
            return None
        if name == 'collect':
            r = []
            for x in xs:
                try: r.append(f(x))
                except KalebThrow as t:
                    if not (isinstance(t.value, KExc) and t.value.name == 'MatchError'): raise
            return r
        if name in ('foldLeft', 'fold'):
            zero = a[0]
            def go(g):
                acc = zero
                for x in xs: acc = self.call(g, acc, x)
                return acc
            return go(a[1]) if len(a) > 1 else Builtin('foldLeft', go)
        if name == 'foldRight':
            zero = a[0]
            def go(g):
                acc = zero
                for x in reversed(xs): acc = self.call(g, x, acc)
                return acc
            return go(a[1]) if len(a) > 1 else Builtin('foldRight', go)
        if name in ('reduce', 'reduceLeft'):
            if not xs: raise KalebThrow(KExc('UnsupportedOperationException', 'empty.reduce'))
            acc = xs[0]
            for x in xs[1:]: acc = f(acc, x)
            return acc
        if name == 'sum': return sum(xs) if xs else 0
        if name == 'product':
            r = 1
            for x in xs: r *= x
            return r
        if name == 'min':
            if not xs: raise KalebThrow(KExc('UnsupportedOperationException', 'empty.min'))
            return min(xs)
        if name == 'max':
            if not xs: raise KalebThrow(KExc('UnsupportedOperationException', 'empty.max'))
            return max(xs)
        if name == 'minBy': return min(xs, key=lambda x: self._key(f(x)))
        if name == 'maxBy': return max(xs, key=lambda x: self._key(f(x)))
        if name == 'sortBy': return sorted(xs, key=lambda x: self._key(f(x)))
        if name == 'sorted': return sorted(xs)
        if name == 'sortWith':
            g = self._f(a[0])
            return sorted(xs, key=functools.cmp_to_key(lambda x, y: -1 if g(x, y) is True else (1 if g(y, x) is True else 0)))
        if name == 'reverse': return xs[::-1]
        if name == 'take': return xs[:max(a[0], 0)]
        if name == 'drop': return xs[max(a[0], 0):]
        if name == 'takeRight': return xs[-a[0]:] if a[0] else []
        if name == 'dropRight': return xs[:-a[0]] if a[0] else xs
        if name == 'takeWhile':
            r = []
            for x in xs:
                if not p(x): break
                r.append(x)
            return r
        if name == 'dropWhile':
            i = 0
            while i < len(xs) and p(xs[i]): i += 1
            return xs[i:]
        if name == 'indexWhere':
            return next((i for i, x in enumerate(xs) if p(x)), -1)
        if name == 'lastIndexWhere':
            return next((i for i in range(len(xs) - 1, -1, -1) if p(xs[i])), -1)
        if name == 'span':
            i = 0
            while i < len(xs) and p(xs[i]): i += 1
            return (xs[:i], xs[i:])
        if name == 'patch':
            return xs[:a[0]] + list(a[1]) + xs[a[0] + a[2]:]
        if name == 'head':
            if not xs: raise _nse('head of empty list')
            return xs[0]
        if name == 'last':
            if not xs: raise _nse('last of empty list')
            return xs[-1]
        if name == 'headOption': return KSome(xs[0]) if xs else NONE
        if name == 'lastOption': return KSome(xs[-1]) if xs else NONE
        if name == 'tail':
            if not xs: raise _nse('tail of empty list')
            return xs[1:]
        if name == 'init':
            if not xs: raise _nse('init of empty list')
            return xs[:-1]
        if name == 'isEmpty': return not xs
        if name == 'nonEmpty': return bool(xs)
        if name in ('length', 'size'): return len(xs)
        if name == 'contains': return a[0] in xs
        if name == 'exists': return any(p(x) for x in xs)
        if name == 'forall': return all(p(x) for x in xs)
        if name == 'find':
            for x in xs:
                if p(x): return KSome(x)
            return NONE
        if name == 'count': return sum(1 for x in xs if p(x)) if a else len(xs)
        if name == 'zip': return list(zip(xs, a[0]))
        if name == 'zipWithIndex': return [(x, i) for i, x in enumerate(xs)]
        if name == 'indexOf': return xs.index(a[0]) if a[0] in xs else -1
        if name == 'indices': return list(range(len(xs)))
        if name == 'mkString':
            if len(a) == 0: return ''.join(show(x) for x in xs)
            if len(a) == 1: return a[0].join(show(x) for x in xs)
            return a[0] + a[1].join(show(x) for x in xs) + a[2]
        if name in ('distinct', 'toSet'): return list(dict.fromkeys(xs))
        if name == 'flatten':
            r = []
            for x in xs: r.extend(self.iterate(x))
            return r
        if name == 'groupBy':
            d = {}
            for x in xs: d.setdefault(f(x), []).append(x)
            return d
        if name == 'partition':
            yes = [x for x in xs if p(x)]
            return (yes, [x for x in xs if not p(x)])
        if name == 'slice': return xs[a[0]:a[1]]
        if name in ('toList', 'toSeq', 'toVector', 'toArray', 'iterator'): return list(xs)
        if name == 'toMap': return dict(xs)
        if name == 'apply': return self.call_value(xs, a, {})
        if name == 'updated':
            r = list(xs); r[a[0]] = a[1]; return r
        if name == 'splitAt': return (xs[:a[0]], xs[a[0]:])
        if name == 'unzip': return ([x[0] for x in xs], [x[1] for x in xs])
        if name == 'grouped': return [xs[i:i + a[0]] for i in range(0, len(xs), a[0])]
        if name == 'by': return xs[::a[0]]
        if name == 'takeWhile': return xs
        if name in ('+:', 'prepended'): return [a[0]] + xs
        if name in (':+', 'appended', '+'): return xs + [a[0]]
        if name in ('++', 'concat', ':::'): return xs + list(a[0])
        if name == 'toString': return show(xs)
        if name == 'foreachWithIndex':
            for i, x in enumerate(xs): self.call(a[0], x, i)
            return None
        raise KalebError(f'List has no member {name}')
