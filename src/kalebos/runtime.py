"""Session: ties the Stream, the Kaleb interpreter and the intent library together."""
import difflib
import glob
import os
import re
import subprocess
import threading

from kaleb import Interpreter, KalebError
from kaleb.values import KFunc, Builtin, show

from . import host
from .themes import THEMES, DEFAULT_THEME
from .stream import Stream, PastReadOnly, home_dir
from .index import Index
from .apps.base import Registry, PyFn

INTENT_DIRS = [os.environ.get('KALEBOS_INTENTS', ''),
               os.path.join(os.path.dirname(__file__), 'intents'),
               '/usr/share/kalebos/intents']


class Intent:
    def __init__(self, patterns, help, fn):
        self.patterns, self.help, self.fn = patterns, help, fn
        self.regexes = [self._compile(p) for p in patterns]
        # group index (1-based) of any {secret} placeholder, per pattern
        self.secret_idx = [([n for n in re.findall(r'\{(\w+)\}', p)].index('secret') + 1
                            if '{secret}' in p else None) for p in patterns]
        self.literal = max(len(re.sub(r'\{\w+\}', '', p)) for p in patterns)

    @staticmethod
    def _compile(pat):
        parts = re.split(r'(\{\w+\})', pat.strip())
        rx = []
        ph = [i for i, p in enumerate(parts) if re.fullmatch(r'\{\w+\}', p)]
        for i, p in enumerate(parts):
            if i in ph:
                rx.append('(.+)' if i == ph[-1] else '(.+?)')
            elif not p.strip():
                rx.append(r'\s+' if 0 < i < len(parts) - 1 else r'\s*')
            else:
                rx.append(r'\s+'.join(re.escape(w) for w in p.split()) if p.strip() else r'\s*')
                if p[:1].isspace() and i > 0: rx[-1] = r'\s+' + rx[-1].lstrip()
                if p[-1:].isspace(): rx[-1] += r'\s+'
        return re.compile('^' + ''.join(rx) + '$', re.I)

    def redact(self, text):
        """Replace {secret} captures so passwords never reach the Stream."""
        for rx, si in zip(self.regexes, self.secret_idx):
            m = rx.match(text)
            if m and si:
                a, b = m.span(si)
                return text[:a] + '\u2022\u2022\u2022\u2022' + text[b:]
        return text

    def match(self, text):
        for rx in self.regexes:
            m = rx.match(text)
            if m:
                return [g.strip() for g in m.groups()]
        return None


class Session:
    THEMES = THEMES

    def __init__(self, stream=None, load_intents=True):
        self.stream = stream or Stream()
        self.out_buffer = []
        self.interp = Interpreter(out=self.out_buffer.append)
        self.intents = []
        self.theme_name = DEFAULT_THEME
        self.on_theme = None     # GUI hook
        self.on_edit = None      # GUI hook: open the program editor on <name>
        self.on_lock = None      # GUI hook: show the lock screen
        self.visual = False      # visual mode: powering a circuit shows it working, not just text
        self.pending_power = None
        self.errors = []
        self.jobs = []           # background jobs: dicts with label/state
        self.job_lock = threading.Lock()
        self.ctx = threading.local()       # which app (House) the running code belongs to, if any
        self.interp_lock = threading.RLock()
        self._loading_file = None
        self.registry = Registry(self)
        self.index = Index(self.stream)
        self.houses = None
        host.install(self.interp, self)
        from . import apps as _apps
        _apps.install(self)
        from . import lang as _lang
        _lang.install(self)
        from . import examples as _examples
        _examples.install(self)
        from . import update as _update
        _update.install_intents(self)
        from . import surface as _surface
        _surface.install(self)
        _lang.guard(self)
        if load_intents:
            self.load_intents()
        self.load_programs()
        self.replay_circuits()

    # ---- permissions: the Houses app maps these onto real Linux isolation ----
    def require(self, perm, who=None):
        """You at the Lens may do anything you could do at a terminal. Code that runs as an application
        (ctx.app) only gets what its House granted, and every refusal is written to the audit trail."""
        app = getattr(self.ctx, 'app', None)
        if app is None:
            return True
        ok = self.houses is None or self.houses.allows(app, perm)
        try:
            self.stream.emit('audit', f"{app}: {perm} {'allowed' if ok else 'DENIED'}",
                             data={'app': app, 'perm': perm, 'ok': bool(ok)}, force=True)
        except Exception:
            pass
        if not ok:
            raise KalebError(f"permission denied: {app} is not allowed to {perm}. "
                             f"Grant it with:  allow {app} {perm}")
        return True

    def as_app(self, name):
        sess = self

        class _Ctx:
            def __enter__(self_):
                self_.prev = getattr(sess.ctx, 'app', None)
                sess.ctx.app = name

            def __exit__(self_, *a):
                sess.ctx.app = self_.prev
        return _Ctx()

    def py_intent(self, patterns, help, fn, nargs=None):
        pats = list(patterns) if isinstance(patterns, (list, tuple)) else [patterns]
        n = nargs if nargs is not None else max(len(re.findall(r'\{\w+\}', p)) for p in pats)
        self.intents = [i for i in self.intents if i.patterns != pats]
        self.intents.append(Intent(pats, help, PyFn(fn, n)))
        self.intents.sort(key=lambda i: -i.literal)

    # ---- intent library ----
    def define_intent(self, pattern, help='', fn=None):
        """intent("pattern", "help") { args => ... }  (curried, like Scala)"""
        if isinstance(help, KFunc):
            fn, help = help, ''
        if fn is None:
            return Builtin('intent', lambda f: self.define_intent(pattern, help, f))
        pats = list(pattern) if isinstance(pattern, list) else [pattern]
        self.intents = [i for i in self.intents if i.patterns != pats]
        self.intents.append(Intent(pats, help, fn))
        self.intents.sort(key=lambda i: -i.literal)
        return None

    def load_intents(self):
        seen = set()
        dirs = [d for d in INTENT_DIRS if d] + [os.path.join(home_dir(), 'intents')]
        for d in dirs:
            for path in sorted(glob.glob(os.path.join(d, '*.kb'))):
                key = os.path.basename(path)
                if key in seen and d != dirs[-1]:
                    continue
                seen.add(key)
                try:
                    with open(path) as f:
                        self.interp.run(f.read())
                except KalebError as e:
                    self.errors.append(f'{path}: {e}')

    # ---- programs: Kaleb files you write yourself (~/.kaleb/programs/<name>.kb) ----
    def programs_dir(self):
        d = os.path.join(home_dir(), 'programs')
        os.makedirs(d, exist_ok=True)
        return d

    def program_path(self, name):
        name = re.sub(r'[^A-Za-z0-9_-]', '', str(name))
        if not name:
            raise KalebError('a program name is letters, digits, - and _')
        return os.path.join(self.programs_dir(), name + '.kb')

    def list_programs(self):
        return sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(self.programs_dir(), '*.kb')))

    TEMPLATE = (
        '// {name}.kb - a Kaleb program: a circuit. Ctrl+S saves, Ctrl+R runs it, Esc closes.\n'
        'circuit {cap} {{\n'
        '  val go   = Button("go")\n'
        '  val gate = Switch()\n'
        '  Battery(5) --> gate.sig\n'
        '  go --> gate.ctl\n'
        '  gate --> Resistor(0.8) --> Lamp("light") --> Ground()\n'
        '  at(2, go, 5)          // press the button at tick 2\n'
        '}}\n')

    def ensure_program(self, name):
        p = self.program_path(name)
        if not os.path.exists(p):
            base = os.path.basename(p)[:-3]
            with open(p, 'w') as f:
                f.write(self.TEMPLATE.format(name=base, cap=base[:1].upper() + base[1:]))
        return p

    def run_program(self, name):
        """Run a program file. If it defines circuits, switch on Main (or the last one)."""
        p = self.program_path(name)
        if not os.path.exists(p):
            raise KalebError(f"no program called '{name}'. Say  programs  to list them, or  edit {name}  to create it.")
        before = len(self.interp.circuits)
        self.lang.clear_owner(os.path.basename(p)[:-3])
        self._loading_file = p
        try:
            with open(p) as f:
                value = self.interp.run(f.read())
        finally:
            self._loading_file = None
        new = self.interp.circuits[before:]
        if new:
            main = next((c for c in new if c.cname == 'Main'), new[-1])
            main.power()
            return [main] if not self.visual else [host.CircuitView(main), main]
        return value

    def load_programs(self):
        """Your programs are installed apps: their circuits and intents exist from boot."""
        for name in self.list_programs():
            self._loading_file = self.program_path(name)
            try:
                with open(self._loading_file) as f:
                    self.interp.run(f.read())
            except KalebError as e:
                self.errors.append(f'program {name}: {e}')
            finally:
                self._loading_file = None

    def replay_circuits(self):
        """Rebuild the circuits you wired earlier from the Stream."""
        for e in self.stream.of('circuit'):
            try:
                self.interp.run(e['text'])
            except KalebError as ex:
                self.errors.append(f"circuit event {e['id']}: {ex}")

    def usage_list(self):
        return [(i.patterns[0], i.help) for i in self.intents]

    # ---- UI hooks ----
    def set_theme(self, name):
        if name not in self.THEMES:
            raise KalebError('unknown theme; try: ' + ', '.join(self.THEMES))
        self.theme_name = name
        if self.on_theme:
            self.on_theme(name)
        return name

    # ---- background jobs (installs, upgrades ...) ----
    def start_job(self, label, steps, record=None):
        steps = [[str(a) for a in s] for s in steps]
        job = {'label': label, 'state': 'running', 'started': __import__('time').time()}
        with self.job_lock:
            self.jobs.append(job)

        def work():
            tail = ''
            ok = True
            for s in steps:
                code, out = host.run_args(host.priv(s), timeout=3600)
                if code != 0:
                    ok, tail = False, '\n'.join(out.splitlines()[-4:])
                    break
            job['state'] = 'done' if ok else 'failed'
            if ok and record:
                self.stream.emit('pkg', label, data=record, force=True)      # the install is now part of the timeline
            msg = f'\u2713 {label}' if ok else f'\u2717 {label} failed\n{tail}'
            self.stream.emit('system', msg, force=True)

        threading.Thread(target=work, daemon=True).start()
        return label

    def running_jobs(self):
        with self.job_lock:
            return [j for j in self.jobs if j['state'] == 'running']

    def request_power(self, cmd):
        self.pending_power = cmd
        if os.environ.get('KALEBOS_DRYRUN'):
            return
        for c in (['systemctl', cmd], ['sudo', '-n', 'systemctl', cmd], [cmd]):
            try:
                subprocess.Popen(c)
                return
            except OSError:
                continue

    # ---- suggestions ----
    def suggest(self, text, n=4):
        t = text.strip().lower()
        if not t:
            return []
        scored = []
        for i in self.intents:
            for p in i.patterns:
                lit = re.sub(r'\{\w+\}', '', p).strip().lower()
                first = p.split()[0].lower()
                if p.lower().startswith(t) or lit.startswith(t):
                    scored.append((0, i.patterns[0], i.help))
                    break
                if t.split()[0] == first:
                    scored.append((1, i.patterns[0], i.help))
                    break
                if difflib.SequenceMatcher(None, t.split()[0], first).ratio() > 0.7:
                    scored.append((2, i.patterns[0], i.help))
                    break
        scored.sort()
        return [(p, h) for _, p, h in scored[:n]]

    # ---- evaluation ----
    def to_views(self, value):
        if value is None:
            return []
        if hasattr(value, 'cname') and hasattr(value, 'schematic'):      # a Kaleb circuit
            body = value.schematic()
            if value.powered:
                body += '\n\n' + value.scope()
            return [{'kind': 'card', 'title': f'\u26a1 {value.cname}  \u00b7  {len(value.comps)} parts'
                     + ('  \u00b7  ' + str(value.tick_n) + ' ticks' if value.powered else ''), 'body': body}]
        if isinstance(value, host.View):
            return [value.to_dict()]
        if isinstance(value, dict) and value.get('kind') in ('circuit', 'chart', 'card', 'table', 'bars', 'text'):
            return [value]
        if isinstance(value, list) and value and all(isinstance(x, (host.View, str, dict)) or hasattr(x, 'cname') for x in value):
            out = []
            for x in value:
                out += self.to_views(x)
            return out
        if isinstance(value, str):
            return [{'kind': 'text', 'text': value}] if value else []
        return [{'kind': 'text', 'text': show(value)}]

    def submit_internal(self, text):
        """Run an intent for an app without logging it as something you said."""
        return self._dispatch(text)

    def submit(self, text):
        """Handle one line from the user. Returns a list of view dicts."""
        text = text.strip()
        if not text:
            return []
        shown = text
        for it in self.intents:
            if it.match(text) is not None:
                shown = it.redact(text)
                break
        self.stream.emit('said', shown)
        views = self._dispatch(text)
        self.stream.emit('result', ' / '.join(self._view_text(v) for v in views)[:400],
                         data={'views': views})
        return views

    @staticmethod
    def _view_text(v):
        return host.view_from_dict(v).to_text() if v['kind'] != 'text' else v['text']

    def _dispatch(self, text):
        self.out_buffer.clear()
        try:
            for it in self.intents:
                args = it.match(text)
                if args is not None:
                    return self._run_intent(it, args)
            # not an intent: treat it as Kaleb code
            try:
                v = self.interp.run(text)
            except KalebError as code_err:
                if self._looks_like_code(text):
                    return [{'kind': 'card', 'title': 'Kaleb error', 'body': str(code_err)}]
                return self._unknown(text)
            if re.match(r'^(circuit|component)\s+\w+', text):
                self.stream.emit('circuit', text)        # circuits live on the Stream: rewindable, branchable
            views = self.to_views(v)
            printed = ''.join(self.out_buffer).rstrip('\n')
            if printed:
                views.insert(0, {'kind': 'text', 'text': printed})
            return views or [{'kind': 'text', 'text': 'ok'}]
        except PastReadOnly as e:
            return [{'kind': 'card', 'title': 'The past is read-only', 'body': str(e)}]

    @staticmethod
    def _looks_like_code(text):
        return bool(re.search(r'[=()\[\]{}+*/<>]|^(val|var|def|class|object|for|if|while)\b', text))

    def _unknown(self, text):
        sug = self.suggest(text, 3)
        body = "I don't know how to \"%s\" yet." % text
        if sug:
            body += '\n\nDid you mean:\n' + '\n'.join(f'  {p}' for p, _ in sug)
        body += '\n\nSay "help" to see everything I understand.'
        return [{'kind': 'card', 'title': 'Hmm', 'body': body}]

    def _run_intent(self, it, args):
        fn = it.fn
        if isinstance(fn, PyFn):
            try:
                v = fn.f(*((list(args) + [None] * fn.n)[:fn.n]))
            except KalebError as e:
                return [{'kind': 'card', 'title': 'That did not work', 'body': str(e)}]
            except PastReadOnly as e:
                return [{'kind': 'card', 'title': 'The past is read-only', 'body': str(e)}]
            except (ValueError, TypeError, OSError, KeyError, IndexError, AttributeError) as e:
                # an app met input it did not expect: say so plainly instead of crashing the shell
                msg = ('that value does not look right' if isinstance(e, ValueError) else
                       'the system refused or could not find that' if isinstance(e, OSError) else
                       'the arguments do not fit' if isinstance(e, TypeError) else 'something expected is missing')
                return [{'kind': 'card', 'title': 'That did not work', 'body': f'{msg} ({type(e).__name__}: {str(e)[:120]})'}]
            views = self.to_views(v)
            printed = ''.join(self.out_buffer).rstrip('\n')
            if printed:
                views.insert(0, {'kind': 'text', 'text': printed})
            return views
        n = len(fn.params) if isinstance(fn, KFunc) and fn.params is not None else len(args)
        args = (list(args) + [None] * n)[:n]
        try:
            v = self.interp.call(fn, *args)
        except KalebError as e:
            return [{'kind': 'card', 'title': 'That did not work', 'body': str(e)}]
        views = self.to_views(v)
        printed = ''.join(self.out_buffer).rstrip('\n')
        if printed:
            views.insert(0, {'kind': 'text', 'text': printed})
        return views
