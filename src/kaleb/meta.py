"""Meta: the small set of host primitives a Kaleb-written Kaleb implementation stands on.

Everything about the *language* (reading source, parsing, scoping, evaluation, pattern matching, classes, control flow)
is written in Kaleb (src/kalebos/self/*.kb). These primitives are the *runtime*: environments, the standard library,
function and object identity, and the circuit engine. See docs/SELFHOST.md."""
import math

from . import values as V
from .lexer import KalebError
from .parser import parse, LINES
from .values import (Env, KFunc, Builtin, KClass, KObj, KSome, NONE, KExc, KalebThrow, show)


def install(interp):
    def env_new(parent=None):
        return Env(parent)

    def apply(f, args, kwargs=None):
        return interp.call_value(f, list(args), dict(kwargs or {}))

    def mk_fn(name, handler):
        # a guest function: callable from the host standard library (map, filter, ...) and from other guest code
        def call(*args, **kwargs):
            return interp.call_value(handler, [list(args), dict(kwargs)], {})
        return Builtin(name, call, True)

    def mk_nullary(name, handler):
        f = KFunc(name, None, ('hostcall', handler), None)
        return f

    def force(v):
        return interp.call_func(v, [], {}) if isinstance(v, KFunc) and v.nullary else v

    def new_class(name, params, parent, traits, is_case, is_object, env, ctor=None):
        cls = KClass(name, [(p, None) for p in params], parent.name if isinstance(parent, KClass) else None, [], [t.name for t in traits], [], env, bool(is_case), bool(is_object))
        cls.ctor = ctor
        return cls

    def new_object(cls, env):
        obj = KObj(cls, env)
        env.vars['this'] = obj
        return obj

    def fields(obj):
        return obj.fields()

    def is_a(v, name):
        return interp.type_ok(v, name, None)

    def eq_const(c, v):
        return interp.eq_const(c, v)

    def lookup_or_none(env, name):
        e = env
        while e is not None:
            if name in e.vars:
                return KSome(e.vars[name])
            e = e.parent
        return NONE

    def assign(env, name, v):
        env.assign(name, v)

    def define(env, name, v, mutable=False):
        env.define(name, v, bool(mutable))

    def own(env, name):
        return KSome(env.vars[name]) if name in env.vars else NONE

    def class_of(v):
        return v.cls if isinstance(v, KObj) else None

    def class_name(c):
        return c.name

    def kind(v):
        if isinstance(v, KObj): return 'object'
        if isinstance(v, KClass): return 'class'
        if isinstance(v, KSome): return 'some'
        if v is NONE: return 'none'
        if isinstance(v, KExc): return 'exc'
        if isinstance(v, KFunc): return 'func'
        if isinstance(v, V.HostModule): return 'module'
        if isinstance(v, (V.Builtin, V.BoundMethod)): return 'builtin'
        return 'value'

    def some_value(v):
        return v.value

    def exc(name, msg):
        return KExc(str(name), str(msg))

    def _exc_at(msg, lvl):
        e = KExc('RuntimeException', str(msg))
        e.lvl = int(lvl)
        return e

    def exc_name(e): return e.name if isinstance(e, KExc) else ''
    def exc_msg(e): return e.msg if isinstance(e, KExc) else ''

    def host_eval(node, env):
        return interp.ev(node, env)

    def iterate(v):
        return list(interp.iterate(v))

    def mark_line(node, n):
        LINES[id(node)] = int(n)
        return node

    def line_of(node):
        v = LINES.get(id(node))
        return -1 if v is None else v

    def import_hook(name):
        hook = getattr(interp, 'import_hook', None)
        if hook is not None and name:
            hook(name)

    def is_nan(v):
        return isinstance(v, float) and math.isnan(v)

    def raw(env, name):
        return env.lookup(name)

    def get(env, name):
        v = env.lookup(name)
        return interp.call_func(v, [], {}) if isinstance(v, KFunc) and v.nullary else v

    def fail(msg):
        raise KalebError(str(msg))

    def fail_final(msg):
        e = KalebError(str(msg))
        e.lined = True
        e.final = True
        raise e

    def set_label(v, name):
        if hasattr(v, 'kb_set_label'):
            v.kb_set_label(name)
        return None

    def vars_of(env):
        return [(k, x) for k, x in env.vars.items()]

    from .parser import TYPES, PTYPES

    def set_type(node, t):
        TYPES[id(node)] = t
        return node

    def set_ptypes(params, ts):
        PTYPES[id(params)] = list(ts)
        return params

    import os

    def source(name):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'self', str(name) + '.kb')) as fh:
            return fh.read()

    interp.register_module('Meta', {
        'source': Builtin('source', source),
        'setType': Builtin('setType', set_type), 'setPTypes': Builtin('setPTypes', set_ptypes),
        'tuple': Builtin('tuple', lambda xs: tuple(xs)), 'tupleSize': Builtin('tupleSize', lambda t: len(t)), 'tupleList': Builtin('tupleList', lambda t: list(t)),
        'raw': Builtin('raw', raw), 'get': Builtin('get', get), 'fail': Builtin('fail', fail), 'failFinal': Builtin('failFinal', fail_final), 'setLabel': Builtin('setLabel', set_label),
        'varsOf': Builtin('varsOf', vars_of), 'globals': Builtin('globals', lambda: interp.globals),
        'objEnv': Builtin('objEnv', lambda o: o.env), 'isObject': Builtin('isObject', lambda o: isinstance(o, KObj)),
        'has': Builtin('has', lambda env, name: env.has(name)),
        'parse': Builtin('parse', parse), 'markLine': Builtin('markLine', mark_line), 'lineOf': Builtin('lineOf', line_of),
        'env': Builtin('env', env_new), 'define': Builtin('define', define), 'assign': Builtin('assign', assign),
        'lookup': Builtin('lookup', lookup_or_none), 'own': Builtin('own', own),
        'fn': Builtin('fn', mk_fn), 'nullary': Builtin('nullary', mk_nullary), 'force': Builtin('force', force),
        'apply': Builtin('apply', apply),
        'invoke': Builtin('invoke', lambda o, n, a, k=None: interp.call_method(o, n, list(a), dict(k or {}))),
        'member': Builtin('member', lambda o, n: interp.get_member(o, n)),
        'binop': Builtin('binop', lambda op, a, b: interp.binop(op, a, b)),
        'neg': Builtin('neg', lambda v: interp.call_method(v, 'unary_-', [], {}) if isinstance(v, KObj) else -v),
        'show': Builtin('show', show), 'isType': Builtin('isType', is_a), 'eqConst': Builtin('eqConst', eq_const),
        'newClass': Builtin('newClass', new_class), 'newObject': Builtin('newObject', new_object),
        'classOf': Builtin('classOf', class_of), 'className': Builtin('className', class_name),
        'fields': Builtin('fields', fields), 'kind': Builtin('kind', kind), 'someValue': Builtin('someValue', some_value),
        'some': Builtin('some', lambda v: KSome(v)), 'exc': Builtin('exc', exc),
        'excName': Builtin('excName', exc_name), 'excAt': Builtin('excAt', lambda msg, lvl: _exc_at(msg, lvl)), 'excLvl': Builtin('excLvl', lambda e: getattr(e, 'lvl', -9)), 'excFinal': Builtin('excFinal', lambda e: bool(getattr(e, 'final', False))), 'excMsg': Builtin('excMsg', exc_msg),
        'hostEval': Builtin('hostEval', host_eval), 'wire': Builtin('wire', lambda a, b: interp.binop('-->', a, b)),
        'iterate': Builtin('iterate', iterate), 'importHook': Builtin('importHook', import_hook),
        'isAncestor': Builtin('isAncestor', lambda c, name: c.is_a(name)),
        'isNaN': Builtin('isNaN', is_nan),
    })
