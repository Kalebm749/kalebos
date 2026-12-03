"""Oracle: scenario simulation. Try a change on an experimental branch of the Stream, simulate what Kaleb
programs would do, preview what automations would fire, compare branches, then promote or discard."""
import re

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, Bars
from .base import NativeApp
from .util import clock, ago


class App(NativeApp):
    name = 'Oracle'
    summary = 'Explore hypotheticals: experimental branches, simulations of Kaleb programs, automation previews, branch comparison, promote or discard.'
    capabilities = ['branch', 'simulate', 'what if', 'compare', 'experiment', 'preview', 'scenario', 'promote']
    permissions = ['stream.read', 'stream.write']

    # ---- branches as experiments ----
    def experiments(self):
        out = {}
        for e in self.stream.events:
            d = e.get('data') or {}
            if e['kind'] == 'event' and d.get('source') == 'oracle':
                if d.get('type') == 'experiment':
                    out[d['name']] = 'open'
                elif d.get('type') in ('promoted', 'discarded'):
                    out[d['name']] = d['type']
        return out

    def try_(self, name):
        name = re.sub(r'[^a-z0-9\-]', '', str(name).lower().replace(' ', '-'))
        if not name:
            raise KalebError('name the experiment')
        self.stream.fork(name)
        self.publish('experiment', f'experiment {name}', name=name, parent=self.stream.branches[name]['parent'])
        return Card('Experiment started', f"You are on '{name}'. Do anything: install, rewire, note. 'main' is untouched.\n"
                                          f"Then:  oracle compare main {name}   ·   oracle promote {name}   ·   oracle discard {name}")

    def back(self):
        b = self.stream.branches[self.stream.branch]['parent']
        if not b:
            return 'You are already on main.'
        self.stream.switch(b)
        return f"Back on '{b}'."

    # ---- derived state of a branch ----
    def facts(self, branch, cursor=None):
        evs = self.stream.visible(branch, cursor)
        void = self.stream.voided(evs)
        done = {e['ref'] for e in evs if e['kind'] == 'done'}
        from ..pkgs import state_from
        pk = state_from([e for e in evs if e['kind'] == 'pkg'])
        circ = {}
        for e in evs:
            if e['kind'] == 'circuit' and e['id'] not in void:
                m = re.match(r'(?:circuit|component)\s+(\w+)', e['text'])
                if m:
                    circ[m.group(1)] = e['text']
        return {'notes': [e['text'] for e in evs if e['kind'] == 'note' and e['id'] not in void],
                'tasks': [e['text'] for e in evs if e['kind'] == 'task' and e['id'] not in void and e['id'] not in done],
                'packages': sorted(pk), 'circuits': circ, 'events': len(evs)}

    def simulate_source(self, src, ticks=None):
        """Run Kaleb source in a sandbox with no machine access; report what each circuit does."""
        from kaleb.interp import Interpreter
        from kaleb import circuit as C
        keep = C.INTERP
        try:
            it = Interpreter(out=lambda s: None)
            it.run(src)
            out = []
            for c in it.circuits:
                c.power(ticks) if ticks else c.power()
                out.append({'name': c.cname, 'parts': len(c.comps), 'ticks': c.tick_n, 'events': list(c.events),
                            'acts': [x for x in c.events if any(k.kind == 'Act' and k.name == x[1] for k in c.comps)],
                            'outputs': {k.name: k.out for k in c.comps if k.kind in ('Lamp', 'Out', 'Probe', 'Act')}})
            return out
        finally:
            C.INTERP = keep

    def cost(self, branch):
        """A resource estimate with its basis stated: packages (installed size, if known) and circuit work."""
        f = self.facts(branch)
        size = 0
        known = 0
        from ..host import run_args
        for p in f['packages']:
            code, out = run_args(['dpkg-query', '-W', '-f=${Installed-Size}', p], 5)
            if code == 0 and out.strip().isdigit():
                size += int(out)
                known += 1
        work = 0
        for src in f['circuits'].values():
            try:
                for c in self.simulate_source(src):
                    work += c['parts'] * c['ticks']
            except Exception:
                pass
        return {'disk_kb': size, 'pkgs_sized': known, 'pkgs': len(f['packages']), 'circuit_work': work}

    def compare(self, a, b):
        for x in (a, b):
            if x not in self.stream.branches:
                raise KalebError(f"no branch '{x}'. Say  branches")
        fa, fb = self.facts(a), self.facts(b)
        rows = []
        for key in ('notes', 'tasks', 'packages'):
            sa, sb = set(fa[key]), set(fb[key])
            rows += [[key, '+' + b, x[:50]] for x in sorted(sb - sa)] + [[key, '+' + a, x[:50]] for x in sorted(sa - sb)]
        ca, cb = set(fa['circuits']), set(fb['circuits'])
        rows += [['circuits', '+' + b, x] for x in sorted(cb - ca)] + [['circuits', '+' + a, x] for x in sorted(ca - cb)]
        rows += [['circuits', 'changed', x] for x in sorted(ca & cb) if fa['circuits'][x] != fb['circuits'][x]]
        ka, kb = self.cost(a), self.cost(b)
        mx = max(ka['disk_kb'], kb['disk_kb'], 1)
        mw = max(ka['circuit_work'], kb['circuit_work'], 1)
        bars = Bars([(f'disk {a}', ka['disk_kb'] / mx, f"{ka['disk_kb'] // 1024} MB ({ka['pkgs_sized']}/{ka['pkgs']} pkgs sized)"),
                     (f'disk {b}', kb['disk_kb'] / mx, f"{kb['disk_kb'] // 1024} MB ({kb['pkgs_sized']}/{kb['pkgs']} pkgs sized)"),
                     (f'sim {a}', ka['circuit_work'] / mw, f"{ka['circuit_work']} part-ticks"),
                     (f'sim {b}', kb['circuit_work'] / mw, f"{kb['circuit_work']} part-ticks")])
        self.publish('compared', f'{a} vs {b}', a=a, b=b)
        head = Card(f'{a}  vs  {b}', 'Resource figures are estimates from installed package sizes and simulated circuit work; nothing is measured live.')
        return [head, Table(['what', 'only in', 'item'], rows) if rows else Card('Identical', 'Same notes, tasks, software and circuits.'), bars]

    def preview(self, name):
        """What would this circuit do to the machine? Drive each Sense part low and high and list the Act parts that fire."""
        from kaleb import circuit as C
        c = self.session.interp.globals.vars.get(name)
        if c is None or not hasattr(c, 'comps'):
            raise KalebError(f"no circuit '{name}'")
        senses = [k for k in c.comps if k.kind == 'Sense']
        acts = [k for k in c.comps if k.kind == 'Act']
        if not acts:
            return Card('No consequences', f'{name} has no Act parts: it cannot change the machine.')
        rows = []
        saved_live = c.live_on
        c.set_live(False)
        try:
            for s in (senses or [None]):
                for v in (0.0, 5.0):
                    c.reset()
                    if s is not None:
                        c.at(0, s, v)
                    c.run(8)
                    fired = [f'{n} {w}' for t, n, w in c.events if any(a.name == n for a in acts)]
                    rows.append([(s.args[0] if s is not None and s.args else 'no sensor') + ' = ' + ('HIGH' if v else 'LOW'),
                                 ', '.join(fired) or 'nothing'])
        finally:
            c.reset()
            c.set_live(saved_live)
        return [Card(f'If {name} went live', 'Simulated with sensors forced; nothing was touched.'), Table(['sensor reads', 'actions that fire'], rows)]

    def simulate(self, what):
        from ..runtime import KalebError as _E
        import os
        what = str(what)
        src = None
        for e in reversed(self.stream.visible()):           # a circuit you wired: its source is on the Stream
            if e['kind'] == 'circuit' and re.match(r'(?:circuit|component)\s+' + re.escape(what) + r'\b', e['text']):
                src = e['text']
                break
        if src is None:
            try:
                p = self.session.program_path(what)
                src = open(p).read() if os.path.exists(p) else None
            except KalebError:
                src = None
        res = self.simulate_source(src if src is not None else what)
        if not res:
            return Card('Nothing to simulate', 'The program defines no circuits.')
        rows = [[r['name'], str(r['parts']), str(r['ticks']), ', '.join(f'{k}={v:g}' for k, v in r['outputs'].items())[:50],
                 ', '.join(f'{n} {w}' for t, n, w in r['acts']) or '-'] for r in res]
        self.publish('simulated', f'{what}', circuits=len(res))
        return Table(['circuit', 'parts', 'ticks', 'final outputs', 'would act'], rows)

    def promote(self, name):
        """Make an experiment the real thing: replay its own events onto its parent branch (new events, same content)."""
        if self.experiments().get(name) != 'open':
            raise KalebError(f"'{name}' is not an open experiment")
        parent = self.stream.branches[name]['parent']
        own = [e for e in self.stream.events if e['branch'] == name and e['kind'] in ('note', 'task', 'circuit', 'pkg', 'done', 'void', 'project')]
        self.stream.switch(parent)
        idmap, n = {}, 0
        for e in sorted(own, key=lambda e: e['ts']):
            ref = idmap.get(e.get('ref'), e.get('ref')) if e['kind'] in ('done', 'void') else e.get('ref')
            new = self.stream.emit(e['kind'], e['text'], ref=ref, data=dict(e.get('data') or {}, promoted_from=name)
                                   if e.get('data') is not None or True else None, force=True)
            if new and e['id'] > 0:
                idmap[e['id']] = new['id']
            n += 1
        self.publish('promoted', f'{name} → {parent}', name=name, parent=parent, events=n)
        return Card('Promoted', f"{n} events from '{name}' now live on '{parent}'. You are on '{parent}'.")

    def discard(self, name):
        if self.experiments().get(name) != 'open':
            raise KalebError(f"'{name}' is not an open experiment")
        if self.stream.branch == name:
            self.stream.switch(self.stream.branches[name]['parent'] or 'main')
        self.publish('discarded', name, name=name)
        return Card('Discarded', f"'{name}' is set aside. Its history is kept in the Stream (it just stops being an open experiment).")

    def list_(self):
        ex = self.experiments()
        rows = [[('*' if b == self.stream.branch else ''), b, self.stream.branches[b]['parent'] or '-', ex.get(b, 'branch')]
                for b in self.stream.branches]
        return Table(['', 'timeline', 'forked from', 'status'], rows)

    def api(self):
        return {'try': Builtin('try', self.try_), 'back': Builtin('back', self.back), 'branches': Prop(lambda: list(self.stream.branches)),
                'compare': Builtin('compare', self.compare), 'preview': Builtin('preview', self.preview),
                'simulate': Builtin('simulate', self.simulate), 'promote': Builtin('promote', self.promote),
                'discard': Builtin('discard', self.discard),
                'facts': Builtin('facts', lambda b: {k: (v if not isinstance(v, dict) else list(v)) for k, v in self.facts(b).items()})}

    def intents(self):
        return [
            (['oracle try {name}', 'what if {name}', 'experiment {name}'], 'oracle try <name> - start an experimental branch', self.try_),
            (['oracle back'], 'oracle back - return to the parent timeline', self.back),
            (['oracle', 'oracle list', 'experiments'], 'oracle - timelines and experiments', self.list_),
            (['oracle compare {a} {b}'], 'oracle compare <a> <b> - what differs, with resource estimates', self.compare),
            (['oracle preview {name}', 'what would {name} do'], 'oracle preview <circuit> - consequences of going live', self.preview),
            (['oracle simulate {what}'], 'oracle simulate <program|code> - run it in a sandbox', self.simulate),
            (['oracle promote {name}'], 'oracle promote <name> - keep an experiment', self.promote),
            (['oracle discard {name}'], 'oracle discard <name> - drop an experiment', self.discard),
        ]
