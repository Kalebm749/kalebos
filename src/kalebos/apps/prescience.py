"""Prescience: local predictive analysis. Every claim carries its evidence and the amount of data behind it.
It only reports what the Stream and the resource history support; with too little data it says so."""
import math
import re
import statistics
import time
from collections import Counter, defaultdict

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table
from .base import NativeApp
from .util import clock, ago

SKIP = ('prescience', 'predict', 'forecast', 'habits', 'unfinished', 'anomal', 'insight', 'help', 'apps', 'settings')


def linfit(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my, 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    icpt = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (slope * x + icpt)) ** 2 for x, y in zip(xs, ys))
    return slope, icpt, (1 - ss_res / ss_tot) if ss_tot else 0.0


class App(NativeApp):
    name = 'Prescience'
    summary = 'Local predictive analysis of your Stream and resource history: habits, unfinished work, forecasts, anomalies, with evidence.'
    capabilities = ['predict', 'forecast', 'habits', 'patterns', 'anomaly', 'suggest', 'unfinished', 'insight']
    permissions = ['stream.read']

    def history(self):
        sp = self.session.apps.get('spice')
        return (sp.history or sp.load_history()) if sp else []

    # ---- each returns a list of {'claim', 'evidence', 'confidence', 'basis'} ----
    def habits(self):
        said = [e for e in self.stream.visible() if e['kind'] == 'said' and not e['text'].lower().startswith(SKIP)]
        groups = defaultdict(list)
        for e in said:
            key = ' '.join(e['text'].lower().split()[:2])
            groups[key].append(e)
        out = []
        for key, evs in groups.items():
            days = {time.strftime('%Y-%m-%d', time.localtime(e['ts'])) for e in evs}
            if len(evs) >= 3 and len(days) >= 2:
                hours = [time.localtime(e['ts']).tm_hour for e in evs]
                h, n = Counter(hours).most_common(1)[0]
                near = sum(1 for x in hours if abs(x - h) <= 1)
                if near >= 3:
                    out.append({'claim': f"You tend to run '{key}' around {h:02d}:00", 'confidence': 'medium' if near >= 5 else 'low',
                                'evidence': f"{near} of {len(evs)} runs within an hour of {h:02d}:00, across {len(days)} days (events " + ', '.join('#%d' % e['id'] for e in evs[-4:]) + ')',
                                'basis': len(evs), 'action': key})
        return out

    def unfinished(self):
        out = []
        done = {e['ref'] for e in self.stream.of('done')}
        for e in self.stream.of('task'):
            if e['id'] not in done and time.time() - e['ts'] > 3600:
                out.append({'claim': f"Task #{e['id']} is still open: {e['text'][:50]}", 'confidence': 'high',
                            'evidence': f"added {ago(e['ts'])}, never marked done", 'basis': 1, 'action': f"done {e['id']}"})
        sietch = self.session.apps.get('sietch')
        if sietch:
            for due, e in sietch.due():
                if due < time.time():
                    out.append({'claim': f"Reminder overdue: {e['text'][:50]}", 'confidence': 'high', 'evidence': f'was due {ago(due)}', 'basis': 1, 'action': 'reminders'})
        orc = self.session.apps.get('oracle')
        if orc:
            for n, st in orc.experiments().items():
                if st == 'open':
                    out.append({'claim': f"Experiment '{n}' is still open", 'confidence': 'high', 'evidence': 'neither promoted nor discarded', 'basis': 1, 'action': f'oracle compare main {n}'})
        said = [e['text'] for e in self.stream.visible() if e['kind'] == 'said']
        for e in self.stream.of('circuit'):
            m = re.match(r'(?:circuit|component)\s+(\w+)', e['text'])
            if m and not any(re.search(rf'\b(power|see|run|go live)\s+{m.group(1)}\b', s, re.I) for s in said):
                out.append({'claim': f"Circuit {m.group(1)} was wired but never powered", 'confidence': 'medium', 'evidence': f'event #{e["id"]}', 'basis': 1, 'action': f'power {m.group(1)}'})
        return out

    def forecast(self, metric='memory'):
        h = self.history()
        if len(h) < 30 or h[-1]['ts'] - h[0]['ts'] < 600:
            return [{'claim': f'Not enough data to forecast {metric}', 'confidence': 'none',
                     'evidence': f'{len(h)} samples over {int((h[-1]["ts"] - h[0]["ts"]) / 60) if h else 0} min; need 30 samples over 10+ min', 'basis': len(h), 'action': ''}]
        key, total, unit = {'memory': ('mem_used', 'mem_total', 'MB'), 'disk': ('disk_used', 'disk_total', 'MB')}.get(metric, (None, None, None))
        if key is None:
            raise KalebError('forecast memory or disk')
        t0 = h[0]['ts']
        xs = [(x['ts'] - t0) / 3600 for x in h]
        ys = [x[key] for x in h]
        slope, icpt, r2 = linfit(xs, ys)
        cap = h[-1][total] * 0.9
        span = xs[-1]
        if r2 < 0.5 or abs(slope) < 1e-6:
            return [{'claim': f'{metric.capitalize()} use is steady', 'confidence': 'medium', 'evidence': f'trend fit r²={r2:.2f} over {span:.1f} h ({len(h)} samples); slope {slope:+.1f} {unit}/h', 'basis': len(h), 'action': ''}]
        if slope > 0:
            eta = (cap - ys[-1]) / slope
            claim = f'{metric.capitalize()} would reach 90% in about {eta:.1f} h' if eta > 0 else f'{metric.capitalize()} is already above 90%'
        else:
            claim = f'{metric.capitalize()} use is falling ({slope:+.0f} {unit}/h)'
        return [{'claim': claim, 'confidence': 'medium' if r2 > 0.8 and len(h) > 100 else 'low',
                 'evidence': f'linear fit r²={r2:.2f} over {span:.1f} h, {len(h)} samples; this assumes the trend continues', 'basis': len(h), 'action': ''}]

    def anomalies(self):
        h = self.history()
        if len(h) < 30:
            return [{'claim': 'Not enough history to judge what is unusual', 'confidence': 'none', 'evidence': f'{len(h)} samples; need 30', 'basis': len(h), 'action': ''}]
        out = []
        for key, label in (('cpu', 'CPU'), ('mem_used', 'Memory')):
            base = [x[key] for x in h[:-3]]
            sd = statistics.pstdev(base)
            mu = statistics.fmean(base)
            cur = statistics.fmean([x[key] for x in h[-3:]])
            if sd > 0 and abs(cur - mu) / sd > 3 and abs(cur - mu) > (5 if key == 'cpu' else 50):
                out.append({'claim': f'{label} is unusual right now ({cur:.0f} vs typical {mu:.0f})', 'confidence': 'medium',
                            'evidence': f'{abs(cur - mu) / sd:.1f} standard deviations from the mean of {len(base)} samples', 'basis': len(base), 'action': 'spice processes'})
        seen = Counter()
        for x in h[:-3]:
            for p in x.get('top', [])[:5]:
                seen[p['name']] += 1
        for p in (h[-1].get('top') or [])[:3]:
            if p['cpu'] > 40 and seen[p['name']] == 0:
                out.append({'claim': f"'{p['name']}' is using {p['cpu']:.0f}% CPU and has not been a top process before", 'confidence': 'low',
                            'evidence': 'absent from the top five in all earlier samples', 'basis': len(h), 'action': f"mentat process {p['pid']}"})
        return out or [{'claim': 'Nothing unusual', 'confidence': 'medium', 'evidence': f'CPU and memory are within normal range of {len(h)} samples', 'basis': len(h), 'action': ''}]

    def analyze(self):
        out = self.unfinished() + self.habits() + self.forecast('memory') + self.anomalies()
        self.publish('analyzed', f'{len(out)} findings', findings=len(out))
        return out

    def view(self, findings, title):
        if not findings:
            return Card(title, 'Nothing to report. (Prescience only reports what the data supports.)')
        rows = [[f['claim'], f['confidence'], f['evidence'][:90], f.get('action', '')] for f in findings]
        return [Card(title, f'{len(findings)} finding(s). Each shows the evidence and how much data is behind it.'), Table(['finding', 'confidence', 'evidence', 'try'], rows)]

    def api(self):
        asm = lambda xs: [{k: v for k, v in f.items()} for f in xs]
        return {'analyze': Prop(lambda: asm(self.analyze())), 'habits': Prop(lambda: asm(self.habits())), 'unfinished': Prop(lambda: asm(self.unfinished())),
                'forecast': Builtin('forecast', lambda m='memory': asm(self.forecast(m))), 'anomalies': Prop(lambda: asm(self.anomalies()))}

    def intents(self):
        return [
            (['prescience', 'predict', 'insights', 'what should i do'], 'prescience - patterns, unfinished work, forecasts and anomalies, with evidence', lambda: self.view(self.analyze(), 'Prescience')),
            (['habits', 'my patterns'], 'habits - what you repeat, and when', lambda: self.view(self.habits(), 'Habits')),
            (['unfinished', 'unfinished work'], 'unfinished - what you left open', lambda: self.view(self.unfinished(), 'Unfinished work')),
            (['forecast', 'forecast {what}'], 'forecast [memory|disk] - where resource use is heading', lambda w=None: self.view(self.forecast(w or 'memory'), 'Forecast')),
            (['anomalies', 'anything unusual'], 'anomalies - what is unusual right now', lambda: self.view(self.anomalies(), 'Anomalies')),
        ]
