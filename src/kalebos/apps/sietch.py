"""Sietch: your personal workspace. Notes and tasks (already Stream objects) plus projects, reminders,
collections, and links between things. All of it is events; projects and relations are projections."""
import threading
import time

from kaleb.lexer import KalebError
from ..host import Card, Table, parse_when
from ..index import projects as project_view
from .base import NativeApp
from .util import clock, ago, brief, emap, window


class App(NativeApp):
    name = 'Sietch'
    summary = 'Your personal workspace: notes, tasks, projects, reminders, collections and the links between them.'
    capabilities = ['notes', 'tasks', 'projects', 'reminders', 'collections', 'timeline', 'organize', 'todo']
    permissions = ['stream.read', 'stream.write']

    # ---- projects ----
    def projects(self):
        return project_view(self.stream)

    def project_create(self, name):
        name = str(name).strip().lower().replace(' ', '-')
        if not name:
            raise KalebError('a project needs a name')
        if name in self.projects():
            return Card('Project exists', f'{name} already exists. Say  project {name}  to open it.')
        self.stream.emit('project', name, data={'op': 'create', 'name': name}, force=True)
        self.publish('project-created', name, name=name)
        return Card('Project created', f'{name}\nAdd things:  add #3 to project {name}   ·   or drag events into it in the graph (say  graph).')

    def project_add(self, ids, name):
        name = str(name).strip().lower().replace(' ', '-')
        if name not in self.projects():
            self.project_create(name)
        got = []
        for t in str(ids).replace('#', ' ').replace(',', ' ').split():
            try:
                got.append(int(t))
            except ValueError:
                raise KalebError(f"'{t}' is not an event number")
        known = {e['id'] for e in self.stream.visible()}
        missing = [i for i in got if i not in known]
        if missing:
            raise KalebError('no such event: ' + ', '.join(f'#{i}' for i in missing))
        self.stream.emit('project', name, data={'op': 'add', 'name': name, 'ids': got}, force=True)
        self.publish('project-add', f'{len(got)} event(s) added to {name}', name=name, ids=got)
        return f"Added {', '.join('#%d' % i for i in got)} to project {name}."

    def project_show(self, name):
        name = str(name).strip().lower().replace(' ', '-')
        p = self.projects().get(name)
        if p is None:
            raise KalebError(f"no project '{name}'. Say  projects")
        by = {e['id']: e for e in self.stream.visible()}
        rows = []
        for i in p['events']:
            e = by.get(i)
            if e:
                rows.append([f'#{i}', e['kind'], clock(e['ts'], True), (e['text'] or '')[:50]])
        done = {e['ref'] for e in self.stream.of('done')}
        open_t = sum(1 for i in p['events'] if by.get(i, {}).get('kind') == 'task' and i not in done)
        head = f"{name}: {len(rows)} events, {open_t} open task(s), started {ago(p['created'])}"
        return [Card(head, ''), Table(['id', 'kind', 'when', 'what'], rows)] if rows else Card(head, 'Empty. Add with:  add #<id> to project ' + name)

    def projects_table(self):
        ps = self.projects()
        if not ps:
            return Card('No projects yet', 'Create one:  project kalebc   ·   add notes and tasks to it with  add #2 to project kalebc')
        by = {e['id']: e for e in self.stream.visible()}
        rows = [[n, str(len(p['events'])), ago(max([by[i]['ts'] for i in p['events'] if i in by] + [p['created']])),
                 'archived' if p['archived'] else ''] for n, p in sorted(ps.items())]
        return Table(['project', 'events', 'last activity', ''], rows)

    # ---- reminders ----
    def remind(self, text, when):
        ts = parse_when('in ' + str(when)) if False else None
        w = str(when).strip().lower()
        import re
        m = re.match(r'^(\d+(?:\.\d+)?)\s*(s|sec|seconds?|m|min|mins|minutes?|h|hr|hours?|d|days?)$', w)
        if m:
            ts = time.time() + float(m.group(1)) * {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}[m.group(2)[0]]
        else:
            ts = parse_when(w)
            if ts is not None and ts <= time.time():
                ts += 86400                       # "at 9am" means the next 9am
        if ts is None:
            raise KalebError("say when like: 'in 20 minutes', 'at 14:30', 'tomorrow 9am' is not understood yet - try 'in 2 hours'")
        e = self.publish('reminder-set', str(text), due=ts)
        return Card('Reminder set', f"{text}\n{clock(ts, True)}")

    def due(self):
        """Pending reminders: set events whose due time has no matching fired event."""
        fired = {(e.get('data') or {}).get('ref') for e in self.stream.visible()
                 if e['kind'] == 'event' and (e.get('data') or {}).get('source') == 'sietch'
                 and (e.get('data') or {}).get('type') == 'reminder-fired'}
        out = []
        for e in self.stream.visible():
            d = e.get('data') or {}
            if e['kind'] == 'event' and d.get('source') == 'sietch' and d.get('type') == 'reminder-set' and e['id'] not in fired:
                out.append((d['due'], e))
        return sorted(out, key=lambda x: x[0])

    def fire_due(self):
        n = 0
        for due, e in self.due():
            if due <= time.time():
                self.stream.emit('system', '⏰ ' + e['text'], force=True)
                self.publish('reminder-fired', e['text'], ref=e['id'])
                n += 1
        return n

    def reminders(self):
        rows = [[clock(d, True), e['text']] for d, e in self.due()]
        return Table(['when', 'reminder'], rows) if rows else Card('No reminders', 'Set one:  remind me call mom in 30 minutes')

    # ---- collections & links ----
    def collect(self, name, item):
        self.publish('collected', f'{name}: {item}', collection=str(name).lower(), item=str(item))
        return f"Added to {name}."

    def collection(self, name):
        n = str(name).lower()
        rows = [[(e['data'].get('item'))] for e in self.stream.visible()
                if e['kind'] == 'event' and e['data'].get('type') == 'collected' and e['data'].get('collection') == n]
        return Table([n], rows) if rows else Card(n, 'Empty. Add with:  collect ' + n + ' <thing>')

    def collections(self):
        c = {}
        for e in self.stream.visible():
            d = e.get('data') or {}
            if e['kind'] == 'event' and d.get('type') == 'collected':
                c[d['collection']] = c.get(d['collection'], 0) + 1
        return Table(['collection', 'items'], [[k, str(v)] for k, v in sorted(c.items())]) if c else Card('No collections', 'Start one:  collect books Dune')

    def link(self, a, b, why=''):
        ids = []
        for x in (a, b):
            try:
                ids.append(int(str(x).replace('#', '')))
            except ValueError:
                raise KalebError('links join two event numbers, like  link #2 to #5')
        known = {e['id'] for e in self.stream.visible()}
        if not all(i in known for i in ids):
            raise KalebError('one of those events does not exist')
        self.publish('linked', f'#{ids[0]} ↔ #{ids[1]}', a=ids[0], b=ids[1], why=str(why or ''))
        return f'Linked #{ids[0]} and #{ids[1]}.'

    def links_of(self, i):
        out = []
        for e in self.stream.visible():
            d = e.get('data') or {}
            if e['kind'] == 'event' and d.get('source') == 'sietch' and d.get('type') == 'linked':
                if d['a'] == i:
                    out.append(d['b'])
                elif d['b'] == i:
                    out.append(d['a'])
        return out

    def knowledge(self, i):
        i = int(str(i).replace('#', ''))
        by = {e['id']: e for e in self.stream.visible()}
        if i not in by:
            raise KalebError('no such event')
        rel = self.session.index.related(i, 6)
        rows = [[f"#{e['id']}", 'linked'] for e in [by[j] for j in self.links_of(i) if j in by]]
        rows += [[f"#{e['id']}  {brief(e, 40)}", '; '.join(w)] for s, e, w in rel]
        return Card(f"#{i}: {brief(by[i], 60)}", '') if not rows else [Card(f"#{i}: {brief(by[i], 60)}", ''), Table(['related', 'why'], rows)]

    def timeline(self, when='today'):
        w = window(when, parse_when)
        if not w:
            raise KalebError('try: timeline today / yesterday / last 3 hours')
        a, b = w
        rows = [[clock(e['ts']), brief(e, 80)] for e in self.stream.visible()
                if a <= e['ts'] <= b and e['kind'] in ('said', 'note', 'task', 'event', 'circuit', 'pkg', 'done')
                and not (e['kind'] == 'event' and e['data'].get('source') in ('spice', 'guild') and e['data'].get('type') in ('sample', 'probe'))]
        return Table(['time', 'what'], rows[-60:]) if rows else Card('Quiet', 'Nothing happened in that window.')

    # ---- wiring into Kaleb / Lens ----
    def api(self):
        from kaleb.values import Builtin, Prop
        return {'projects': Prop(lambda: sorted(self.projects())), 'project': Builtin('project', lambda n: self.project_create(n)),
                'add': Builtin('add', lambda ids, n: self.project_add(ids, n)),
                'remind': Builtin('remind', lambda t, w: self.remind(t, w)), 'link': Builtin('link', lambda a, b: self.link(a, b)),
                'collect': Builtin('collect', lambda n, i: self.collect(n, i)),
                'timeline': Builtin('timeline', lambda w='today': self.timeline(w)), 'note': Builtin('note', lambda t: emit_note(self, t))}

    def intents(self):
        return [
            (['projects'], 'projects - your projects', self.projects_table),
            (['project {name}'], 'project <name> - open (or create) a project', lambda n: self.project_show(n) if str(n).strip().lower().replace(' ', '-') in self.projects() else self.project_create(n)),
            (['new project {name}'], 'new project <name>', self.project_create),
            (['add {ids} to project {name}', 'file {ids} under {name}'], 'add #2 #3 to project <name> - group events', self.project_add),
            (['remind me {text} in {when}', 'remind {text} in {when}'], 'remind me <text> in <20 minutes|2 hours> - a reminder', self.remind),
            (['reminders'], 'reminders - what is pending', self.reminders),
            (['collect {name} {item}'], 'collect <collection> <thing> - add to a collection', self.collect),
            (['collection {name}'], 'collection <name> - show one', self.collection),
            (['collections'], 'collections - all of them', self.collections),
            (['link {a} to {b}', 'relate {a} and {b}'], 'link #2 to #5 - relate two things', self.link),
            (['related to {i}', 'knowledge {i}'], 'related to #5 - what connects to it', self.knowledge),
            (['timeline', 'timeline {when}'], 'timeline [today|yesterday|last 3 hours] - what happened', lambda w=None: self.timeline(w or 'today')),
        ]

    def start(self):
        def loop():
            while True:
                time.sleep(15)
                try:
                    if self.session.stream.cursor is None:
                        self.fire_due()
                except Exception:
                    pass
        threading.Thread(target=loop, daemon=True).start()


def emit_note(app, text):
    e = app.stream.emit('note', str(text))
    return e['id'] if e else 0
