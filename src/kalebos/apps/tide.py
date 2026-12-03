"""Tide: the timeline as something you can work with. Zoom into a window, select a span, compare two branches or two
moments side by side, see a diff, and rebuild a whole workspace from the events of an earlier time (as a new branch)."""
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Chart, Table, parse_when
from .base import NativeApp
from .util import clock, brief, ago


class App(NativeApp):
    name = 'Tide'
    summary = 'The timeline: zoom, select, compare branches or moments side by side, diff, and restore a past workspace as a branch.'
    capabilities = ['timeline', 'history', 'branch', 'rewind', 'compare', 'diff', 'zoom', 'select', 'workspace', 'time travel']
    permissions = ['stream.read', 'stream.write']

    def when(self, text):
        t = parse_when(str(text))
        if t is None:
            raise KalebError(f"I couldn't read '{text}' as a time. Try: 2 hours ago, yesterday, 14:30")
        return t

    def oracle(self):
        return self.session.apps['oracle']

    # ---- zoom ----
    def density(self, t0, t1, buckets=36, branch=None):
        evs = [e for e in self.stream.visible(branch, None) if e['id'] > 0 and e['kind'] not in ('void',)]
        span = max(t1 - t0, 1)
        out = [0] * buckets
        for e in evs:
            if t0 <= e['ts'] < t1:
                out[min(buckets - 1, int((e['ts'] - t0) / span * buckets))] += 1
        return out

    def overview(self):
        now = time.time()
        pts = self.density(now - 86400, now)
        rows = [[('* ' if b == self.stream.branch else '  ') + b, self.stream.branches[b]['parent'] or '-',
                 clock(self.stream.branches[b]['fork_ts'], True) if self.stream.branches[b]['fork_ts'] else '-'] for b in self.stream.branches]
        return [Chart('Timeline: the last 24 hours', [('events', pts)], '', ['-24h', 'now'], style='bar', note=f'{sum(pts)} events  ·  zoom:  tide zoom 2 hours ago to now'),
                Table(['branch', 'forked from', 'at'], rows)]

    def zoom(self, a, b):
        t0, t1 = self.when(a), self.when(b) if str(b).strip().lower() != 'now' else time.time()
        if t1 <= t0:
            raise KalebError('the end must be after the start')
        pts = self.density(t0, t1)
        return Chart(f'{clock(t0, True)} → {clock(t1, True)}', [('events', pts)], '', [clock(t0), clock(t1)], style='bar',
                     note=f'{sum(pts)} events  ·  each bar = {max(1, int((t1 - t0) / 36 / 60))} min  ·  select this span:  tide select {a} to {b}')

    # ---- select ----
    def select(self, a, b):
        t0, t1 = self.when(a), self.when(b) if str(b).strip().lower() != 'now' else time.time()
        st = self.load_state({})
        st['sel'] = [t0, t1]
        self.save_state(st)
        return self.selection()

    def selection(self):
        sel = self.load_state({}).get('sel')
        if not sel:
            return Card('No selection', 'tide select <from> to <to>')
        evs = [e for e in self.stream.visible() if e['id'] > 0 and sel[0] <= e['ts'] <= sel[1] and e['kind'] not in ('void', 'said', 'result')]
        rows = [[clock(e['ts'], True), brief(e, 60)] for e in evs[-25:]]
        return [Card(f'Selected: {clock(sel[0], True)} → {clock(sel[1], True)}', f'{len(evs)} events.  Branch from its start:  tide restore {clock(sel[0])} as <name>'),
                Table(['when', 'event'], rows) if rows else Card('Empty', 'Nothing happened in that span.')]

    # ---- compare / diff ----
    def side(self, a, b):
        o = self.oracle()
        fa, fb = self.facts_of(a), self.facts_of(b)
        n = max(len(fa['notes']), len(fb['notes']), len(fa['tasks']), len(fb['tasks']), 1)
        rows = []
        for key in ('notes', 'tasks'):
            for i in range(max(len(fa[key]), len(fb[key]))):
                rows.append([key if i == 0 else '', fa[key][i][:34] if i < len(fa[key]) else '', fb[key][i][:34] if i < len(fb[key]) else ''])
        rows.append(['packages', ', '.join(fa['packages'])[:34], ', '.join(fb['packages'])[:34]])
        rows.append(['circuits', ', '.join(fa['circuits'])[:34], ', '.join(fb['circuits'])[:34]])
        rows.append(['events', str(fa['events']), str(fb['events'])])
        return Table(['', str(a), str(b)], rows)

    def facts_of(self, x):
        o = self.oracle()
        x = str(x)
        if x in self.stream.branches:
            return o.facts(x)
        return o.facts(self.stream.branch, self.when(x))

    def diff(self, a, b):
        fa, fb = self.facts_of(a), self.facts_of(b)
        rows = []
        for key in ('notes', 'tasks', 'packages'):
            sa, sb = set(fa[key]), set(fb[key])
            rows += [['+', key, x[:60]] for x in sorted(sb - sa)] + [['−', key, x[:60]] for x in sorted(sa - sb)]
        ca, cb = set(fa['circuits']), set(fb['circuits'])
        rows += [['+', 'circuit', x] for x in sorted(cb - ca)] + [['−', 'circuit', x] for x in sorted(ca - cb)]
        rows += [['~', 'circuit', x] for x in sorted(ca & cb) if fa['circuits'][x] != fb['circuits'][x]]
        self.publish('diff', f'{a} → {b}', changes=len(rows))
        return [Card(f'Changes from {a} to {b}', f'{len(rows)} differences'), Table(['', 'what', 'item'], rows)] if rows else Card('No difference', f'{a} and {b} have the same notes, tasks, software and circuits.')

    # ---- temporal workspaces ----
    def workspace_at(self, when):
        ts = self.when(when)
        f = self.oracle().facts(self.stream.branch, ts)
        rows = [['notes', len(f['notes']), '; '.join(x[:30] for x in f['notes'][-3:])], ['open tasks', len(f['tasks']), '; '.join(x[:30] for x in f['tasks'][-3:])],
                ['packages', len(f['packages']), ', '.join(f['packages'][:6])], ['circuits', len(f['circuits']), ', '.join(f['circuits'])[:50]]]
        return [Card(f'Your workspace at {clock(ts, True)}', f"Rebuilt from {f['events']} events. Make it live as its own branch:  tide restore {when} as <name>"),
                Table(['', 'count', 'includes'], rows)]

    def restore(self, when, name):
        ts = self.when(when)
        name = str(name).lower().replace(' ', '-')
        self.stream.rewind_to(ts)
        try:
            self.stream.fork(name)
        except ValueError as e:
            self.stream.now()
            raise KalebError(str(e))
        self.publish('restored', f'{name} from {clock(ts, True)}', branch=name)
        return Card('Workspace restored', f"You are on '{name}', exactly as things stood at {clock(ts, True)}. 'main' is untouched; say  switch main  to go back.")

    def api(self):
        return {'branch': Builtin('branch', lambda n: self.stream.fork(str(n))), 'switch': Builtin('switch', lambda n: self.stream.switch(str(n))),
                'branches': Prop(lambda: list(self.stream.branches)), 'rewind': Builtin('rewind', lambda w: self.stream.rewind_to(self.when(w))),
                'now': Builtin('now', lambda: self.stream.now()), 'compare': Builtin('compare', lambda a, b: self.side(a, b)),
                'diff': Builtin('diff', lambda a, b: self.diff(a, b)), 'workspaceAt': Builtin('workspaceAt', lambda w: self.workspace_at(w)),
                'restore': Builtin('restore', lambda w, n: self.restore(w, n))}

    def intents(self):
        return [
            (['tide'], 'tide - the timeline: density, branches', self.overview),
            (['tide zoom {a} to {b}'], 'tide zoom <from> to <to> - look closer', self.zoom),
            (['tide select {a} to {b}'], 'tide select <from> to <to> - pick a span of time', self.select),
            (['tide selection'], 'tide selection - what is in the selected span', self.selection),
            (['tide compare {a} and {b}'], 'tide compare <branch|time> and <branch|time> - side by side', self.side),
            (['tide diff {a} and {b}'], 'tide diff <branch|time> and <branch|time> - what changed', self.diff),
            (['tide workspace {when}'], 'tide workspace <time> - what your workspace looked like then', self.workspace_at),
            (['tide restore {when} as {name}'], 'tide restore <time> as <name> - that moment as a new branch', self.restore),
        ]
