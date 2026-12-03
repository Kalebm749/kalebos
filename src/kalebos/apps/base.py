"""The shared application framework.

A native app is a Python class with metadata (what it does, which permissions it asks for, what it depends on)
plus three things the OS wires up automatically:
  * a Kaleb module      (Spice.resources(), CHOAM.search("editor"), ...)   - app.api()
  * Lens intents        ("spice", "choam search editor", ...)               - app.intents()
  * Stream integration  (app.publish(...) / app.subscribe(...))             - docs/EVENTS.md
State that must outlive a reboot is a projection of the Stream or a small JSON file in ~/.kaleb/apps/.
"""
import json
import os
import threading

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..stream import home_dir

PERMISSIONS = {
    'stream.read': 'read the event Stream',
    'stream.write': 'write events to the Stream',
    'files': 'read and change your files (~/things)',
    'exec': 'run programs on this computer',
    'network': 'use the network',
    'packages': 'install and remove software',
    'system': 'change system settings, services and users',
    'circuits.live': 'let circuits act on the machine',
}


class PyFn:
    """A Python implementation of an intent (instead of a Kaleb lambda)."""
    def __init__(self, f, n):
        self.f, self.n = f, n


class NativeApp:
    name = 'App'
    summary = ''
    capabilities = []        # what it can do, searchable:  ['network', 'wifi', 'latency']
    permissions = []         # keys of PERMISSIONS it uses
    depends = []             # other apps or Debian packages (informational + checked)
    module = None            # Kaleb module name (defaults to name)

    def __init__(self, session):
        self.session = session
        self.stream = session.stream
        self._subs = []
        self._lock = threading.RLock()

    # ---- state ----
    def state_path(self):
        d = os.path.join(home_dir(), 'apps')
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, self.name.lower().replace(' ', '_') + '.json')

    def load_state(self, default=None):
        try:
            with open(self.state_path()) as f:
                return json.load(f)
        except (OSError, ValueError):
            return default if default is not None else {}

    def save_state(self, st):
        tmp = self.state_path() + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(st, f)
        os.replace(tmp, self.state_path())

    # ---- streams ----
    def publish(self, type_, text='', **data):
        return self.stream.publish(self.name.lower(), type_, text, **data)

    def subscribe(self, pattern, fn):
        self._subs.append(self.stream.subscribe(pattern, fn))

    def require(self, perm):
        """Interactive use (the Lens) is you, so it is allowed; app code running under a House is checked."""
        self.session.require(perm, self.name)

    # ---- to override ----
    def api(self):
        return {}

    def intents(self):
        return []          # [(patterns, help, fn)]

    def start(self):
        pass

    def launch(self):
        """What `open <app>` shows."""
        from ..host import Card
        return Card(self.name, self.summary + '\n\n' + 'Try:\n' + '\n'.join('  ' + i[0][0] for i in self.intents()[:8]))


class Registry:
    """Every native, user-made and shared application, discoverable by capability."""

    def __init__(self, session):
        self.session = session
        self.apps = {}
        self.user = {}            # name -> metadata dict (apps written in Kaleb)

    def add(self, app):
        self.apps[app.name.lower()] = app
        return app

    def entries(self):
        out = []
        for a in self.apps.values():
            out.append({'name': a.name, 'summary': a.summary, 'capabilities': list(a.capabilities),
                        'permissions': list(a.permissions), 'depends': list(a.depends), 'kind': 'native'})
        for n, m in self.user.items():
            out.append(dict(m, name=n, kind='user'))
        return sorted(out, key=lambda e: e['name'].lower())

    def find(self, name):
        n = str(name).lower().strip()
        for e in self.entries():
            if e['name'].lower() == n:
                return e
        return None

    def search(self, q):
        q = str(q).lower().split()
        scored = []
        for e in self.entries():
            hay = ' '.join([e['name'], e['summary']] + list(e.get('capabilities', []))).lower()
            s = sum(2 if w in e['name'].lower() else 1 if w in hay else 0 for w in q)
            if s:
                scored.append((s, e))
        return [e for s, e in sorted(scored, key=lambda x: -x[0])]
