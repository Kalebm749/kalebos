"""Host bindings: the OS surface that Kaleb programs (intents) can reach."""
import os
import re
import shutil
import socket
import subprocess
import time

from kaleb.values import Builtin, Prop, KSome, NONE, show
from kaleb.lexer import KalebError


# ---------- rich values that intents can return ----------
class View:
    kind = 'view'

    def to_dict(self):
        raise NotImplementedError

    def to_text(self):
        raise NotImplementedError


class CircuitView(View):
    kind = 'circuit'

    def __init__(self, circuit, live=False):
        self.c, self.live = circuit, live

    def to_dict(self):
        d = self.c.diagram()
        d['live'] = self.live
        return d

    def to_text(self):
        return self.c.schematic()


class Card(View):
    kind = 'card'

    def __init__(self, title, body=''):
        self.title, self.body = show(title), show(body)

    def to_dict(self):
        return {'kind': 'card', 'title': self.title, 'body': self.body}

    def to_text(self):
        return f'{self.title}\n{self.body}' if self.body else self.title


class Chart(View):
    """A time series (or categorical bars) the GUI draws as a real chart; a sparkline in plain text."""
    kind = 'chart'

    def __init__(self, title, series, unit='', labels=None, style='line', note='', live=None):
        self.title, self.unit, self.style, self.note, self.live = show(title), unit, style, note, live
        self.series = [{'name': str(n), 'pts': [float(v) for v in pts]} for n, pts in series]
        self.labels = [show(x) for x in (labels or [])]

    def spark(self):
        out = []
        for s in self.series:
            pts = s['pts'][-60:]
            top = max(pts + [1e-9])
            out.append(f"{s['name']:<10} " + ''.join(' \u2581\u2582\u2583\u2584\u2585\u2586\u2587\u2588'[min(8, int(max(v, 0) / top * 8))] for v in pts)
                       + (f"  now {pts[-1]:.4g}{self.unit}  max {max(pts):.4g}{self.unit}" if pts else '  (no data)'))
        return '\n'.join(out)

    def to_dict(self):
        return {'kind': 'chart', 'title': self.title, 'series': self.series, 'unit': self.unit, 'labels': self.labels,
                'style': self.style, 'note': self.note, 'body': self.spark(), 'live': self.live}


class Graph(View):
    """A spatial graph the GUI draws; nodes carry an `action` (an intent) that runs when you click them."""
    kind = 'graph'

    def __init__(self, title, nodes, edges, note=''):
        import math
        self.title, self.note = show(title), note
        n = len(nodes)
        pos = [[0.5 + 0.38 * math.cos(2 * math.pi * i / max(n, 1)), 0.5 + 0.38 * math.sin(2 * math.pi * i / max(n, 1))] for i in range(n)]
        idx = {nd['id']: i for i, nd in enumerate(nodes)}
        E = [(idx[a], idx[b]) for a, b in edges if a in idx and b in idx]
        k = math.sqrt(1.0 / max(n, 1)) * 0.9
        for it in range(120):                     # Fruchterman-Reingold: repel all pairs, attract along edges, cool down
            disp = [[0.0, 0.0] for _ in range(n)]
            for i in range(n):
                for j in range(i + 1, n):
                    dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                    d = max(math.hypot(dx, dy), 1e-3)
                    f = (1.7 * k) ** 2 / d
                    disp[i][0] += dx / d * f; disp[i][1] += dy / d * f
                    disp[j][0] -= dx / d * f; disp[j][1] -= dy / d * f
            for a, b in E:
                dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
                d = max(math.hypot(dx, dy), 1e-3)
                f = d * d / k
                disp[a][0] -= dx / d * f; disp[a][1] -= dy / d * f
                disp[b][0] += dx / d * f; disp[b][1] += dy / d * f
            t = 0.1 * (1 - it / 120)
            for i in range(n):
                d = max(math.hypot(*disp[i]), 1e-3)
                pos[i][0] += disp[i][0] / d * min(d, t); pos[i][1] += disp[i][1] / d * min(d, t)
        xs, ys = [p[0] for p in pos] or [0], [p[1] for p in pos] or [0]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        P = [[(pos[i][0] - x0) / max(x1 - x0, 1e-6), (pos[i][1] - y0) / max(y1 - y0, 1e-6)] for i in range(n)]
        for _ in range(200):                      # labels need room: on screen the plane is ~3x wider than tall, so keep a minimum gap
            moved = False
            for i in range(n):
                for j in range(i + 1, n):
                    dx, dy = (P[i][0] - P[j][0]) * 3.0, P[i][1] - P[j][1]
                    d = math.hypot(dx, dy)
                    need = min(0.5, 1.1 / max(n, 1) ** 0.5 * 0.55)
                    if d < need:
                        if d < 1e-6:
                            dx, dy, d = 0.01 * (i - j + 0.5), 0.01, 0.02
                        push = (need - d) / 2 * 1.05
                        P[i][0] = min(1, max(0, P[i][0] + dx / d * push / 3.0)); P[i][1] = min(1, max(0, P[i][1] + dy / d * push))
                        P[j][0] = min(1, max(0, P[j][0] - dx / d * push / 3.0)); P[j][1] = min(1, max(0, P[j][1] - dy / d * push))
                        moved = True
            if not moved:
                break
        self.nodes = [dict(nd, x=P[i][0], y=P[i][1]) for i, nd in enumerate(nodes)]
        self.edges = [[nodes[a]['id'], nodes[b]['id']] for a, b in E]

    def to_dict(self):
        return {'kind': 'graph', 'title': self.title, 'nodes': self.nodes, 'edges': self.edges, 'note': self.note,
                'body': '\n'.join(f"{n['label']}  ({n.get('action', '')})" for n in self.nodes)}


class Table(View):
    kind = 'table'

    def __init__(self, headers, rows):
        self.headers = [show(h) for h in headers]
        self.rows = [[show(c) for c in r] for r in rows]

    def to_dict(self):
        return {'kind': 'table', 'headers': self.headers, 'rows': self.rows}

    def to_text(self):
        widths = [len(h) for h in self.headers]
        for r in self.rows:
            for i, c in enumerate(r):
                widths[i] = max(widths[i], len(c))
        lines = ['  '.join(h.ljust(widths[i]) for i, h in enumerate(self.headers))]
        for r in self.rows:
            lines.append('  '.join(c.ljust(widths[i]) for i, c in enumerate(r)))
        return '\n'.join(lines)


class Bars(View):
    kind = 'bars'

    def __init__(self, rows):
        # rows: (label, fraction 0..1, text)
        self.rows = [(show(r[0]), max(0.0, min(1.0, float(r[1]))), show(r[2])) for r in rows]

    def to_dict(self):
        return {'kind': 'bars', 'rows': self.rows}

    def to_text(self):
        return '\n'.join(f'{l:<8} {"#" * int(f * 20):<20} {t}' for l, f, t in self.rows)


def view_from_dict(d):
    k = d['kind']
    if k == 'card':
        return Card(d['title'], d['body'])
    if k == 'table':
        return Table(d['headers'], d['rows'])
    if k == 'bars':
        return Bars(d['rows'])
    return Card(str(d))


# ---------- system probes ----------
_cpu_last = [None]


def _read(path, default=''):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return default


def cpu_fraction():
    parts = _read('/proc/stat').split('\n', 1)[0].split()[1:]
    try:
        vals = [int(x) for x in parts]
    except ValueError:
        return 0.0
    idle, total = vals[3] + (vals[4] if len(vals) > 4 else 0), sum(vals)
    last, _cpu_last[0] = _cpu_last[0], (idle, total)
    if not last:
        return 0.0
    di, dt = idle - last[0], total - last[1]
    return 0.0 if dt <= 0 else max(0.0, min(1.0, 1 - di / dt))


def mem_info():
    d = {}
    for line in _read('/proc/meminfo').splitlines():
        k, _, v = line.partition(':')
        try:
            d[k] = int(v.split()[0]) // 1024
        except (ValueError, IndexError):
            pass
    total = d.get('MemTotal', 0)
    avail = d.get('MemAvailable', d.get('MemFree', 0))
    return total - avail, total


def disk_info(path='/'):
    try:
        u = shutil.disk_usage(path)
        return u.used // 2**20, u.total // 2**20
    except OSError:
        return 0, 0


def uptime_seconds():
    try:
        return float(_read('/proc/uptime').split()[0])
    except (ValueError, IndexError):
        return 0.0


def ip_addresses():
    out = []
    try:
        r = subprocess.run(['ip', '-4', '-o', 'addr'], capture_output=True, text=True, timeout=3)
        for line in r.stdout.splitlines():
            p = line.split()
            if p[1] != 'lo':
                out.append((p[1], p[3].split('/')[0]))
    except (OSError, subprocess.SubprocessError, IndexError):
        pass
    return out


def top_processes(n=8):
    procs = []
    page = os.sysconf('SC_PAGE_SIZE') // 1024
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            name = _read(f'/proc/{pid}/comm').strip()
            rss = int(_read(f'/proc/{pid}/statm').split()[1]) * page // 1024
            procs.append((rss, int(pid), name))
        except (ValueError, IndexError, OSError):
            continue
    procs.sort(reverse=True)
    return procs[:n]


def human_duration(sec):
    sec = int(sec)
    if sec < 60: return f'{sec}s'
    if sec < 3600: return f'{sec // 60}m {sec % 60}s'
    if sec < 86400: return f'{sec // 3600}h {(sec % 3600) // 60}m'
    return f'{sec // 86400}d {(sec % 86400) // 3600}h'


def ago(ts):
    d = time.time() - ts
    if d < 5: return 'just now'
    return human_duration(d) + ' ago'


def run_sh(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).rstrip('\n')
    except subprocess.TimeoutExpired:
        return f'(timed out after {timeout}s)'


def priv(args):
    """Prefix with sudo when not root."""
    return list(args) if os.geteuid() == 0 else ['sudo', '-n'] + list(args)


def run_args(args, timeout=20, env=None):
    """Run a program without a shell. Returns (exit_code, combined_output)."""
    try:
        e = dict(os.environ, DEBIAN_FRONTEND='noninteractive', LC_ALL='C')
        r = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout, env=e)
        return r.returncode, (r.stdout + r.stderr).strip()
    except FileNotFoundError:
        return 127, f'{args[0]}: command not found'
    except subprocess.TimeoutExpired:
        return 124, f'(timed out after {timeout}s)'


def is_online(timeout=2.0):
    for host_, port in (('1.1.1.1', 53), ('9.9.9.9', 53), ('8.8.8.8', 53)):
        try:
            socket.create_connection((host_, port), timeout=timeout).close()
            return True
        except OSError:
            continue
    return False


def nm_split(line):
    """Split nmcli terse output on unescaped colons."""
    return [p.replace('\\:', ':').replace('\\\\', '\\') for p in re.split(r'(?<!\\):', line)]


def nm(args, timeout=20):
    if not shutil.which('nmcli'):
        raise KalebError('NetworkManager (nmcli) is not available on this system')
    code, out = run_args(['nmcli'] + args, timeout=timeout)
    if code != 0:
        raise KalebError(out.splitlines()[-1] if out else 'nmcli failed')
    return out


def parse_when(text):
    """Parse a human time phrase into an epoch timestamp (or None)."""
    t = text.strip().lower()
    now = time.time()
    t = re.sub(r'^(to|at|back|the)\s+', '', t)
    if t in ('now', 'today'):
        return now if t == 'now' else time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
    if t == 'yesterday':
        lt = time.localtime(now - 86400)
        return time.mktime(lt[:3] + (23, 59, 59, 0, 0, -1))
    m = re.match(r'^(\d+(?:\.\d+)?)\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)(?:\s+ago)?$', t)
    if m:
        n, u = float(m.group(1)), m.group(2)[0]
        return now - n * {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}[u]
    m = re.match(r'^(\d{1,2}):(\d{2})\s*(am|pm)?$', t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if m.group(3) == 'pm' and h < 12: h += 12
        if m.group(3) == 'am' and h == 12: h = 0
        lt = time.localtime(now)
        ts = time.mktime(lt[:3] + (h, mi, 0, 0, 0, -1))
        return ts if ts <= now else ts - 86400
    m = re.match(r'^(\d{1,2})\s*(am|pm)$', t)
    if m:
        return parse_when(f'{m.group(1)}:00 {m.group(2)}')
    return None


# ---------- install modules into an interpreter ----------
def install(interp, session):
    stream = session.stream

    def ev_to_map(e):
        return {'id': e['id'], 'ts': e['ts'], 'kind': e['kind'], 'text': e['text'] or '',
                'ref': e['ref'] if e['ref'] is not None else 0}

    def emit(kind, text='', ref=None):
        try:
            e = stream.emit(kind, text, ref=ref)
        except Exception as ex:
            raise KalebError(str(ex))
        return e['id'] if e else 0

    def fork(name):
        try:
            return stream.fork(name)
        except ValueError as ex:
            raise KalebError(str(ex))

    def switch(name):
        try:
            return stream.switch(name)
        except ValueError as ex:
            raise KalebError(str(ex))

    def void(i):
        try:
            return stream.emit('void', '', ref=int(i))['id']
        except Exception as ex:
            raise KalebError(str(ex))

    def undo():
        try:
            e = stream.undo()
        except Exception as ex:
            raise KalebError(str(ex))
        return KSome(ev_to_map(e)) if e else NONE

    interp.register_module('Stream', {
        'emit': Builtin('emit', emit),
        'of': Builtin('of', lambda k: [ev_to_map(e) for e in stream.of(k)]),
        'search': Builtin('search', lambda q: [ev_to_map(e) for e in stream.search(q)]),
        'recent': Builtin('recent', lambda n: [ev_to_map(e) for e in
                          [x for x in stream.visible() if x['kind'] not in ('void',)][-n:]]),
        'rewindTo': Builtin('rewindTo', lambda ts: stream.rewind_to(float(ts))),
        'now': Builtin('now', stream.now),
        'isPast': Prop(lambda: stream.cursor is not None),
        'cursor': Prop(lambda: NONE if stream.cursor is None else KSome(stream.cursor)),
        'branch': Prop(lambda: stream.branch),
        'branches': Prop(lambda: list(stream.branches.keys())),
        'fork': Builtin('fork', fork),
        'switch': Builtin('switch', switch),
        'void': Builtin('void', void),
        'undo': Builtin('undo', undo),
        'count': Prop(lambda: len(stream.visible())),
    })

    def when_parse(s):
        ts = parse_when(s)
        return NONE if ts is None else KSome(ts)

    interp.register_module('Time', {
        'now': Prop(time.time),
        'nowMillis': Prop(lambda: int(time.time() * 1000)),
        'ago': Builtin('ago', ago),
        'clock': Builtin('clock', lambda ts: time.strftime('%H:%M:%S', time.localtime(ts))),
        'format': Builtin('format', lambda ts, f: time.strftime(f, time.localtime(ts))),
        'parse': Builtin('parse', when_parse),
        'duration': Builtin('duration', human_duration),
        'date': Prop(lambda: time.strftime('%A, %d %B %Y')),
        'time': Prop(lambda: time.strftime('%H:%M')),
    })

    def read(path):
        path = os.path.expanduser(path)
        try:
            with open(path, errors='replace') as f:
                return f.read(20000)
        except OSError as ex:
            raise KalebError(f'cannot read {path}: {ex.strerror}')

    def poweroff(reboot=False):
        cmd = 'reboot' if reboot else 'poweroff'
        session.request_power(cmd)
        return None

    mem = lambda: mem_info()
    interp.register_module('Sys', {
        'hostname': Prop(socket.gethostname),
        'kernel': Prop(lambda: os.uname().release),
        'uptime': Prop(uptime_seconds),
        'cpu': Prop(cpu_fraction),
        'memUsedMB': Prop(lambda: mem()[0]),
        'memTotalMB': Prop(lambda: mem()[1]),
        'diskUsedMB': Prop(lambda: disk_info()[0]),
        'diskTotalMB': Prop(lambda: disk_info()[1]),
        'load': Prop(lambda: float(_read('/proc/loadavg').split()[0] or 0)),
        'ips': Prop(lambda: [(a, b) for a, b in ip_addresses()]),
        'top': Builtin('top', lambda n=8: [(p[2], p[1], p[0]) for p in top_processes(n)]),
        'sh': Builtin('sh', run_sh),
        'run': Builtin('run', lambda args, t=20: run_args(args, t)[1]),
        'runOk': Builtin('runOk', lambda args, t=20: run_args(args, t)[0] == 0),
        'priv': Builtin('priv', priv),
        'job': Builtin('job', lambda label, steps: session.start_job(label, steps)),
        'pkgJob': Builtin('pkgJob', lambda label, steps, op, pkgs: session.start_job(label, steps, {'op': str(op), 'pkgs': [str(p) for p in pkgs]})),
        'online': Prop(is_online),
        'isRoot': Prop(lambda: os.geteuid() == 0),
        'read': Builtin('read', read),
        'poweroff': Builtin('poweroff', lambda: poweroff(False)),
        'reboot': Builtin('reboot', lambda: poweroff(True)),
        'user': Prop(lambda: os.environ.get('USER', 'kaleb')),
        'isLive': Prop(lambda: os.path.exists('/run/live') or os.path.exists('/lib/live')),
    })

    def wifi_scan():
        out = nm(['-t', '-f', 'IN-USE,SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list', '--rescan', 'yes'], 25)
        seen, rows = set(), []
        for line in out.splitlines():
            p = nm_split(line)
            if len(p) < 4 or not p[1] or p[1] in seen:
                continue
            seen.add(p[1])
            rows.append((p[1], int(p[2] or 0), p[3] or 'open', p[0] == '*'))
        rows.sort(key=lambda r: -r[1])
        return rows

    def wifi_connect(ssid, pw=''):
        args = ['dev', 'wifi', 'connect', ssid] + (['password', pw] if pw else [])
        nm(args, 60)
        return True

    def devices():
        out = nm(['-t', '-f', 'DEVICE,TYPE,STATE,CONNECTION', 'dev'])
        return [tuple(nm_split(l)[:4]) for l in out.splitlines() if l and not l.startswith('lo:')]

    def radio(on):
        nm(['radio', 'wifi', 'on' if on else 'off'])
        return on

    interp.register_module('Net', {
        'wifiScan': Builtin('wifiScan', wifi_scan),
        'wifiConnect': Builtin('wifiConnect', wifi_connect),
        'devices': Prop(devices),
        'disconnect': Builtin('disconnect', lambda dev: nm(['dev', 'disconnect', dev])),
        'connect': Builtin('connect', lambda dev: nm(['dev', 'connect', dev], 45)),
        'wifiRadio': Builtin('wifiRadio', radio),
        'online': Prop(is_online),
        'ips': Prop(lambda: [(a, b) for a, b in ip_addresses()]),
        'dns': Prop(lambda: [l.split()[1] for l in _read('/etc/resolv.conf').splitlines()
                             if l.startswith('nameserver') and len(l.split()) > 1]),
    })

    interp.register_module('UI', {
        'theme': Builtin('theme', session.set_theme),
        'themes': Prop(lambda: list(session.THEMES)),
    })

    interp.register('Card', Builtin('Card', lambda t, b='': Card(t, b)))
    interp.register('Table', Builtin('Table', lambda h, r: Table(h, r)))
    interp.register('Bars', Builtin('Bars', lambda r: Bars(r)))
    interp.register('intent', Builtin('intent', session.define_intent))
    from . import things, pkgs, settings
    things.install(interp, session)
    pkgs.install(interp, session)
    settings.install(interp, session)
    from kaleb.circuit import Circuit

    def find_circuit(name):
        c = interp.globals.vars.get(name)
        if c is None:
            for k, v in interp.globals.vars.items():
                if k.lower() == name.lower() and isinstance(v, Circuit):
                    return KSome(v)
        return KSome(c) if isinstance(c, Circuit) else NONE

    # ---- circuits that touch the machine: Sense(...) reads it, Act(...) changes it, only while "live" ----
    import threading
    from kaleb import circuit as C

    def _battery():
        try:
            for d in os.listdir('/sys/class/power_supply'):
                p = '/sys/class/power_supply/' + d + '/capacity'
                if d.startswith('BAT') and os.path.exists(p):
                    return float(open(p).read()) / 100 * 5
        except (OSError, ValueError):
            pass
        return 5.0

    C.SENSORS.update({
        'online': lambda: is_online(1.0),
        'cpu': lambda: cpu_fraction() * 5,
        'memory': lambda: mem_info()[0] / max(mem_info()[1], 1) * 5,
        'battery': _battery,
        'hour': lambda: time.localtime().tm_hour / 24 * 5,
        'minute': lambda: time.localtime().tm_min / 60 * 5,
        'night': lambda: time.localtime().tm_hour >= 22 or time.localtime().tm_hour < 6,
    })

    def _say(on, arg):
        session.stream.emit('system', ('\u2713 ' if on else '\u2717 ') + str(arg or 'circuit signal'))

    def _wifi(on, arg):
        nm(['radio', 'wifi', 'on' if on else 'off'])

    def _run(on, arg):
        if on and arg:
            run_args(['sh', '-c', str(arg)], 30)

    C.ACTIONS.update({'notify': _say, 'wifi': _wifi, 'run': _run})

    live = {}     # circuit name -> (thread, stop event)

    def go_live(c, period=1.0):
        name = c.cname
        if name in live:
            return False
        stop = threading.Event()
        c.reset()
        c.set_live(True)
        c.powered = True

        def loop():
            while not stop.is_set():
                try:
                    c.step()
                except Exception as ex:
                    session.stream.emit('system', f'\u2717 circuit {name} stopped: {ex}')
                    break
                stop.wait(period)
            c.set_live(False)
            live.pop(name, None)

        t = threading.Thread(target=loop, daemon=True)
        live[name] = (t, stop)
        t.start()
        return True

    def stop_live(c):
        item = live.get(c.cname)
        if item:
            item[1].set()
        return bool(item)

    session.live = live

    def prog_edit(name):
        p = session.ensure_program(name)
        if session.on_edit:
            session.on_edit(os.path.basename(p)[:-3])
        return p

    interp.register_module('Programs', {
        'list': Prop(session.list_programs),
        'edit': Builtin('edit', prog_edit),
        'run': Builtin('run', session.run_program),
        'read': Builtin('read', lambda n: open(session.program_path(n)).read()),
        'path': Builtin('path', session.program_path),
        'delete': Builtin('delete', lambda n: os.remove(session.program_path(n)) or True),
        'dir': Prop(session.programs_dir),
    })

    interp.register_module('Kaleb', {
        'circuit': Builtin('circuit', find_circuit),
        'circuits': Prop(lambda: list(interp.circuits)),
        'live': Builtin('live', lambda c: go_live(c)),
        'view': Builtin('view', lambda c: CircuitView(c, c.cname in live)),
        'visual': Prop(lambda: session.visual),
        'setVisual': Builtin('setVisual', lambda b: setattr(session, 'visual', bool(b)) or session.visual),
        'stop': Builtin('stop', lambda c: stop_live(c)),
        'running': Prop(lambda: sorted(live)),
        'eval': Builtin('eval', lambda code: interp.run(code)),
        'version': Prop(lambda: __import__('kaleb').__version__),
        'intents': Prop(lambda: sorted((i.patterns[0], i.help.split(' - ', 1)[-1]) for i in session.intents)),
    })
