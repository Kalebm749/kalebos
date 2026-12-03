"""Runtime values for Kaleb."""
from .lexer import KalebError

INTERP = None  # set by Interpreter; lets show()/__eq__ call user methods


class Env:
    __slots__ = ('vars', 'parent', 'mut')

    def __init__(self, parent=None):
        self.vars = {}
        self.parent = parent
        self.mut = set()

    def lookup(self, name):
        e = self
        while e is not None:
            if name in e.vars:
                return e.vars[name]
            e = e.parent
        raise KalebError(f'not found: {name}')

    def has(self, name):
        e = self
        while e is not None:
            if name in e.vars:
                return True
            e = e.parent
        return False

    def define(self, name, val, mutable=False):
        self.vars[name] = val
        if mutable:
            self.mut.add(name)
        else:
            self.mut.discard(name)

    def assign(self, name, val):
        e = self
        while e is not None:
            if name in e.vars:
                if name not in e.mut:
                    raise KalebError(f"reassignment to val '{name}'")
                e.vars[name] = val
                return
            e = e.parent
        raise KalebError(f'not found: {name}')


class KFunc:
    def __init__(self, name, params, body, env):
        self.name, self.params, self.body, self.env = name, params, body, env
        self.nullary = params is None and name is not None
        self.simple = params is not None and all(d is None for _, d in params)
        self.cb = None


class Builtin:
    def __init__(self, name, fn, kw=False):
        self.name, self.fn, self.kw = name, fn, kw


class Prop:
    """Host property: evaluated on member access (no parentheses)."""
    def __init__(self, fn):
        self.fn = fn


class HostModule:
    def __init__(self, name, members):
        self.name, self.members = name, members


class BoundMethod:
    def __init__(self, obj, name):
        self.obj, self.name = obj, name


class KClass:
    def __init__(self, name, params, parent, pargs, traits, body, env, is_case, is_object=False):
        self.name, self.params, self.parent, self.pargs = name, params, parent, pargs
        self.traits, self.body, self.env = traits, body, env
        self.is_case, self.is_object = is_case, is_object

    def is_a(self, name):
        if self.name == name:
            return True
        for n in ([self.parent] if self.parent else []) + list(self.traits):
            try:
                c = self.env.lookup(n)
            except KalebError:
                continue
            if isinstance(c, KClass) and c.is_a(name):
                return True
        return False


class KObj:
    def __init__(self, cls, env):
        self.cls, self.env = cls, env

    def fields(self):
        return [self.env.vars.get(p[0]) for p in self.cls.params]

    def __eq__(self, o):
        if self is o:
            return True
        if not isinstance(o, KObj) or not self.cls.is_case or self.cls is not o.cls:
            return False
        return self.fields() == o.fields()

    def __hash__(self):
        if self.cls.is_case:
            return hash((self.cls.name, show(self.fields())))
        return id(self)


class KSome:
    def __init__(self, v):
        self.value = v

    def __eq__(self, o):
        return isinstance(o, KSome) and self.value == o.value

    def __hash__(self):
        return hash(('Some', show(self.value)))


class _None:
    def __repr__(self):
        return 'None'


NONE = _None()


class KExc:
    def __init__(self, name, msg=''):
        self.name, self.msg = name, msg

    def __eq__(self, o):
        return isinstance(o, KExc) and (self.name, self.msg) == (o.name, o.msg)

    def __hash__(self):
        return hash((self.name, self.msg))


class KalebThrow(Exception):
    def __init__(self, value):
        super().__init__(show(value))
        self.value = value


class ReturnEx(Exception):
    def __init__(self, value):
        self.value = value


def fmt_float(v):
    if v != v:
        return 'NaN'
    if v in (float('inf'), float('-inf')):
        return 'Infinity' if v > 0 else '-Infinity'
    if v == int(v) and abs(v) < 1e15:
        return f'{v:.1f}'
    return repr(v)


def show(v):
    if v is None:
        return '()'
    if v is True:
        return 'true'
    if v is False:
        return 'false'
    if isinstance(v, float):
        return fmt_float(v)
    if isinstance(v, (int, str)):
        return str(v)
    if isinstance(v, list):
        return 'List(' + ', '.join(show(x) for x in v) + ')'
    if isinstance(v, tuple):
        return '(' + ', '.join(show(x) for x in v) + ')'
    if isinstance(v, dict):
        return 'Map(' + ', '.join(f'{show(k)} -> {show(x)}' for k, x in v.items()) + ')'
    if isinstance(v, KSome):
        return f'Some({show(v.value)})'
    if v is NONE:
        return 'None'
    if isinstance(v, KObj):
        ts = v.env.vars.get('toString')
        if isinstance(ts, (KFunc, Builtin)) and INTERP is not None:
            return show(INTERP.call_value(ts, [], {}))
        if v.cls.is_object:
            return v.cls.name
        if v.cls.is_case or v.cls.params:
            return f'{v.cls.name}(' + ', '.join(show(x) for x in v.fields()) + ')'
        return f'{v.cls.name}@{id(v) & 0xffff:x}'
    if isinstance(v, KExc):
        return f'{v.name}: {v.msg}' if v.msg else v.name
    if isinstance(v, KFunc):
        return '<function>'
    if isinstance(v, KClass):
        return f'<class {v.name}>'
    if isinstance(v, (Builtin, BoundMethod)):
        return '<function>'
    if isinstance(v, HostModule):
        return f'<module {v.name}>'
    if hasattr(v, 'to_text'):
        return v.to_text()
    return str(v)
