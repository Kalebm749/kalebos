"""Archives: knowledge environment. Search, relate, browse and reconstruct the Stream, with provenance.
Everything here is a derived view: the log is never changed."""
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, Bars, parse_when
from ..index import day_histogram
from .base import NativeApp
from .util import clock, ago, brief, emap, window, day_start

NOISE = ('result', 'void', 'branch', 'switch', 'rewind')


class App(NativeApp):
    name = 'Archives'
    summary = 'Search everything that ever happened, discover how events relate, reconstruct past work, compare moments.'
    capabilities = ['search', 'history', 'semantic', 'provenance', 'reconstruct', 'compare', 'projects', 'find']
    permissions = ['stream.read']

    def search(self, q, limit=15):
        last_said = max([e['id'] for e in self.stream.visible() if e['kind'] == 'said'] or [0], key=lambda i: (self.stream.events and 0))
        hits = [(s, e) for s, e in self.session.index.search(q, limit + 2) if not (e['kind'] == 'said' and e['text'].lower().startswith(('recall', 'archives search', 'search everything')))][:limit]
        if not hits:
            return Card('Nothing found', f"No event matches '{q}'. (Searched {len(self.session.index.docs)} events.)")
        rows = [[f"#{e['id']}", clock(e['ts'], True), brief(e, 60), str(s)] for s, e in hits]
        return Table(['id', 'when', 'what', 'score'], rows)

    def related(self, i):
        i = int(str(i).replace('#', ''))
        rel = self.session.index.related(i, 8)
        if not rel:
            return Card('Nothing related', 'No other event shares enough with it.')
        return Table(['event', 'when', 'why related'], [[f"#{e['id']} {brief(e, 40)}", clock(e['ts'], True), '; '.join(w)] for s, e, w in rel])

    def provenance(self, i):
        """Where did this come from? The event, the branch it lives on, what it refers to, who said it."""
        i = int(str(i).replace('#', ''))
        evs = self.stream.visible()
        by = {e['id']: e for e in evs}
        e = by.get(i)
        if e is None:
            raise KalebError('no such event')
        lines = [f"event #{i}  kind={e['kind']}  branch={e['branch']}  at {clock(e['ts'], True)}"]
        if e.get('ref') in by:
            lines.append(f"refers to #{e['ref']}: {brief(by[e['ref']], 60)}")
        said = [x for x in evs if x['kind'] == 'said' and x['ts'] <= e['ts'] and e['ts'] - x['ts'] < 60]
        if said and e['kind'] != 'said':
            lines.append(f"caused by you saying: \"{said[-1]['text']}\" ({ago(said[-1]['ts'])})")
        d = e.get('data') or {}
        if e['kind'] == 'event':
            lines.append(f"published by {d.get('source')} ({d.get('type')})")
        voided = [x for x in evs if x['kind'] == 'void' and x.get('ref') == i]
        if voided:
            lines.append('voided later at ' + clock(voided[-1]['ts'], True) + ' (history keeps it)')
        return Card(f'Provenance of #{i}', '\n'.join(lines))

    def browse(self, days=14):
        h = day_histogram(self.stream, int(days))
        today = day_start(time.time())
        rows = [(time.strftime('%a %d', time.localtime(today - (len(h) - 1 - i) * 86400)), n / (max(h) or 1), str(n)) for i, n in enumerate(h)]
        return Bars(rows)

    def reconstruct(self, when='yesterday'):
        w = window(when, parse_when)
        if not w:
            raise KalebError("say a period: yesterday, today, last 3 hours")
        a, b = w
        evs = [e for e in self.stream.visible() if a <= e['ts'] <= b and e['kind'] not in NOISE]
        if not evs:
            return Card('Nothing recorded', 'The Stream has no activity in that window.')
        said = [e['text'] for e in evs if e['kind'] == 'said']
        kinds = {}
        for e in evs:
            k = brief(e).split(':')[0]
            kinds[k] = kinds.get(k, 0) + 1
        projects = []
        from ..index import projects as pv
        ids = {e['id'] for e in evs}
        for n, p in pv(self.stream).items():
            hit = ids & set(p['events'])
            if hit:
                projects.append(f'{n} ({len(hit)} events)')
        body = [f"{clock(a, True)} → {clock(b, True)}   {len(evs)} events", '',
                'what you said:' if said else '', *[f'  › {s}' for s in said[:12]], '',
                'by kind: ' + ', '.join(f'{k} {n}' for k, n in sorted(kinds.items(), key=lambda x: -x[1])[:8]),
                'projects touched: ' + (', '.join(projects) or 'none')]
        self.publish('reconstructed', f'{when}', window=str(when), events=len(evs))
        return Card(f'Reconstruction: {when}', '\n'.join(x for x in body if x is not None))

    def state_at(self, ts):
        evs = [e for e in self.stream.visible() if e['ts'] <= ts]
        void = self.stream.voided(evs)
        done = {e['ref'] for e in evs if e['kind'] == 'done'}
        notes = {e['id']: e['text'] for e in evs if e['kind'] == 'note' and e['id'] not in void}
        tasks = {e['id']: e['text'] for e in evs if e['kind'] == 'task' and e['id'] not in void and e['id'] not in done}
        circ = [e['text'].split('{')[0].replace('circuit', '').replace('component', '').strip() for e in evs
                if e['kind'] == 'circuit' and e['id'] not in void]
        from ..pkgs import state_from
        pk = state_from([e for e in evs if e['kind'] == 'pkg'])
        return {'notes': notes, 'open tasks': tasks, 'circuits': {c: c for c in circ}, 'packages': {p: p for p in pk}}

    def compare(self, t1, t2='now'):
        a = parse_when(str(t1))
        b = parse_when(str(t2))
        if a is None or b is None:
            raise KalebError("say two moments like: compare yesterday with now / compare 2 hours ago with 10 minutes ago")
        sa, sb = self.state_at(a), self.state_at(b)
        rows = []
        for cat in sa:
            added = sorted(set(sb[cat].values()) - set(sa[cat].values()))
            gone = sorted(set(sa[cat].values()) - set(sb[cat].values()))
            for x in added:
                rows.append([cat, '+', str(x)[:60]])
            for x in gone:
                rows.append([cat, '−', str(x)[:60]])
        head = f"{clock(a, True)}  vs  {clock(b, True)}"
        return [Card('Difference between two moments', head), Table(['what', '', 'item'], rows)] if rows else Card('No difference', head + '\nNotes, tasks, circuits and software are identical.')

    def cluster(self):
        """Suggest projects: groups of events that share rare terms. Suggestions only; you decide."""
        idx = self.session.index
        idx.refresh()
        seeds = [e for e in idx.docs.values() if e['kind'] in ('note', 'task')]
        used, groups = set(), []
        for e in seeds:
            if e['id'] in used:
                continue
            rel = [r for r in idx.related(e['id'], 5) if r[0] > 2.5 and r[1]['kind'] in ('note', 'task')]
            if rel:
                ids = [e['id']] + [r[1]['id'] for r in rel]
                used |= set(ids)
                groups.append(ids)
        if not groups:
            return Card('No clusters yet', 'Not enough related notes and tasks to suggest a project.')
        rows = [[', '.join(f'#{i}' for i in g), 'add ' + ' '.join(f'#{i}' for i in g) + ' to project <name>'] for g in groups[:8]]
        return Table(['related events', 'group them with'], rows)

    def graph(self, q=None):
        """A map of your notes, tasks and projects, joined by what they share. Click a node to see what relates to it."""
        from ..host import Graph
        idx = self.session.index
        idx.refresh()
        kinds = ('note', 'task', 'project')
        if q:
            evs = [e for s, e in idx.search(q, 20) if e['kind'] in kinds + ('done',)]
        else:
            evs = [e for e in self.stream.visible() if e['kind'] in kinds and e['id'] > 0][-24:]
        ids = {e['id'] for e in evs}
        if len(ids) < 2:
            return Card('Not enough to map', 'The map needs a few notes or tasks. Add some:  note ...   todo ...')
        edges, seen = [], set()
        for e in evs:
            for sc, o, why in idx.related(e['id'], 4):
                if o['id'] in ids and sc > 2.0 and (min(e['id'], o['id']), max(e['id'], o['id'])) not in seen:
                    seen.add((min(e['id'], o['id']), max(e['id'], o['id'])))
                    edges.append((e['id'], o['id']))
        nodes = [{'id': e['id'], 'label': (e['text'] or '')[:22], 'kind': e['kind'], 'action': f"related #{e['id']}"} for e in evs]
        self.publish('mapped', f'{len(nodes)} nodes, {len(edges)} links', nodes=len(nodes))
        return Graph('Your map', nodes, edges, note=f'{len(nodes)} items, {len(edges)} connections. Click any item to see what relates to it.')

    def api(self):
        return {'search': Builtin('search', lambda q: [emap(e) for s, e in self.session.index.search(str(q), 30)]),
                'related': Builtin('related', lambda i: [emap(e) for s, e, w in self.session.index.related(int(i), 8)]),
                'reconstruct': Builtin('reconstruct', lambda w='yesterday': self.reconstruct(w)),
                'compare': Builtin('compare', lambda a, b='now': self.compare(a, b)),
                'provenance': Builtin('provenance', lambda i: self.provenance(i)),
                'days': Builtin('days', lambda n=14: day_histogram(self.stream, int(n)))}

    def intents(self):
        return [
            (['archives search {q}', 'recall {q}', 'search everything {q}'], 'recall <words> - semantic search of everything that happened', self.search),
            (['related {i}', 'what relates to {i}'], 'related #5 - events connected to one', self.related),
            (['where from {i}', 'provenance {i}', 'why {i}'], 'where from #5 - the source of an event', self.provenance),
            (['browse time', 'activity', 'activity {n} days'], 'activity - how busy each day was', lambda n=None: self.browse(int(n) if n else 14)),
            (['reconstruct {when}', 'what was i doing {when}'], 'reconstruct <yesterday|today|last 3 hours> - rebuild past work', self.reconstruct),
            (['compare {a} with {b}', 'diff {a} and {b}'], 'compare <time> with <time> - what changed between two moments', self.compare),
            (['map', 'map {q}', 'archives map'], 'map [words] - a clickable graph of how your notes and tasks relate', lambda q=None: self.graph(q)),
            (['suggest projects', 'cluster'], 'suggest projects - group related notes and tasks', self.cluster),
        ]
