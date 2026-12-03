"""Workshop: where Kaleb programs and circuits are made. One circuit model, two faces: text and diagram.
A circuit built with the designer is real Kaleb source; any circuit can be turned back into source; both run the same."""
import os
import re
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from kaleb import circuit as C
from ..host import Card, Chart, Table
from ..stream import home_dir
from .base import NativeApp

ARG = re.compile(r'\s*("(?:[^"\\]|\\.)*"|[^,]+)\s*(?:,|$)')


def parse_args(s):
    out = []
    for m in ARG.finditer(s or ''):
        a = m.group(1).strip()
        if not a:
            continue
        if a.startswith('"'):
            out.append(a)
        else:
            try:
                float(a)
            except ValueError:
                raise KalebError(f"argument '{a}': use numbers or \"text\"")
            out.append(a)
    return out


def lit(a):
    if isinstance(a, str):
        return '"' + a.replace('\\', '\\\\').replace('"', '\\"') + '"'
    return f'{a:g}' if isinstance(a, float) else str(a)


def circuit_source(c):
    """A live Circuit -> Kaleb source text (parts first, then wires, then stimuli)."""
    names = {id(k): f'p{i}' for i, k in enumerate(c.comps)}
    lines = [f'circuit {c.cname} {{']
    for k in c.comps:
        if k.kind == 'Fn':
            lines.append(f'  // {names[id(k)]}: a Fn part holds code and cannot be written as source')
            continue
        lines.append(f"  val {names[id(k)]} = {k.kind}({', '.join(lit(a) for a in k.args)})")
    for k in c.comps:
        al = C.SPEC[k.kind][1]
        for i, s in enumerate(k.ins):
            if s is None or id(s) not in names:
                continue
            port = f'.{al[i]}' if i < len(al) else ''
            lines.append(f'  {names[id(s)]} --> {names[id(k)]}{port}')
    for t in sorted(c.stimuli):
        for k, v in c.stimuli[t]:
            if id(k) in names:
                lines.append(f'  at({t}, {names[id(k)]}, {v:g})')
    lines.append('}')
    return '\n'.join(lines)


class App(NativeApp):
    name = 'Workshop'
    summary = 'Make programs: a circuit designer (text and diagram are one model), debugger, oscilloscope, reusable components, workspaces and docs.'
    capabilities = ['editor', 'circuit designer', 'debug', 'oscilloscope', 'components', 'workspace', 'docs', 'kaleb', 'visual programming', 'source']
    permissions = ['stream.read', 'files']

    # ---- lookup ----
    def circ(self, name):
        cs = [c for c in self.session.interp.circuits if c.cname.lower() == str(name).lower()]
        if not cs:
            raise KalebError(f"no circuit called '{name}'. See:  circuits")
        return cs[-1]

    def source(self, name):
        return Card(f'{name} as Kaleb source', circuit_source(self.circ(name)))

    # ---- designer (the diagram face) ----
    def D(self):
        return self.load_state({}).get('design')

    def saveD(self, d):
        st = self.load_state({})
        st['design'] = d
        self.save_state(st)

    def need(self):
        d = self.D()
        if not d:
            raise KalebError('no design open. Start one:  design Blinker')
        return d

    def design_start(self, name):
        name = re.sub(r'[^A-Za-z0-9_]', '', str(name))
        if not name or not name[0].isalpha():
            raise KalebError('a circuit name starts with a letter')
        d = {'name': name[0].upper() + name[1:], 'parts': [], 'wires': [], 'stim': [], 'n': 0}
        src = [c for c in self.session.interp.circuits if c.cname.lower() == name.lower()]
        if src:                                        # edit an existing circuit: import it into the model
            c = src[-1]
            d['name'] = c.cname
            ids = {id(k): f'p{i}' for i, k in enumerate(c.comps)}
            d['n'] = len(c.comps)
            d['parts'] = [{'id': ids[id(k)], 'kind': k.kind, 'args': [lit(a) for a in k.args]} for k in c.comps if k.kind != 'Fn']
            for k in c.comps:
                al = C.SPEC[k.kind][1]
                for i, s in enumerate(k.ins):
                    if s is not None and id(s) in ids and k.kind != 'Fn':
                        d['wires'].append([ids[id(s)], ids[id(k)], al[i] if i < len(al) else ''])
            d['stim'] = [[t, ids[id(k)], v] for t in sorted(c.stimuli) for k, v in c.stimuli[t] if id(k) in ids]
        self.saveD(d)
        self.publish('design', f"{d['name']}: {len(d['parts'])} parts", name=d['name'])
        return [Card(f"Designing {d['name']}", ('Imported ' + str(len(d['parts'])) + ' parts. ' if src else 'Empty design. ') +
                     'add Battery(5) as b  ·  add Lamp("light") as l  ·  wire b to l  ·  design show  ·  design save')] + self.show_design(d)

    def add(self, spec):
        d = self.need()
        m = re.fullmatch(r'\s*([A-Z][A-Za-z]*)\s*(?:\((.*)\))?\s*(?:as\s+([A-Za-z_]\w*))?\s*', str(spec))
        if not m or m.group(1) not in C.SPEC or m.group(1) == 'Fn':
            raise KalebError('add <Part>(args) [as name]. Parts: ' + ', '.join(k for k in C.SPEC if k != 'Fn'))
        pid = m.group(3) or f"p{d['n']}"
        if any(p['id'] == pid for p in d['parts']):
            raise KalebError(f"'{pid}' is already used")
        d['n'] += 1
        d['parts'].append({'id': pid, 'kind': m.group(1), 'args': parse_args(m.group(2))})
        self.saveD(d)
        return f'Added {m.group(1)} as {pid}.'

    def wire(self, a, b):
        d = self.need()
        ids = {p['id']: p for p in d['parts']}
        src = str(a).strip()
        dst, _, port = str(b).strip().partition('.')
        if src not in ids or dst not in ids:
            raise KalebError('both ends must be parts you added: ' + ', '.join(ids))
        al = C.SPEC[ids[dst]['kind']][1]
        if port and port not in al:
            raise KalebError(f"{ids[dst]['kind']} has no port '{port}' (ports: {', '.join(al) or 'none'})")
        taken = [w for w in d['wires'] if w[1] == dst]
        mx = C.SPEC[ids[dst]['kind']][0]
        if mx is not None and len(taken) >= mx and not port:
            raise KalebError(f'{dst} has no free input')
        if port and any(w[1] == dst and w[2] == port for w in d['wires']):
            raise KalebError(f'{dst}.{port} is already wired')
        d['wires'].append([src, dst, port])
        self.saveD(d)
        return f"Wired {src} → {dst}{'.' + port if port else ''}."

    def remove(self, what):
        d = self.need()
        w = str(what).strip()
        d['parts'] = [p for p in d['parts'] if p['id'] != w]
        d['wires'] = [x for x in d['wires'] if w not in (x[0], x[1])]
        d['stim'] = [s for s in d['stim'] if s[1] != w]
        self.saveD(d)
        return f'Removed {w} and its wires.'

    def stim(self, t, who, v):
        d = self.need()
        if not any(p['id'] == who for p in d['parts']):
            raise KalebError(f"no part '{who}'")
        d['stim'].append([int(t), who, float(v)])
        self.saveD(d)
        return f'At tick {t}, {who} becomes {v} V.'

    def design_source(self, d=None):
        d = d or self.need()
        L = [f"circuit {d['name']} {{"]
        for p in d['parts']:
            L.append(f"  val {p['id']} = {p['kind']}({', '.join(p['args'])})")
        for s, t, port in d['wires']:
            L.append(f"  {s} --> {t}{'.' + port if port else ''}")
        for t, who, v in d['stim']:
            L.append(f'  at({t}, {who}, {v:g})')
        L.append('}')
        return '\n'.join(L)

    def show_design(self, d=None):
        d = d or self.need()
        src = self.design_source(d)
        res = self.session.apps['oracle'].simulate_source(src) if 'oracle' in self.session.apps else []
        out = [Card(f"{d['name']}  ·  {len(d['parts'])} parts, {len(d['wires'])} wires", src)]
        try:
            c = self.preview(src)
            out.insert(0, c.diagram())
        except KalebError as e:
            out.append(Card('Does not run yet', str(e)))
        return out

    def preview(self, src, ticks=30):
        """Build the circuit from source in a scratch interpreter and run it (no effect on your machine)."""
        sess = self.session
        before = len(sess.interp.circuits)
        sess.interp.run(src) if hasattr(sess.interp, 'run') else sess.interp.eval(src)
        new = sess.interp.circuits[before:]
        if not new:
            raise KalebError('the design defines no circuit')
        c = new[-1]
        c.set_live(False)
        c.reset().run(ticks)
        del sess.interp.circuits[before:]
        return c

    def design_save(self, name=None):
        self.require('files')
        d = self.need()
        pname = str(name or d['name'])
        p = self.session.program_path(pname)
        with open(p, 'w') as f:
            f.write(f"// {pname}.kb - made in the Workshop designer\n" + self.design_source(d) + '\n')
        self.publish('saved', f"{pname}.kb", program=pname)
        return Card('Saved', f'{p}\nRun it:  run {pname}     Edit it as text:  edit {pname}')

    # ---- debugger ----
    def debug(self, name, at=None, until=None):
        c = self.circ(name)
        c.set_live(False)
        if not c.trace:
            c.reset().run(40)
        n = len(c.trace)
        if until:
            m = re.fullmatch(r'(\S+)\s+(high|low)', str(until).strip())
            if not m:
                raise KalebError('until <part> high|low')
            idx = [i for i, k in enumerate(c.comps) if k.name.lower() == m.group(1).lower()]
            if not idx:
                raise KalebError(f"no part '{m.group(1)}': " + ', '.join(k.name for k in c.comps))
            want = m.group(2) == 'high'
            at = next((t for t, fr in enumerate(c.trace) if C.hi(fr[idx[0]]) == want), None)
            if at is None:
                return Card('Never', f"{m.group(1)} never goes {m.group(2)} in {n} ticks.")
        t = max(0, min(int(at if at is not None else 0), n - 1))
        d = c.diagram()
        d['frames'] = d['frames'][:t + 1]
        d['live'] = False
        rows = [[k.name, k.kind, f'{c.trace[t][i]:g} V', 'HIGH' if C.hi(c.trace[t][i]) else 'low'] for i, k in enumerate(c.comps)]
        changed = [k.name for i, k in enumerate(c.comps) if t > 0 and c.trace[t][i] != c.trace[t - 1][i]]
        return [d, Card(f'{c.cname} at tick {t} of {n - 1}', ('changed this tick: ' + ', '.join(changed)) if changed else 'nothing changed this tick'),
                Table(['part', 'kind', 'volts', 'level'], rows),
                Card('Step', f'debug {name} at {min(t + 1, n - 1)}   ·   debug {name} until <part> high')]

    def scope(self, name):
        return self.session.apps['observatory'].circuit(name)

    # ---- components (reusable circuits) ----
    def cdir(self):
        d = os.path.join(home_dir(), 'components')
        os.makedirs(d, exist_ok=True)
        return d

    def comp_save(self, name):
        self.require('files')
        c = self.circ(name)
        p = os.path.join(self.cdir(), re.sub(r'[^A-Za-z0-9_]', '', c.cname) + '.kb')
        open(p, 'w').write(circuit_source(c) + '\n')
        self.publish('component-saved', c.cname, name=c.cname)
        return f'Saved {c.cname} as a reusable component.'

    def comp_list(self):
        fs = sorted(f[:-3] for f in os.listdir(self.cdir()) if f.endswith('.kb'))
        return Table(['component', 'use with'], [[f, f'component use {f}'] for f in fs]) if fs else Card('No components yet', 'Build a circuit, then:  component save <circuit>')

    def comp_use(self, name):
        p = os.path.join(self.cdir(), re.sub(r'[^A-Za-z0-9_]', '', str(name)) + '.kb')
        if not os.path.exists(p):
            raise KalebError(f"no component '{name}'. List them:  components")
        src = open(p).read()
        self.session.interp.run(src) if hasattr(self.session.interp, 'run') else self.session.interp.eval(src)
        self.stream.emit('circuit', src)
        return Card('Component added', f'{name} is now a circuit you can power:  power {name}')

    # ---- workspaces ----
    def workspaces(self):
        return self.load_state({}).get('ws', {})

    def ws_save(self, ws):
        st = self.load_state({})
        st['ws'] = ws
        self.save_state(st)

    def ws_add(self, name, prog):
        if prog not in self.session.list_programs():
            raise KalebError(f"no program '{prog}'. Programs: {', '.join(self.session.list_programs()) or 'none'}")
        ws = self.workspaces()
        ws.setdefault(str(name).lower(), [])
        if prog not in ws[str(name).lower()]:
            ws[str(name).lower()].append(prog)
        self.ws_save(ws)
        self.publish('workspace', f'{name} + {prog}', name=str(name))
        return f"'{prog}' is in workspace '{name}'."

    def ws_show(self, name=None):
        ws = self.workspaces()
        if name is None or str(name).lower() not in ws:
            return Table(['workspace', 'programs'], [[k, ', '.join(v)] for k, v in ws.items()]) if ws else Card('No workspaces', 'workspace add <name> <program>')
        return Table(['program', 'run'], [[p, f'run {p}'] for p in ws[str(name).lower()]])

    def ws_run(self, name):
        ws = self.workspaces().get(str(name).lower())
        if not ws:
            raise KalebError(f"no workspace '{name}'")
        out = []
        for p in ws:
            out.append(self.session.run_program(p))
        return Card(f'Ran {len(ws)} programs', ', '.join(ws))

    # ---- docs ----
    def doc_text(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for p in (os.path.join(here, '..', 'docs', 'LANGUAGE.md'), os.path.join(here, '..', '..', '..', 'docs', 'LANGUAGE.md'), '/usr/lib/kalebos/docs/LANGUAGE.md'):
            if os.path.exists(p):
                return open(p).read()
        raise KalebError('the language reference is not installed on this system')

    def docs(self, topic=None):
        t = self.doc_text()
        parts = re.split(r'^(#{1,3} .+)$', t, flags=re.M)
        secs = [(parts[i].lstrip('# ').strip(), parts[i + 1].strip()) for i in range(1, len(parts) - 1, 2)]
        if not topic:
            return Table(['section', 'open with'], [[h, f'docs {h.lower()[:24]}'] for h, _ in secs])
        q = str(topic).lower()
        hit = [(h, b) for h, b in secs if q in h.lower()] or [(h, b) for h, b in secs if q in b.lower()]
        if not hit:
            return Card('Nothing in the docs', f"No section mentions '{topic}'.")
        return [Card(h, b[:1400]) for h, b in hit[:3]]

    def overview(self):
        d = self.D()
        return [Card('Workshop', 'design <Name>    add / wire / design show / design save   (diagram ↔ source)\n'
                     'source <circuit>    debug <circuit> [at N | until part high]    scope <circuit>\n'
                     'components · component save/use · workspace add/run · docs <topic> · edit <program>'),
                Table(['programs', 'components', 'open design'], [[', '.join(self.session.list_programs()) or '-', ', '.join(f[:-3] for f in os.listdir(self.cdir()) if f.endswith('.kb')) or '-', d['name'] if d else '-']])]

    def api(self):
        return {'source': Builtin('source', lambda n: circuit_source(self.circ(n))), 'designSource': Prop(self.design_source),
                'debug': Builtin('debug', lambda n, t=0: self.debug(n, t)), 'docs': Builtin('docs', lambda t='': self.docs(t or None)),
                'components': Prop(self.comp_list)}

    def intents(self):
        return [
            (['workshop'], 'workshop - make programs', self.overview),
            (['design {name}'], 'design <Name> - open (or import) a circuit in the designer', self.design_start),
            (['add {spec}'], 'add Part(args) [as name] - to the open design', self.add),
            (['wire {a} to {b}'], 'wire <part> to <part>[.port]', self.wire),
            (['remove part {what}'], 'remove part <id>', self.remove),
            (['design stim {t} {who} {v}'], 'design stim <tick> <part> <volts>', self.stim),
            (['design show'], 'design show - diagram, source and a trial run', lambda: self.show_design()),
            (['design source'], 'design source - the Kaleb source of the design', lambda: Card('Source', self.design_source())),
            (['design save', 'design save {name}'], 'design save [name] - write it as a program', self.design_save),
            (['source {name}', 'show source {name}'], 'source <circuit> - any circuit as Kaleb source', self.source),
            (['debug {name} at {t}'], 'debug <circuit> at <tick>', lambda n, t: self.debug(n, t)),
            (['debug {name} until {cond}'], 'debug <circuit> until <part> high', lambda n, c: self.debug(n, None, c)),
            (['debug {name}'], 'debug <circuit> - step through ticks', self.debug),
            (['scope {name}', 'oscilloscope {name}'], 'scope <circuit> - signals over time', self.scope),
            (['components'], 'components - reusable circuits', self.comp_list),
            (['component save {name}'], 'component save <circuit>', self.comp_save),
            (['component use {name}'], 'component use <name>', self.comp_use),
            (['workspace add {name} {prog}'], 'workspace add <name> <program>', self.ws_add),
            (['workspace run {name}'], 'workspace run <name>', self.ws_run),
            (['workspace {name}', 'workspaces'], 'workspace <name> - programs in it', lambda n=None: self.ws_show(n)),
            (['docs {topic}', 'docs'], 'docs [topic] - the Kaleb language reference', lambda t=None: self.docs(t)),
        ]
