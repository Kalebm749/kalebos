"""The Stream: KalebOS's only persistent structure.

There are no files, folders or windows. Everything you do or make is an
immutable event on one timeline. State (notes, tasks, ...) is *derived* by
reading events. Because nothing is ever overwritten you can rewind to any
moment, and fork the timeline into a branch.
"""
import json
import os
import threading
import time

# kinds that are part of the machinery and never need the "past is read-only" check
SYSTEM_KINDS = {'said', 'result', 'system', 'branch', 'switch', 'rewind', 'pkg'}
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
            if self.cursor is not None and kind in ('said', 'result', 'system') and not force:
                return None  # transient while viewing the past
            e = {'id': self._new_id(kind), 'ts': time.time(), 'kind': kind, 'text': text,
                 'ref': ref, 'data': data, 'branch': self.branch}
            self._index(e)
            with open(self.path, 'a') as f:
                f.write(json.dumps(e) + '\n')
            return e

    # ---- reading ----
    def chain(self):
        """[(branch_name, upper_ts)] from root to the current branch."""
        out, b, limit = [], self.branch, self.cursor
        while b is not None:
            out.append((b, limit))
            info = self.branches[b]
            fork = info['fork_ts']
            if fork is not None and (limit is None or fork < limit):
                limit = fork
            b = info['parent']
        return list(reversed(out))

    def visible(self):
        ch = dict(self.chain())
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
