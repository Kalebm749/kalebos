"""The Stream: KalebOS's only persistent structure.

There are no files, folders or windows. Everything you do or make is an
immutable event on one timeline. State (notes, tasks, ...) is *derived* by
reading events. Because nothing is ever overwritten you can rewind to any
moment, and fork the timeline into a branch.
"""
import fnmatch
import json
import os
import re
import threading
import time

SECRET_KEY = re.compile(r'pass(word|phrase)?|secret|token|api.?key|credential|private.?key|auth|psk|cookie', re.I)
SECRET_TEXT = [re.compile(p) for p in (
    r'(?i)\b(password|passphrase|passwd|secret|token|psk|api[_-]?key|apikey|private[_-]?key|auth(?:orization)?)\b\s*[:=]\s*\S+',
    r'\b(ghp|gho|ghs|github_pat)_[A-Za-z0-9_]{10,}', r'\bsk-[A-Za-z0-9_\-]{16,}', r'(?i)bearer\s+[A-Za-z0-9._\-]{12,}',
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----')]
MASK = '\u2022\u2022\u2022\u2022'


def scrub_text(t):
    """Secrets never reach the Stream, whatever wrote them."""
    if not isinstance(t, str):
        return t
    for rx in SECRET_TEXT:
        t = rx.sub(lambda m: (m.group(1) + ': ' + MASK) if m.lastindex and m.group(1).lower() in
                   ('password', 'passphrase', 'passwd', 'secret', 'token', 'psk') else MASK, t)
    return t


def scrub_data(d):
    if isinstance(d, dict):
        return {k: (MASK if SECRET_KEY.search(str(k)) and not isinstance(v, (dict, list)) else scrub_data(v))
                for k, v in d.items()}
    if isinstance(d, list):
        return [scrub_data(x) for x in d]
    return scrub_text(d)

# kinds that are part of the machinery and never need the "past is read-only" check
SYSTEM_KINDS = {'said', 'result', 'system', 'branch', 'switch', 'rewind', 'pkg', 'event', 'audit'}
# kinds that `undo` may void
ID_SYSTEM = SYSTEM_KINDS | {'void', 'done'}  # these get negative ids; user-facing objects get 1, 2, 3...
VOIDABLE = {'note', 'task', 'done', 'clip', 'circuit'}


class PastReadOnly(Exception):
    pass


def home_dir():
    d = os.environ.get('KALEBOS_HOME') or os.path.join(os.path.expanduser('~'), '.kaleb')
    os.makedirs(d, exist_ok=True)
    return d


class Stream:
    def __init__(self, path=None):
        self.path = path or os.path.join(home_dir(), 'stream.jsonl')
        self.lock = threading.RLock()
        self.events = []
        self.branches = {'main': {'parent': None, 'fork_ts': None}}
        self.branch = 'main'
        self.cursor = None  # None = live
        self._next = 1
        self._next_sys = -1
        self.version = 0            # bumps on every append: projections/indexes use it to know when to refresh
        self.subs = []              # (pattern, fn): the event bus
        self._load()

    # ---- persistence ----
    def _load(self):
        if not os.path.exists(self.path):
            return
        with open(self.path) as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                self._index(e)

    def _index(self, e):
        self.events.append(e)
        self.version += 1
        if e['id'] > 0:
            self._next = max(self._next, e['id'] + 1)
        else:
            self._next_sys = min(self._next_sys, e['id'] - 1)
        if e['kind'] == 'branch':
            d = e['data']
            self.branches[d['name']] = {'parent': d['parent'], 'fork_ts': d['fork_ts']}
            self.branch = d['name']
        elif e['kind'] == 'switch':
            if e['text'] in self.branches:
                self.branch = e['text']

    def _new_id(self, kind):
        return self._next_sys if kind in ID_SYSTEM else self._next

    # ---- writing ----
    def emit(self, kind, text='', ref=None, data=None, force=False):
        with self.lock:
            if self.cursor is not None and kind not in SYSTEM_KINDS and not force:
                raise PastReadOnly(
                    'The past is read-only. Say "now" to return, or "branch <name>" to fork from here.')
            if self.cursor is not None and kind in ('said', 'result', 'system', 'event', 'audit') and not force:
                return None  # transient while viewing the past
            e = {'id': self._new_id(kind), 'ts': time.time(), 'kind': kind, 'text': scrub_text(text),
                 'ref': ref, 'data': scrub_data(data), 'branch': self.branch}
            self._index(e)
            with open(self.path, 'a') as f:
                f.write(json.dumps(e) + '\n')
        self._notify(e)
        return e

    # ---- the event bus: apps publish, apps subscribe ----
    def publish(self, source, type_, text='', **data):
        """An application event:  kind 'event', data {source, type, ...payload}.  See docs/EVENTS.md."""
        d = dict(data, source=source, type=type_)
        return self.emit('event', text or f'{source}.{type_}', data=d, force=True)

    def subscribe(self, pattern, fn):
        """pattern: a kind ('note'), or 'source.type' glob for app events ('choam.*', '*.installed', '*')."""
        self.subs.append((pattern, fn))
        return (pattern, fn)

    def unsubscribe(self, handle):
        if handle in self.subs:
            self.subs.remove(handle)

    def _notify(self, e):
        d = e.get('data') or {}
        key = f"{d.get('source')}.{d.get('type')}" if e['kind'] == 'event' and isinstance(d, dict) else e['kind']
        for pat, fn in list(self.subs):
            if pat == '*' or fnmatch.fnmatch(key, pat) or pat == e['kind']:
                try:
                    fn(e)
                except Exception:       # a broken subscriber must never break the log
                    pass

    # ---- reading ----
    def chain(self, branch=None, cursor='cur'):
        """[(branch_name, upper_ts)] from root to `branch` (default: the current one)."""
        out, b, limit = [], (branch or self.branch), (self.cursor if cursor == 'cur' else cursor)
        while b is not None:
            out.append((b, limit))
            info = self.branches[b]
            fork = info['fork_ts']
            if fork is not None and (limit is None or fork < limit):
                limit = fork
            b = info['parent']
        return list(reversed(out))

    def visible(self, branch=None, cursor='cur'):
        ch = dict(self.chain(branch, cursor))
        res = []
        for e in self.events:
            if e['kind'] in ('branch', 'switch'):
                continue
            lim = ch.get(e['branch'], 'x')
            if lim == 'x':
                continue
            if lim is not None and e['ts'] > lim:
                continue
            res.append(e)
        return res

    def voided(self, evs):
        return {e['ref'] for e in evs if e['kind'] == 'void' and e['ref'] is not None}

    def of(self, kind):
        evs = self.visible()
        v = self.voided(evs)
        return [e for e in evs if e['kind'] == kind and e['id'] not in v]

    def search(self, q):
        q = q.lower()
        evs = self.visible()
        v = self.voided(evs)
        return [e for e in evs if e['kind'] not in ('result', 'void', 'system')
                and e['id'] not in v and q in (e['text'] or '').lower()]

    def undo(self):
        evs = self.visible()
        v = self.voided(evs)
        for e in reversed(evs):
            if e['kind'] in VOIDABLE and e['id'] not in v:
                self.emit('void', e['text'], ref=e['id'])
                return e
        return None

    # ---- time travel ----
    def rewind_to(self, ts):
        self.cursor = ts

    def now(self):
        self.cursor = None

    def fork(self, name):
        with self.lock:
            if name in self.branches:
                raise ValueError(f'branch {name!r} already exists')
            at = self.cursor if self.cursor is not None else time.time()
            parent = self.branch
            self.cursor = None
            e = {'id': self._new_id('branch'), 'ts': time.time(), 'kind': 'branch', 'text': name, 'ref': None,
                 'data': {'name': name, 'parent': parent, 'fork_ts': at}, 'branch': parent}
            self._index(e)
            with open(self.path, 'a') as f:
                f.write(json.dumps(e) + '\n')
            return name

    def switch(self, name):
        if name not in self.branches:
            raise ValueError(f'no such branch: {name}')
        with self.lock:
            self.cursor = None
            e = {'id': self._new_id('switch'), 'ts': time.time(), 'kind': 'switch', 'text': name, 'ref': None,
                 'data': None, 'branch': self.branch}
            self._index(e)
            with open(self.path, 'a') as f:
                f.write(json.dumps(e) + '\n')
