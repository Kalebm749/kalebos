"""Observatory: charts of everything that is measured: machine resources over time, Stream activity, circuit signals.
Charts are real data (Spice samples, Stream events, circuit traces); dashboards are saved lists of panels."""
import time
from collections import Counter

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Chart, Table
from .base import NativeApp
from .util import clock, day_start

PANELS = ('cpu', 'memory', 'disk', 'network', 'battery', 'activity', 'kinds', 'processes')


class App(NativeApp):
    name = 'Observatory'
    summary = 'Live charts and dashboards: resources over time, Stream activity, circuit signals; build your own dashboard from panels.'
    capabilities = ['chart', 'graph', 'dashboard', 'time series', 'visualize', 'plot', 'signals', 'oscilloscope', 'metrics', 'statistics']
    permissions = ['stream.read']

    def spice(self):
        sp = self.session.apps.get('spice')
        if sp is None:
            raise KalebError('Spice (the resource ledger) is not running')
        if len(sp.history) < 2:
            hist = sp.load_history()
            if hist:
                sp.history = hist[-720:]
            else:
                sp.sample()
                time.sleep(0.4)
                sp.sample()
        return sp.history

    # ---- panels ----
    def resource(self, what, last=None):
        h = self.spice()
        if last:
            h = [s for s in h if s['ts'] >= time.time() - float(last) * 60] or h[-2:]
        h = h[-240:]
        lab = [clock(h[0]['ts']), clock(h[-1]['ts'])]
        pct = lambda a, b: [x[a] / max(x[b], 1) * 100 for x in h]
        if what == 'cpu':
            return Chart('CPU', [('cpu', [s['cpu'] for s in h])], '%', lab)
        if what in ('memory', 'mem'):
            return Chart('Memory', [('used', pct('mem_used', 'mem_total'))], '%', lab)
        if what == 'disk':
            return Chart('Disk', [('used', pct('disk_used', 'disk_total'))], '%', lab)
        if what in ('network', 'net'):
            return Chart('Network', [('down', [s['rx_bps'] / 1024 for s in h]), ('up', [s['tx_bps'] / 1024 for s in h])], ' KB/s', lab)
        if what == 'battery':
            pts = [s['battery'] for s in h if s.get('battery') is not None]
            if not pts:
                return Card('Battery', 'No battery on this machine.')
            return Chart('Battery', [('charge', pts)], '%', lab)
        if what == 'processes':
            last_top = h[-1].get('top', [])[:8]
            return Chart('Busiest processes (CPU now)', [('cpu', [p['cpu'] for p in last_top])], '%', [p['name'] for p in last_top], style='bar')
        raise KalebError('panels: ' + ', '.join(PANELS) + ', circuit <name>')

    def activity(self, hours=24):
        evs = [e for e in self.stream.visible() if e['kind'] not in ('void',) and e['id'] > 0]
        now = time.time()
        buckets = [0] * int(hours)
        for e in evs:
            k = int((now - e['ts']) // 3600)
            if 0 <= k < hours:
                buckets[hours - 1 - k] += 1
        note = f'{sum(buckets)} events in the last {hours} h' if sum(buckets) else 'no events in this window yet'
        return Chart('Stream activity (per hour)', [('events', buckets)], '', [f'-{hours}h', 'now'], style='bar', note=note)

    def kinds(self):
        c = Counter()
        for e in self.stream.visible():
            if e['id'] > 0:
                d = e.get('data') or {}
                c[f"{d.get('source')}" if e['kind'] == 'event' and d.get('source') else e['kind']] += 1
        top = c.most_common(10)
        if not top:
            return Card('Stream kinds', 'The Stream is empty.')
        return Chart('What is in the Stream', [('events', [n for _, n in top])], '', [k for k, _ in top], style='bar')

    def stream_series(self, kind):
        """Events of one kind (or source) per day, last 14 days."""
        now = time.time()
        days = [0] * 14
        for e in self.stream.visible():
            d = e.get('data') or {}
            if e['id'] > 0 and kind in (e['kind'], d.get('source')):
                k = int((day_start(now) - day_start(e['ts'])) // 86400)
                if 0 <= k < 14:
                    days[13 - k] += 1
        return Chart(f'"{kind}" per day', [(kind, days)], '', [time.strftime('%d', time.localtime(day_start(now) - (13 - i) * 86400)) for i in range(14)], style='bar',
                     note=f'{sum(days)} in 14 days')

    def circuit(self, name):
        cs = [c for c in self.session.interp.circuits if c.cname.lower() == str(name).lower()]
        if not cs:
            raise KalebError(f"no circuit called '{name}'. See:  circuits")
        c = cs[-1]
        if not c.trace:
            c.reset().run(40)
        keep = [(i, k) for i, k in enumerate(c.comps) if k.kind not in ('Const',) and any(f[i] != c.trace[0][i] for f in c.trace) or k.kind in ('Lamp', 'Out', 'Probe')][:6]
        if not keep:
            return Card(f'Signals of {c.cname}', 'No signal changes in the recorded ticks.')
        series = [(f'{k.name}', [f[i] for f in c.trace]) for i, k in keep]
        return Chart(f'Signals of {c.cname} (oscilloscope)', series, ' V', ['tick 0', f'tick {len(c.trace) - 1}'])

    def panel(self, spec):
        s = str(spec).strip().lower()
        if s == 'activity':
            return self.activity()
        if s == 'kinds':
            return self.kinds()
        if s.startswith('circuit '):
            return self.circuit(s[8:])
        if s.startswith('stream '):
            return self.stream_series(s[7:].strip())
        return self.resource(s)

    # ---- dashboards ----
    def dashes(self):
        return self.load_state({}).setdefault('dash', {}) if False else self.load_state({}).get('dash', {})

    def save_dash(self, d):
        st = self.load_state({})
        st['dash'] = d
        self.save_state(st)

    def dash_add(self, name, spec):
        self.panel(spec)                      # validate it works before saving
        d = self.dashes()
        d.setdefault(str(name).lower(), [])
        if spec not in d[str(name).lower()]:
            d[str(name).lower()].append(str(spec).lower())
        self.save_dash(d)
        self.publish('dashboard', f'{name} + {spec}', name=str(name))
        return f"Dashboard '{name}' now has: " + ', '.join(d[str(name).lower()])

    def dash_remove(self, name, spec):
        d = self.dashes()
        d[str(name).lower()] = [p for p in d.get(str(name).lower(), []) if p != str(spec).lower()]
        self.save_dash(d)
        return f"Removed '{spec}' from '{name}'."

    def dash_show(self, name):
        d = self.dashes().get(str(name).lower())
        if d is None:
            raise KalebError(f"no dashboard '{name}'. Make one:  dashboard add {name} cpu")
        out = [Card(f'Dashboard: {name}', clock(time.time(), True))]
        for p in d:
            try:
                out.append(self.panel(p))
            except KalebError as e:
                out.append(Card(p, f'(cannot draw: {e})'))
        return out

    def dash_list(self):
        d = self.dashes()
        return Table(['dashboard', 'panels'], [[k, ', '.join(v)] for k, v in d.items()]) if d else Card('No dashboards', 'dashboard add home cpu   (panels: ' + ', '.join(PANELS) + ', circuit <name>, stream <kind>)')

    def watch(self, spec):
        """A live surface: the same chart, but the GUI redraws it with fresh data every couple of seconds."""
        c = self.panel(spec)
        if isinstance(c, Chart):
            c.live = str(spec)
            c.note = (c.note + '  \u00b7  ' if c.note else '') + 'live: updates every 2 s'
        return c

    def overview(self):
        return [Card('Observatory', 'chart cpu | memory | disk | network | battery | processes | activity | kinds\nchart circuit <name>   chart stream <kind>\ndashboard add <name> <panel>   dashboard <name>'),
                self.resource('cpu'), self.activity()]

    def api(self):
        def series(spec):
            c = self.panel(spec)
            return {s['name']: s['pts'] for s in c.series} if isinstance(c, Chart) else {}
        return {'series': Builtin('series', series), 'chart': Builtin('chart', lambda s: self.panel(s)),
                'activity': Builtin('activity', lambda h=24: self.activity(int(h))), 'dashboard': Builtin('dashboard', lambda n: self.dash_show(n))}

    def intents(self):
        return [
            (['observatory', 'charts'], 'observatory - live charts and dashboards', self.overview),
            (['chart {what}', 'plot {what}', 'graph {what}'], 'chart <cpu|memory|disk|network|battery|processes|activity|kinds|circuit X|stream K>', self.panel),
            (['dashboard add {name} {spec}'], 'dashboard add <name> <panel>', self.dash_add),
            (['dashboard remove {name} {spec}'], 'dashboard remove <name> <panel>', self.dash_remove),
            (['watch {what}', 'live {what}'], 'watch <panel> - a chart that updates live', self.watch),
            (['dashboards'], 'dashboards - your saved dashboards', self.dash_list),
            (['dashboard {name}'], 'dashboard <name> - show it', self.dash_show),
        ]
