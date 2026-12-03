"""Language runtime services: event subscriptions (on), scheduled execution (every / at / after), module imports,
the static checker, and authorization of privileged host operations.

Event-driven and scheduled code runs on one worker thread, one callback at a time, under the interpreter lock.
It runs *as the program that registered it*, so a House (apps/houses.py) decides what it may do."""
import os
import queue
import re
import threading
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop, HostModule, show
from kaleb.check import check as kcheck

from . import host

# Kaleb module.member -> the permission needed to use it from application code.
GUARDS = {
    'Sys': {'run': 'exec', 'runOk': 'exec', 'sh': 'exec', 'job': 'exec', 'pkgJob': 'packages', 'poweroff': 'system', 'reboot': 'system'},
    'Net': {'connect': 'network', 'disconnect': 'network', 'wifiConnect': 'network', 'wifiRadio': 'network'},
    'Things': {k: 'files' for k in ('copy', 'delete', 'make', 'move', 'trash', 'undelete', 'restoreFiles', 'mount', 'eject', 'snapshot', 'open')},
    'Pkgs': {'restore': 'packages', 'undoInstall': 'packages'},
    'Settings': {k: 'system' for k in ('autolock', 'brightness', 'display', 'keyboard', 'lock', 'lockAtStart', 'mute', 'setPassphrase', 'sleep', 'timezone', 'volume')},
    'Kaleb': {'live': 'circuits.live', 'stop': 'circuits.live'},
    'Stream': {'emit': 'stream.write', 'fork': 'stream.write', 'switch': 'stream.write', 'void': 'stream.write', 'undo': 'stream.write',
               'of': 'stream.read', 'search': 'stream.read', 'recent': 'stream.read'},
    'Programs': {'run': 'exec', 'delete': 'files', 'edit': 'files'},
    'Files': {k: 'files' for k in ('read', 'write', 'delete', 'rename', 'mkdir', 'list')},
    'Win': {'open': 'system'},
}


def guard(session):
    """Wrap privileged host operations so application code needs the matching permission (you at the Lens never do)."""
    for mod, table in GUARDS.items():
        m = session.interp.globals.vars.get(mod)
        if not isinstance(m, HostModule):
            continue
        for name, perm in table.items():
            orig = m.members.get(name)
            if isinstance(orig, Builtin) and not getattr(orig, 'guarded', False):
                def make(o, p):
                    def f(*a, **k):
                        session.require(p)
                        return o.fn(*a, **k)
                    return f
                nb = Builtin(orig.name, make(orig, perm), orig.kw)
                nb.guarded = True
                m.members[name] = nb
            elif isinstance(orig, Prop) and not getattr(orig, 'guarded', False):
                def makep(o, p):
                    return lambda: (session.require(p), o.fn())[1]
                np_ = Prop(makep(orig, perm))
                np_.guarded = True
                m.members[name] = np_


class Lang:
    def __init__(self, session):
        self.s = session
        self.q = queue.Queue()
        self.handlers = []        # {id, pattern, fn, owner, handle, calls:[ts], disabled}
        self.jobs = []            # {id, kind, spec, fn, next, owner, runs}
        self.seq = 0
        self.imported = set()
        self.started = False
        self.lock = threading.Lock()

    # ---- owner = the program file that registered something; it runs as that "app" ----
    def owner(self):
        p = getattr(self.s, '_loading_file', None)
        return os.path.basename(p)[:-3] if p else None

    def clear_owner(self, name):
        with self.lock:
            for h in [h for h in self.handlers if h['owner'] == name]:
                self.s.stream.unsubscribe(h['handle'])
            self.handlers = [h for h in self.handlers if h['owner'] != name]
            self.jobs = [j for j in self.jobs if j['owner'] != name]

    # ---- worker ----
    def ensure(self):
        if self.started:
            return
        self.started = True
        old = threading.stack_size()
        threading.stack_size(64 * 1024 * 1024)
        threading.Thread(target=self.work, daemon=True).start()
        threading.stack_size(old)
        threading.Thread(target=self.tick, daemon=True).start()
        threading.stack_size(old)

    def work(self):
        while True:
            fn, arg, owner, label = self.q.get()
            try:
                with self.s.interp_lock:
                    ctx = self.s.as_app(owner) if owner else None
                    if ctx:
                        with ctx:
                            self.s.interp.call(fn, *arg)
                    else:
                        self.s.interp.call(fn, *arg)
            except KalebError as e:
                self.fail(label, owner, str(e))
            except Exception as e:      # noqa  (a program's bug must never take the OS down)
                self.fail(label, owner, f'internal error: {type(e).__name__}: {e}')

    def fail(self, label, owner, msg):
        try:
            self.s.stream.publish('lang', 'error', f"{owner or 'code'} {label}: {msg}"[:300], owner=owner, label=label)
        except Exception:
            pass

    def tick(self):
        while True:
            time.sleep(1)
            now = time.time()
            with self.lock:
                due = [j for j in self.jobs if j['next'] is not None and j['next'] <= now]
            for j in due:
                self.q.put((j['fn'], [now], j['owner'], f"{j['kind']}({j['spec']})"))
                j['runs'] += 1
                j['next'] = self.next_time(j, now)
            with self.lock:
                self.jobs = [j for j in self.jobs if j['next'] is not None]

    @staticmethod
    def next_at(hhmm, now):
        h, m = [int(x) for x in hhmm.split(':')]
        t = time.localtime(now)
        cand = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, m, 0, 0, 0, -1))
        return cand if cand > now else cand + 86400

    def next_time(self, j, now):
        if j['kind'] == 'every':
            return now + j['secs']
        if j['kind'] == 'at':
            return self.next_at(j['spec'], now)
        return None                       # after: once

    # ---- the Kaleb builtins ----
    def on(self, pattern, fn=None):
        if fn is None:
            return Builtin('on', lambda f: self.on(pattern, f))
        pattern = str(pattern)
        self.ensure()
        owner = self.owner()
        self.seq += 1
        h = {'id': self.seq, 'pattern': pattern, 'fn': fn, 'owner': owner, 'calls': [], 'disabled': False}

        def cb(e):
            if h['disabled'] or (e.get('data') or {}).get('source') == 'lang':
                return                      # a handler never reacts to the language runtime itself
            now = time.time()
            h['calls'] = [t for t in h['calls'] if now - t < 10] + [now]
            if len(h['calls']) > 20:
                h['disabled'] = True
                self.fail(f'on({pattern})', owner, 'fired more than 20 times in 10 s: disabled to protect the system (an event loop?)')
                return
            d = e.get('data') or {}
            ev = {'id': e['id'], 'ts': e['ts'], 'kind': e['kind'], 'text': e.get('text') or '',
                  'source': d.get('source', ''), 'type': d.get('type', ''), 'data': {k: v for k, v in d.items() if isinstance(v, (str, int, float, bool))}}
            self.q.put((fn, [ev], owner, f'on({pattern})'))
        h['handle'] = self.s.stream.subscribe(pattern, cb)
        with self.lock:
            self.handlers.append(h)
        return h['id']

    def job(self, kind, spec, fn, secs=None):
        self.ensure()
        now = time.time()
        self.seq += 1
        j = {'id': self.seq, 'kind': kind, 'spec': spec, 'fn': fn, 'owner': self.owner(), 'runs': 0, 'secs': secs}
        j['next'] = (now + secs) if kind in ('every', 'after') else self.next_at(spec, now)
        with self.lock:
            self.jobs.append(j)
        return j['id']

    def every(self, secs, fn=None):
        if fn is None:
            return Builtin('every', lambda f: self.every(secs, f))
        if float(secs) < 1:
            raise KalebError('every(seconds): at least 1')
        return self.job('every', f'{float(secs):g}s', fn, float(secs))

    def after(self, secs, fn=None):
        if fn is None:
            return Builtin('after', lambda f: self.after(secs, f))
        return self.job('after', f'{float(secs):g}s', fn, float(secs))

    def at(self, hhmm, fn=None):
        if fn is None:
            return Builtin('at_time', lambda f: self.at(hhmm, f))
        if not re.fullmatch(r'\d{1,2}:\d{2}', str(hhmm)) or int(str(hhmm).split(':')[0]) > 23 or int(str(hhmm).split(':')[1]) > 59:
            raise KalebError('schedule(HH:MM) like "07:30"')
        return self.job('at', str(hhmm), fn)

    def cancel(self, n):
        n = int(n)
        with self.lock:
            hs = [h for h in self.handlers if h['id'] == n]
            for h in hs:
                self.s.stream.unsubscribe(h['handle'])
            self.handlers = [h for h in self.handlers if h['id'] != n]
            before = len(self.jobs)
            self.jobs = [j for j in self.jobs if j['id'] != n]
        return bool(hs) or len(self.jobs) < before

    # ---- imports ----
    def import_module(self, dotted):
        name = dotted.split('.')[-1].strip('_') if dotted else ''
        name = re.sub(r'[^A-Za-z0-9_\-]', '', name)
        if not name or name in self.imported:
            return
        from .stream import home_dir
        for d in (os.path.join(home_dir(), 'modules'), self.s.programs_dir(), os.path.join(home_dir(), 'components'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ide')):
            p = os.path.join(d, name + '.kb')
            if os.path.exists(p):
                self.imported.add(name)
                with open(p) as fh:
                    src = fh.read()
                from kaleb.parser import parse
                prev = self.s._loading_file
                self.s._loading_file = p
                try:
                    self.s.interp.ev(parse(src), self.s.interp.globals)
                except KalebError as e:
                    raise KalebError(f'in module {name}: {e}')
                finally:
                    self.s._loading_file = prev
                return
        # Scala-style imports of the standard library (import scala.collection...) are accepted and ignored.

    # ---- views ----
    def table(self):
        rows = [[h['id'], 'on', h['pattern'], h['owner'] or 'you', 'DISABLED' if h['disabled'] else 'active'] for h in self.handlers]
        rows += [[j['id'], j['kind'], j['spec'], j['owner'] or 'you', f"{j['runs']} runs"] for j in self.jobs]
        return host.Table(['#', 'kind', 'when', 'from', 'state'], rows) if rows else host.Card('Nothing subscribed or scheduled', 'In a program:  on("pkg.*") { e => ... }   every(60) { t => ... }   daily("07:30") { t => ... }')


def install(session):
    lang = Lang(session)
    session.lang = lang
    interp = session.interp
    interp.register('on', Builtin('on', lang.on))
    interp.register('every', Builtin('every', lang.every))
    interp.register('after', Builtin('after', lang.after))
    interp.register('daily', Builtin('daily', lang.at))
    interp.import_hook = lang.import_module
    mod = interp.globals.vars.get('Kaleb')
    if isinstance(mod, HostModule):
        mod.members['check'] = Builtin('check', lambda src: [{'line': l, 'level': lv, 'message': m} for l, lv, m in kcheck(str(src))])
        mod.members['cancel'] = Builtin('cancel', lambda n: lang.cancel(n))
        mod.members['handlers'] = Prop(lambda: [{'id': h['id'], 'pattern': h['pattern'], 'owner': h['owner'] or ''} for h in lang.handlers])

    def check_program(name):
        p = session.program_path(name)
        if not os.path.exists(p):
            raise KalebError(f"no program called '{name}'")
        issues = kcheck(open(p).read())
        if not issues:
            return host.Card(f'{name}.kb checks out', 'No type, arity or wiring problems found. (This is a foundation: it checks what it can prove.)')
        return host.Table(['line', '', 'problem'], [[l, '✗' if lv == 'error' else '!', m] for l, lv, m in issues])

    session.py_intent(['check {name}'], 'check <program> - find type, arity and wiring mistakes before running', check_program)
    session.py_intent(['handlers', 'schedule', 'subscriptions'], 'handlers - what listens to events or runs on a schedule', lang.table)
    session.py_intent(['unschedule {n}', 'unsubscribe {n}'], 'unschedule <#> - stop a handler or job', lambda n: f'Stopped #{n}.' if lang.cancel(n) else f'No handler or job #{n}.')
