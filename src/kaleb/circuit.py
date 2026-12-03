"""Kaleb circuits: programs are electrical paths.

A circuit is built from components (batteries, switches, gates, capacitors, ...)
joined with the wire operator  -->  e.g.

    circuit Flashlight {
      val cell = Battery(5)
      val sw   = Button("switch")
      val gate = Switch()
      cell --> gate.sig
      sw   --> gate.ctl
      gate --> Resistor(0.8) --> Lamp("bulb") --> Ground()
      at(3, sw, 5)
    }

Wires carry voltages (numbers). 5 V is logic HIGH, anything >= 2.5 V reads as high.
Time is discrete: every tick, every component computes its output from its inputs'
outputs of the previous tick (one tick of propagation delay per part), so feedback,
latches, clocks and counters behave like real sequential hardware.
"""
from .lexer import KalebError
from .values import Builtin, KSome, NONE, show

HIGH = 5.0
THRESH = 2.5
BUILD_STACK = []          # circuits currently being built (innermost last)
INTERP = None


def hi(v):
    return v >= THRESH


def fmt_v(v):
    return f'{v:g}'


# ----------------------------------------------------------------- components
# kind -> (max inputs, port aliases). max None = any number of inputs (variadic)
SPEC = {
    'Battery': (0, []), 'Const': (0, []), 'Clock': (0, []), 'Ground': (1, []),
    'In': (1, []), 'Input': (1, []), 'Button': (1, []),
    'Out': (1, []), 'Lamp': (1, []), 'Probe': (1, []),
    'Switch': (2, ['sig', 'ctl']), 'Relay': (2, ['sig', 'ctl']),
    'Resistor': (1, []), 'Divider': (1, []), 'Diode': (1, []), 'Capacitor': (1, []),
    'Amp': (1, []), 'Delay': (1, []), 'Not': (1, []),
    'And': (None, []), 'Or': (None, []), 'Nand': (None, []), 'Nor': (None, []),
    'Xor': (None, []), 'Xnor': (None, []), 'Sum': (None, []),
    'Comparator': (2, ['a', 'b']), 'Mux': (3, ['sel', 'a', 'b']),
    'Latch': (2, ['s', 'r']), 'FlipFlop': (2, ['d', 'clk']),
    'Toggle': (1, ['clk']), 'Counter': (2, ['clk', 'reset']),
    'Fn': (None, []),
    'Sense': (0, []), 'Act': (1, []),
}
OBSERVED = {'Lamp', 'Out', 'Probe', 'Act'}
SOURCES_SHOWN = {'Clock', 'Button', 'Input', 'In', 'Sense'}

# Host hooks (set by KalebOS): sensors read the machine, actuators change it.
# Only a circuit that was switched on with  Circuit.live()  may fire actuators; otherwise Act parts
# merely record what they WOULD do, so simulating a circuit is always safe.
SENSORS = {}     # name -> fn() -> float (volts; booleans map to 0/5)
ACTIONS = {}     # name -> fn(on: bool, arg) -> None
GLYPH = {'Battery': '⚡', 'Ground': '⏚', 'Lamp': '◯', 'Out': '▷', 'Clock': '∿'}


class Port:
    def __init__(self, comp, idx):
        self.comp, self.idx = comp, idx

    def to_text(self):
        return f'{self.comp.name}.{self.comp.port_name(self.idx)}'


class Comp:
    _n = 0

    def __init__(self, kind, args):
        Comp._n += 1
        self.kind, self.args = kind, list(args)
        self.max_in = SPEC[kind][0]
        self.ins = [] if self.max_in is None else [None] * self.max_in
        self.out = 0.0
        self.st = {}
        self.ext = 0.0                    # external drive (Button / In)
        self.uid = Comp._n
        self.label = None
        # constructor argument that names the part: Lamp("bulb"), Out("sum"), Button("go")
        if kind in ('Lamp', 'Out', 'Probe', 'Button', 'Input', 'In', 'Sense', 'Act') and args and isinstance(args[0], str):
            self.label = args[0]
        self.explicit = self.label is not None
        self.owner = None
        self.idx = 1

    @property
    def name(self):
        return self.label or (self.kind + (str(self.idx) if self.idx > 1 else ''))

    def port_name(self, idx):
        al = SPEC[self.kind][1]
        return al[idx] if idx < len(al) else f'in{idx}'

    def to_text(self):
        return f'{self.kind}<{self.name}>'

    # --- Kaleb protocol
    def kb_set_label(self, name):
        if not self.explicit:
            self.label = name

    def kb_member(self, name):
        al = SPEC[self.kind][1]
        if name in al:
            return Port(self, al.index(name))
        if name == 'in' or name == 'in0':
            return Port(self, 0)
        if name.startswith('in') and name[2:].isdigit():
            return Port(self, int(name[2:]))
        if name in ('value', 'voltage'):
            return self.out
        if name in ('on', 'lit', 'high'):
            return hi(self.out)
        if name == 'label' or name == 'name':
            return self.name
        if name == 'kind':
            return self.kind
        raise KalebError(f'{self.kind} has no port or property {name}')

    # --- wiring
    def free_port(self):
        if self.max_in is None:
            self.ins.append(None)
            return len(self.ins) - 1
        for i, s in enumerate(self.ins):
            if s is None:
                return i
        raise KalebError(f'no free input on {self.name}: all {self.max_in} are wired')

    # --- behaviour: next output from inputs (list of floats) at `tick`
    def compute(self, iv, tick):
        k, a = self.kind, self.args
        g = lambda i, d=0.0: iv[i] if i < len(iv) else d
        if k in ('Battery', 'Const'):
            return float(a[0]) if a else HIGH
        if k == 'Ground':
            return 0.0
        if k == 'Clock':
            half = max(1, int(a[0])) if a else 1
            return HIGH if (tick // half) % 2 == 0 else 0.0
        if k in ('Button', 'Input', 'In'):
            return iv[0] if self.ins and self.ins[0] is not None else self.ext
        if k in ('Out', 'Probe', 'Lamp', 'Act'):
            return g(0)
        if k == 'Sense':
            fn = SENSORS.get(str(a[0])) if a else None
            if fn is None or not getattr(self.owner, 'live_on', False):
                return self.ext          # simulated: drive it with at(t, sensor, v)
            try:
                v = fn()
            except Exception:
                return 0.0
            return HIGH if v is True else 0.0 if v is False or v is None else float(v)
        if k in ('Switch', 'Relay'):
            return g(0) if hi(g(1)) else 0.0
        if k == 'Resistor':          # attenuation: the fraction of the signal that gets through
            return g(0) * (float(a[0]) if a else 0.5)
        if k == 'Divider':           # voltage divider  Vout = Vin * R2 / (R1 + R2)
            r1, r2 = (float(a[0]), float(a[1])) if len(a) >= 2 else (1.0, 1.0)
            return g(0) * r2 / (r1 + r2)
        if k == 'Amp':
            return g(0) * (float(a[0]) if a else 2.0)
        if k == 'Diode':
            return g(0) if g(0) > 0 else 0.0
        if k == 'Capacitor':         # RC smoothing: charges and discharges over ~c ticks
            c = max(1.0, float(a[0])) if a else 3.0
            return self.out + (g(0) - self.out) / c
        if k == 'Delay':
            n = max(1, int(a[0])) if a else 1
            q = self.st.setdefault('q', [0.0] * n)
            q.append(g(0))
            return q.pop(0)
        if k == 'Not':
            return 0.0 if hi(g(0)) else HIGH
        if k in ('And', 'Nand'):
            r = bool(iv) and all(hi(x) for x in iv)
            return HIGH if r == (k == 'And') else 0.0
        if k in ('Or', 'Nor'):
            r = any(hi(x) for x in iv)
            return HIGH if r == (k == 'Or') else 0.0
        if k in ('Xor', 'Xnor'):
            r = sum(1 for x in iv if hi(x)) % 2 == 1
            return HIGH if r == (k == 'Xor') else 0.0
        if k == 'Sum':
            return float(sum(iv))
        if k == 'Comparator':
            return HIGH if g(0) > g(1) else 0.0
        if k == 'Mux':
            return g(2) if hi(g(0)) else g(1)
        if k == 'Latch':
            if hi(g(0)): return HIGH
            if hi(g(1)): return 0.0
            return self.out
        if k in ('FlipFlop', 'Toggle'):
            clk = g(1) if k == 'FlipFlop' else g(0)
            rising = hi(clk) and not self.st.get('prev', False)
            self.st['prev'] = hi(clk)
            if rising:
                return (g(0) if k == 'FlipFlop' else (0.0 if hi(self.out) else HIGH))
            return self.out
        if k == 'Counter':
            rising = hi(g(0)) and not self.st.get('prev', False)
            self.st['prev'] = hi(g(0))
            n = self.st.get('n', 0)
            if hi(g(1)):
                n = 0
            elif rising:
                n += 1
                if a and n > int(a[0]):
                    n = 0
            self.st['n'] = n
            return float(n)
        if k == 'Fn':
            if not iv:
                raise KalebError('Fn(...) has nothing wired in')
            r = INTERP.call_value(a[0], list(iv), {})
            return float(r) if not isinstance(r, bool) else (HIGH if r else 0.0)
        raise KalebError(f'unknown component {k}')


# ----------------------------------------------------------------- circuits
class Circuit:
    live_on = False

    def __init__(self, name, defn=None):
        self.cname, self.defn = name, defn
        self.comps = []
        self.tick_n = 0
        self.stimuli = {}                 # tick -> [(comp, volts)]
        self.hist = {}                    # comp -> [values per tick]
        self.events = []
        self.trace = []
        self.powered = False
        self.subs = []
        self.label = None

    # --- building
    def add(self, c):
        self.comps.append(c)
        if c.owner is None:
            c.owner = self
            c.idx = sum(1 for x in self.comps if x.kind == c.kind and x.owner is self)
        return c

    def adopt(self, sub):
        if sub not in self.subs:
            self.subs.append(sub)
        for c in sub.comps:
            if c not in self.comps:
                self.comps.append(c)
        for t, lst in sub.stimuli.items():
            self.stimuli.setdefault(t, []).extend(lst)

    @property
    def ins(self):
        return [c for c in self.comps if c.kind in ('In', 'Input') and c.ins and c.ins[0] is None]

    @property
    def outs(self):
        return [c for c in self.comps if c.kind == 'Out']

    # --- simulation
    def reset(self):
        self.tick_n, self.events, self.hist, self.powered = 0, [], {}, False
        self.trace = []
        for c in self.comps:
            c.out, c.st = 0.0, {}
        return self

    def step(self):
        t = self.tick_n
        for comp, v in self.stimuli.get(t, []):
            comp.ext = float(v)
        new = [(c, c.compute([s.out if s is not None else 0.0 for s in c.ins], t)) for c in self.comps]
        changed = False
        for c, v in new:
            if v != c.out:
                changed = True
                if c.kind == 'Lamp' and hi(v) != hi(c.out):
                    self.events.append((t, c.name, 'ON' if hi(v) else 'OFF'))
                if c.kind == 'Act' and hi(v) != hi(c.out):
                    self.events.append((t, c.name, 'ON' if hi(v) else 'OFF'))
                    self.fire(c, hi(v))
            c.out = v
        for c in self.comps:
            if c.kind in OBSERVED or c.kind in SOURCES_SHOWN or c.kind == 'Counter':
                self.hist.setdefault(c, []).append(c.out)
        if len(self.trace) < 600:
            self.trace.append([c.out for c in self.comps])
        self.tick_n += 1
        return changed

    def set_live(self, flag):
        self.live_on = bool(flag)
        for sub in self.subs:
            sub.set_live(flag)
        return self

    def fire(self, c, on):
        fn = ACTIONS.get(str(c.args[0])) if c.args else None
        if self.live_on and fn is not None:
            try:
                fn(on, c.args[1] if len(c.args) > 1 else None)
            except Exception as e:      # an actuator must never kill the circuit
                self.events.append((self.tick_n, c.name, f'ERROR {e}'))

    def run(self, n=20):
        self.powered = True
        for _ in range(int(n)):
            self.step()
        return self

    def settle(self, limit=200):
        self.powered = True
        quiet = 0
        pending = max(self.stimuli) + 1 if self.stimuli else 0
        for _ in range(int(limit)):
            quiet = 0 if self.step() else quiet + 1
            if quiet >= 2 and self.tick_n > pending:
                break
        return self

    def power(self, n=None):
        """Reset, switch on, and run: a fixed number of ticks, or until the circuit settles."""
        self.reset()
        if n is None:
            if any(c.kind == 'Clock' for c in self.comps):
                return self.run(max(self.stimuli or {0: 0}) + 24)
            return self.settle()
        return self.run(n)

    def find(self, name):
        for c in self.comps:
            if c.label == name:
                return c
        for c in self.comps:
            if c.name == name:
                return c
        raise KalebError(f'no part called {name!r} in {self.cname}')

    # --- visual mode
    def diagram(self):
        """Layout + recorded frames, as plain data (the GUI animates it)."""
        comps = self.comps
        idx = {id(c): i for i, c in enumerate(comps)}
        preds = [[idx[id(s)] for s in c.ins if s is not None and id(s) in idx] for c in comps]
        depth = [0] * len(comps)
        for _ in range(len(comps) + 1):            # longest-path relaxation; back edges (feedback) stop at the limit
            moved = False
            for i, ps in enumerate(preds):
                for p in ps:
                    if depth[i] < depth[p] + 1 and depth[p] + 1 <= len(comps):
                        if depth[p] < i or depth[p] + 1 <= max(depth):    # keeps feedback loops from running away
                            depth[i] = depth[p] + 1
                            moved = True
            if not moved:
                break
        cap = max([d for d in depth if d < len(comps)] or [0])
        depth = [min(d, cap) for d in depth]
        cols = {}
        for i, d in enumerate(depth):
            cols.setdefault(d, []).append(i)
        row = {}
        for d in sorted(cols):
            ordered = sorted(cols[d], key=lambda i: (sum(row.get(p, 0) for p in preds[i]) / len(preds[i])) if preds[i] else i)
            for r, i in enumerate(ordered):
                row[i] = r
        nodes = [{'id': i, 'name': c.name, 'kind': c.kind, 'col': depth[i], 'row': row[i]} for i, c in enumerate(comps)]
        edges = [(p, i) for i, ps in enumerate(preds) for p in ps]
        return {'kind': 'circuit', 'name': self.cname, 'nodes': nodes, 'edges': edges,
                'frames': [[round(v, 2) for v in fr] for fr in self.trace], 'events': self.events[:12]}

    def state(self):
        return [round(c.out, 2) for c in self.comps]

    # --- display
    def scope(self):
        rows = []
        order = [c for c in self.comps if c in self.hist and c.owner is self]
        w = max((len(c.name) for c in order), default=4)
        for c in order:
            vals = self.hist[c]
            top = max(HIGH, max(vals) if vals else HIGH)
            bars = ' ▁▂▃▄▅▆▇█'
            wave = ''.join(bars[min(8, int(round(v / top * 8)))] if v > 0 else '▁' for v in vals)
            rows.append(f'{c.name:<{w}} {wave}  {fmt_v(c.out)}')
        if self.events:
            rows.append('')
            for t, name, what in self.events[:12]:
                rows.append(f't={t:<3} {name} {what}')
        return '\n'.join(rows) if rows else '(no observed parts: add Lamp / Out / Probe)'

    def schematic(self):
        def rep(c):
            if c.owner is self:
                return c
            for sub in self.subs:
                if c in sub.comps:
                    return sub
            return c

        fan, has_in, nodes = {}, set(), []
        def see(n):
            if n not in nodes:
                nodes.append(n)
        for c in self.comps:
            for i, src in enumerate(c.ins):
                if src is None:
                    continue
                a, b = rep(src), rep(c)
                if a is b:
                    continue
                see(a); see(b)
                port = None
                if isinstance(b, Circuit):
                    port = c.name if c.kind in ('In', 'Input') else None
                elif SPEC[c.kind][0] != 1:
                    port = c.port_name(i)
                if (b, port) not in fan.setdefault(a, []):
                    fan[a].append((b, port))
                has_in.add(b)
        for c in self.comps:
            if c.owner is self:
                see(c)

        def node(n, port=None):
            if isinstance(n, Circuit):
                lab = f'\u27e6{(n.label + ":") if n.label else ""}{n.cname}\u27e7'
                return lab + (f'.{port}' if port else '')
            extra = ''
            if n.kind in ('Battery', 'Const') and n.args: extra = f' {fmt_v(n.args[0])}V'
            elif n.kind in ('Resistor', 'Amp', 'Capacitor', 'Delay', 'Clock') and n.args: extra = f' {fmt_v(n.args[0])}'
            g = GLYPH.get(n.kind, '')
            lab = n.name if n.label else n.kind
            if port is not None:
                lab += '.' + port
            if g:
                return f'{g}{lab}{extra}'
            return f'{lab}' if n.kind in SOURCES_SHOWN else f'[{lab}{extra}]'

        starts = [n for n in nodes if n not in has_in and fan.get(n)] or [n for n in nodes if fan.get(n)][:1]
        lines = []

        def dfs(n, trail, port):
            label = node(n, port)
            if any(n is t for t, _ in trail):
                lines.append(' \u2500\u25b6 '.join([l for _, l in trail] + [label]) + ' \u21ba')
                return
            outs = fan.get(n, [])
            if not outs:
                lines.append(' \u2500\u25b6 '.join([l for _, l in trail] + [label]))
                return
            for o, p in outs:
                if len(lines) > 60:
                    return
                dfs(o, trail + [(n, label)], p)

        for st in starts:
            dfs(st, [], None)
        out, seen = [], set()
        for ln in lines:
            if ln not in seen:
                seen.add(ln)
                out.append(ln)
        floating = [c.name for c in self.comps if c.owner is self and (
            (c.max_in and any(s is None for s in c.ins)) or (c.max_in is None and not c.ins))
            and c.kind not in ('In', 'Input', 'Button', 'Switch', 'Relay', 'Latch', 'FlipFlop', 'Counter',
                               'Mux', 'Comparator')]
        if floating:
            out += ['', 'open circuit: ' + ', '.join(floating) + ' has nothing wired in']
        return '\n'.join(out) if out else '(empty circuit)'

    def to_text(self):
        s = f'circuit {self.cname}: {len(self.comps)} parts\n' + self.schematic()
        if self.powered:
            s += '\n\n' + self.scope()
        return s

    # --- Kaleb protocol
    def kb_member(self, name):
        def m(fn):
            return Builtin(name, fn)
        if name == 'run': return m(lambda n=20: self.run(n))
        if name == 'power': return m(lambda n=None: self.power(n))
        if name == 'settle': return m(lambda: self.settle())
        if name == 'tick': return m(lambda: (self.step(), self)[1])
        if name == 'reset': return m(lambda: self.reset())
        if name == 'press': return m(lambda n: (setattr(self.find(n), 'ext', HIGH), self)[1])
        if name == 'release': return m(lambda n: (setattr(self.find(n), 'ext', 0.0), self)[1])
        if name == 'set': return m(lambda n, v: (setattr(self.find(n), 'ext', float(v)), self)[1])
        if name == 'at': return m(lambda t, n, v: self.at(t, n, v))
        if name == 'read': return m(lambda n: self.find(n).out)
        if name == 'lit': return m(lambda n: hi(self.find(n).out))
        if name == 'scope': return self.scope()
        if name == 'schematic': return self.schematic()
        if name == 'name': return self.cname
        if name == 'ticks': return self.tick_n
        if name == 'parts': return len(self.comps)
        if name == 'events': return [(t, n, w) for t, n, w in self.events]
        for c in self.comps:           # a named In/Out of this circuit: sub.sum, sub.a
            if c.label == name and c.kind in ('In', 'Input', 'Out'):
                return c
        raise KalebError(f'circuit {self.cname} has no member {name}')

    def at(self, t, target, v):
        comp = target if isinstance(target, Comp) else self.find(target)
        self.stimuli.setdefault(int(t), []).append((comp, v))
        return self

    def kb_set_label(self, name):
        if self.label is None:
            self.label = name

    def __call__(self, *args):
        if self.defn is None:
            raise KalebError('this circuit cannot be instantiated')
        return self.defn.build(list(args))


class CircuitDef:
    """`circuit Name(params) { ... }`: a reusable blueprint."""

    def __init__(self, interp, name, params, body, env):
        self.interp, self.name, self.params, self.body, self.env = interp, name, params, body, env

    def build(self, args):
        from .values import Env
        c = Circuit(self.name, self)
        env = Env(self.env)
        for i, (p, default) in enumerate(self.params):
            if i < len(args):
                env.define(p, args[i])
            elif default is not None:
                env.define(p, self.interp.ev(default, env))
            else:
                raise KalebError(f'missing argument {p} for circuit {self.name}')
        BUILD_STACK.append(c)
        try:
            self.interp.ev(('block', self.body, False), env)
        finally:
            BUILD_STACK.pop()
        if BUILD_STACK:
            BUILD_STACK[-1].adopt(c)
        return c

    def __call__(self, *args):
        return self.build(list(args))

    def kb_member(self, name):
        raise KalebError(f'{self.name} needs arguments: call it like {self.name}(...)')

    def to_text(self):
        return f'<circuit {self.name}>'


# ----------------------------------------------------------------- wiring
def _outputs(x):
    """What a thing contributes as a signal source: list of components."""
    if isinstance(x, Comp):
        return [x]
    if isinstance(x, Port):
        raise KalebError('a port is an input; wire INTO it, not from it')
    if isinstance(x, Circuit):
        outs = x.outs
        if not outs:
            raise KalebError(f'circuit {x.cname} has no Out(...) to wire from')
        return outs
    if isinstance(x, tuple):
        r = []
        for i in x:
            r += _outputs(i)
        return r
    raise KalebError(f'cannot wire from {show(x)}: not a component')


def _sinks(x):
    """Destination ports (or lazily chosen components)."""
    if isinstance(x, (Comp, Port)):
        return [x]
    if isinstance(x, Circuit):
        ins = x.ins
        if not ins:
            raise KalebError(f'circuit {x.cname} has no In(...) to wire into')
        return ins
    if isinstance(x, tuple):
        r = []
        for i in x:
            r += _sinks(i)
        return r
    raise KalebError(f'cannot wire into {show(x)}: not a component')


def wire(src, dst):
    """src --> dst.   Returns dst so paths chain:  a --> b --> c."""
    srcs = _outputs(src)
    dsts = _sinks(dst)
    cur = BUILD_STACK[-1] if BUILD_STACK else None
    if isinstance(dst, Circuit):
        # one source per In of the composite, in order
        pairs = list(zip(srcs, dsts)) if len(srcs) > 1 else [(srcs[0], dsts[_next_free_in(dsts)])]
        for s, d in pairs:
            _connect(s, Port(d, 0), cur)
    elif isinstance(dst, tuple) and len(srcs) == 1:
        for d in dsts:          # fan-out:  a --> (x, y)
            _connect(srcs[0], d if isinstance(d, Port) else Port(d, d.free_port()), cur)
    else:
        for s in srcs:
            d = dsts[0] if len(dsts) == 1 else None
            if d is None:
                raise KalebError('a group of sources can only feed one component')
            _connect(s, d if isinstance(d, Port) else Port(d, d.free_port()), cur)
    return dst if not isinstance(dst, Port) else dst.comp


def _next_free_in(ins):
    for i, c in enumerate(ins):
        if not getattr(c, '_fed', False):
            return i
    return len(ins) - 1


def _connect(src, port, cur):
    comp = port.comp
    if port.idx >= len(comp.ins):
        if comp.max_in is None:
            comp.ins.extend([None] * (port.idx + 1 - len(comp.ins)))
        else:
            raise KalebError(f'{comp.name} has no input {port.idx}')
    if comp.ins[port.idx] is not None and comp.ins[port.idx] is not src:
        raise KalebError(f'short circuit: {comp.name}.{comp.port_name(port.idx)} is already driven by '
                         f'{comp.ins[port.idx].name}; use a gate (Or / Sum) to combine signals')
    comp.ins[port.idx] = src
    comp._fed = True
    if cur is not None:
        for c in (src, comp):
            if c not in cur.comps:
                cur.add(c)


# ----------------------------------------------------------------- install
def install(interp):
    global INTERP
    INTERP = interp
    interp.circuits = []

    def mk(kind):
        def ctor(*args):
            if not BUILD_STACK:
                raise KalebError(f'{kind}(...) must be placed inside a circuit {{ ... }} block')
            c = Comp(kind, args)
            BUILD_STACK[-1].add(c)
            return c
        return Builtin(kind, ctor)

    for k in SPEC:
        interp.register(k, mk(k))
    for alias, real in (('Led', 'Lamp'), ('LED', 'Lamp'), ('Bulb', 'Lamp'), ('Source', 'Battery'),
                        ('Wire', 'Probe'), ('Gnd', 'Ground')):
        interp.register(alias, mk(real))

    def at(t, target, v):
        if not BUILD_STACK:
            raise KalebError('at(...) belongs inside a circuit block')
        BUILD_STACK[-1].at(t, target, v)

    interp.register('at', Builtin('at', at))
    interp.register('HIGH', HIGH)
    interp.register('LOW', 0.0)
