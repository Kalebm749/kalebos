"""Spice Ledger: resource management. Real numbers from /proc: CPU, memory, disk, network, power, per-process
accounting, a history you can query, budgets, priorities and automatic policies (renice; kill only if you ask)."""
import json
import os
import threading
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, Bars, mem_info, disk_info, cpu_fraction
from ..stream import home_dir
from .base import NativeApp
from .util import clock

HZ = os.sysconf('SC_CLK_TCK') if hasattr(os, 'sysconf') else 100
PAGE = os.sysconf('SC_PAGE_SIZE') if hasattr(os, 'sysconf') else 4096
NCPU = os.cpu_count() or 1


def read_proc():
    """{pid: (name, jiffies, rss_bytes)}"""
    out = {}
    for pid in os.listdir('/proc'):
        if not pid.isdigit():
            continue
        try:
            with open(f'/proc/{pid}/stat') as f:
                s = f.read()
            name = s[s.index('(') + 1:s.rindex(')')]
            rest = s[s.rindex(')') + 2:].split()
            jif = int(rest[11]) + int(rest[12])
            with open(f'/proc/{pid}/statm') as f:
                rss = int(f.read().split()[1]) * PAGE
            out[int(pid)] = (name, jif, rss)
        except (OSError, ValueError, IndexError):
            continue
    return out


def net_bytes():
    rx = tx = 0
    try:
        for line in open('/proc/net/dev').read().splitlines()[2:]:
            name, data = line.split(':')
            if name.strip() == 'lo':
                continue
            f = data.split()
            rx, tx = rx + int(f[0]), tx + int(f[8])
    except (OSError, ValueError, IndexError):
        pass
    return rx, tx


def total_jiffies():
    try:
        return sum(int(x) for x in open('/proc/stat').readline().split()[1:])
    except (OSError, ValueError):
        return 0


class App(NativeApp):
    name = 'Spice'
    module = 'Spice'
    summary = 'The resource ledger: CPU, memory, disk, network and power, per-process accounting, history, budgets, priorities and automatic policies.'
    capabilities = ['cpu', 'memory', 'disk', 'network', 'power', 'processes', 'budget', 'priority', 'monitor', 'resources']
    permissions = ['stream.read', 'stream.write', 'system']

    def __init__(self, session):
        super().__init__(session)
        self.prev = None
        self.history = []                 # in-memory ring of samples (also appended to spice.jsonl)
        self.over = {}                    # (name, kind) -> consecutive samples over budget
        self.last = None

    # ---- sampling ----
    def sample(self):
        procs = read_proc()
        tj = total_jiffies()
        rx, tx = net_bytes()
        top = []
        cpu_total = cpu_fraction()
        if self.prev:
            pj, pprocs, prx, ptx, pt = self.prev
            dj = max(tj - pj, 1)
            for pid, (n, jif, rss) in procs.items():
                before = pprocs.get(pid)
                pct = ((jif - before[1]) / dj * NCPU * 100) if before else 0.0
                top.append({'pid': pid, 'name': n, 'cpu': round(pct, 1), 'rss_mb': round(rss / 1048576, 1)})
            dt = max(time.time() - pt, 0.001)
            net = ((rx - prx) / dt, (tx - ptx) / dt)
        else:
            net = (0.0, 0.0)
            top = [{'pid': p, 'name': n, 'cpu': 0.0, 'rss_mb': round(r / 1048576, 1)} for p, (n, j, r) in procs.items()]
        self.prev = (tj, procs, rx, tx, time.time())
        used, total = mem_info()
        du, dt_ = disk_info()
        from ..settings import battery
        b = battery()
        top.sort(key=lambda x: (-x['cpu'], -x['rss_mb']))
        s = {'ts': time.time(), 'cpu': round(cpu_total * 100, 1), 'mem_used': used, 'mem_total': total, 'disk_used': du, 'disk_total': dt_,
             'rx_bps': round(net[0]), 'tx_bps': round(net[1]), 'battery': b[0] if b else None,
             'top': top[:12], 'procs': len(procs)}
        self.last = s
        self.history.append(s)
        self.history = self.history[-720:]
        try:
            with open(os.path.join(home_dir(), 'spice.jsonl'), 'a') as f:
                f.write(json.dumps({k: v for k, v in s.items() if k != 'top'}) + '\n')
        except OSError:
            pass
        self.enforce(top)
        return s

    def load_history(self):
        p = os.path.join(home_dir(), 'spice.jsonl')
        try:
            lines = open(p).read().splitlines()[-2000:]
            hist = [json.loads(l) for l in lines]
            open(p, 'w').write('\n'.join(json.dumps(h) for h in hist[-2000:]) + '\n')       # keep it bounded
            return hist
        except (OSError, ValueError):
            return []

    # ---- budgets & policies ----
    def cfg(self):
        return self.load_state({'budgets': {}, 'priority': {}, 'policy': True})

    def enforce(self, procs):
        cfg = self.cfg()
        by_name = {}
        for p in procs:
            by_name.setdefault(p['name'], []).append(p)
        for name, b in cfg['budgets'].items():
            ps = by_name.get(name, [])
            cpu = sum(p['cpu'] for p in ps)
            mem = sum(p['rss_mb'] for p in ps)
            for kind, used, limit in (('cpu', cpu, b.get('cpu')), ('memory', mem, b.get('memory'))):
                if limit is None:
                    continue
                k = (name, kind)
                if used > limit:
                    self.over[k] = self.over.get(k, 0) + 1
                    if self.over[k] == 3:                    # three samples in a row: act once, say so
                        act = self.act_on(ps, kind, b)
                        self.publish('budget-exceeded', f'{name} {kind} {used:.0f} > {limit}', name=name, resource=kind, used=used, limit=limit, action=act)
                        self.stream.emit('system', f'⚠ {name} is over its {kind} budget ({used:.0f} > {limit}): {act}', force=True)
                else:
                    self.over[k] = 0
        for name, pr in cfg['priority'].items():
            for p in by_name.get(name, []):
                self.set_nice(p['pid'], pr)

    def act_on(self, ps, kind, b):
        if b.get('kill') and kind == 'memory' and ps:
            try:
                os.kill(max(ps, key=lambda p: p['rss_mb'])['pid'], 15)
                return 'asked it to stop (SIGTERM), as the budget says'
            except OSError as e:
                return f'could not stop it: {e}'
        done = 0
        for p in ps:
            done += self.set_nice(p['pid'], 'low')
        return f'lowered priority of {done} process(es)' if done else 'no permission to change priority'

    def set_nice(self, pid, pr):
        want = {'high': -5, 'normal': 0, 'low': 10}.get(pr, pr if isinstance(pr, int) else 0)
        try:
            cur = os.getpriority(os.PRIO_PROCESS, pid)
            if cur == want:
                return 0
            os.setpriority(os.PRIO_PROCESS, pid, want if want > cur or os.geteuid() == 0 else cur)
            return 1
        except (OSError, AttributeError):
            return 0

    def budget(self, name, resource, value, kill=False):
        cfg = self.cfg()
        resource = {'mem': 'memory', 'ram': 'memory'}.get(str(resource), str(resource))
        if resource not in ('cpu', 'memory'):
            raise KalebError('budgets are for cpu (percent of one core) or memory (MB)')
        b = cfg['budgets'].setdefault(str(name), {})
        b[resource] = float(value)
        if kill:
            b['kill'] = True
        self.save_state(cfg)
        self.publish('budget-set', f'{name} {resource} {value}', name=str(name), resource=resource, limit=float(value))
        return Card('Budget set', f"{name}: {resource} ≤ {value}{'%' if resource == 'cpu' else ' MB'}" + ('  (will be stopped if over)' if kill else '  (will be slowed if over)'))

    def prioritize(self, name, level):
        if str(level) not in ('high', 'low', 'normal'):
            raise KalebError('priority is high, normal or low')
        cfg = self.cfg()
        cfg['priority'][str(name)] = str(level)
        self.save_state(cfg)
        self.publish('priority-set', f'{name} {level}', name=str(name), level=str(level))
        return Card('Priority set', f"{name}: {level}" + ('  (raising needs root; will apply when permitted)' if level == 'high' and os.geteuid() != 0 else ''))

    def budgets(self):
        cfg = self.cfg()
        rows = [[n, str(b.get('cpu', '-')), str(b.get('memory', '-')), 'stop' if b.get('kill') else 'slow'] for n, b in cfg['budgets'].items()]
        rows += [[n, 'priority', p, ''] for n, p in cfg['priority'].items()]
        return Table(['process', 'cpu %', 'mem MB', 'if over'], rows) if rows else Card('No budgets', 'Try:  spice budget firefox cpu 50   ·   spice budget chrome memory 800')

    # ---- views ----
    def resources(self):
        s = self.last or self.sample()
        return {'cpu': s['cpu'], 'memory_used_mb': s['mem_used'], 'memory_total_mb': s['mem_total'], 'disk_used_mb': s['disk_used'],
                'disk_total_mb': s['disk_total'], 'rx_bps': s['rx_bps'], 'tx_bps': s['tx_bps'], 'battery': s['battery'] if s['battery'] is not None else -1,
                'processes': s['procs']}

    def overview(self):
        s = self.last or self.sample()
        rows = [('cpu', s['cpu'] / 100, f"{s['cpu']:.0f}%"), ('memory', s['mem_used'] / max(s['mem_total'], 1), f"{s['mem_used']} / {s['mem_total']} MB"),
                ('disk', s['disk_used'] / max(s['disk_total'], 1), f"{s['disk_used'] // 1024} / {s['disk_total'] // 1024} GB")]
        if s['battery'] is not None:
            rows.append(('power', s['battery'] / 100, f"{s['battery']}%"))
        top = [[p['name'], str(p['pid']), f"{p['cpu']:.1f}", f"{p['rss_mb']:.0f}"] for p in s['top'][:6]]
        net = f"network  ↓ {s['rx_bps'] / 1024:.1f} KB/s   ↑ {s['tx_bps'] / 1024:.1f} KB/s"
        return [Bars(rows), Card(net, ''), Table(['process', 'pid', 'cpu %', 'mem MB'], top)]

    def processes(self, n=15):
        s = self.last or self.sample()
        s2 = self.sample() if len(self.history) < 2 else s
        rows = [[p['name'], str(p['pid']), f"{p['cpu']:.1f}", f"{p['rss_mb']:.0f}"] for p in s2['top'][:int(n)]]
        return Table(['process', 'pid', 'cpu %', 'mem MB'], rows)

    def memory_map(self):
        s = self.last or self.sample()
        by = {}
        for p in read_proc().values():
            by[p[0]] = by.get(p[0], 0) + p[2] / 1048576
        top = sorted(by.items(), key=lambda x: -x[1])[:10]
        mx = top[0][1] if top else 1
        return Bars([(n, v / mx, f'{v:.0f} MB') for n, v in top])

    def history_view(self, minutes=30):
        cut = time.time() - float(minutes) * 60
        h = [x for x in (self.history or self.load_history()) if x['ts'] >= cut]
        if len(h) < 2:
            return Card('Not enough history yet', 'The ledger samples every few seconds while KalebOS runs. Check back shortly.')
        n = min(len(h), 24)
        step = len(h) / n
        pick = [h[int(i * step)] for i in range(n)]
        spark = lambda vals, top: ''.join(' ▁▂▃▄▅▆▇█'[min(8, int(v / top * 8))] for v in vals)
        cpu = [x['cpu'] for x in pick]
        mem = [x['mem_used'] / max(x['mem_total'], 1) * 100 for x in pick]
        return Card(f'Last {minutes} minutes  ({len(h)} samples)',
                    f"cpu     {spark(cpu, 100)}  now {cpu[-1]:.0f}%  peak {max(x['cpu'] for x in h):.0f}%\n"
                    f"memory  {spark(mem, 100)}  now {mem[-1]:.0f}%  peak {max(x['mem_used'] / max(x['mem_total'], 1) * 100 for x in h):.0f}%")

    def api(self):
        return {'resources': Prop(self.resources), 'processes': Builtin('processes', lambda n=10: [{'name': p['name'], 'pid': p['pid'], 'cpu': p['cpu'], 'memory_mb': p['rss_mb']} for p in (self.last or self.sample())['top'][:int(n)]]),
                'history': Builtin('history', lambda m=30: [{'ts': x['ts'], 'cpu': x['cpu'], 'memory': x['mem_used']} for x in self.history if x['ts'] >= time.time() - float(m) * 60]),
                'budget': Builtin('budget', lambda n, r, v: self.budget(n, r, v)), 'prioritize': Builtin('prioritize', lambda n, l: self.prioritize(n, l)),
                'sample': Prop(lambda: self.sample() and True)}

    def intents(self):
        return [
            (['spice', 'ledger', 'resources', 'spice ledger'], 'spice - the resource ledger', self.overview),
            (['spice processes', 'processes', 'top'], 'processes - who is using what', self.processes),
            (['spice memory', 'memory map'], 'spice memory - memory by program', self.memory_map),
            (['spice history', 'spice history {m} minutes'], 'spice history [n minutes] - resource use over time', lambda m=None: self.history_view(m or 30)),
            (['spice budget {name} cpu {n}'], 'spice budget <program> cpu <percent> - slow it when over', lambda n, v: self.budget(n, 'cpu', v)),
            (['spice budget {name} memory {n}'], 'spice budget <program> memory <MB>', lambda n, v: self.budget(n, 'memory', v)),
            (['spice budget {name} memory {n} kill'], 'spice budget <program> memory <MB> kill - stop it when over', lambda n, v: self.budget(n, 'memory', v, True)),
            (['spice budgets'], 'spice budgets - the limits you set', self.budgets),
            (['spice prioritize {name} {level}'], 'spice prioritize <program> <high|normal|low>', self.prioritize),
        ]

    def start(self):
        self.history = self.load_history()[-300:]

        def loop():
            time.sleep(1)
            while True:
                try:
                    self.sample()
                except Exception:
                    pass
                time.sleep(5)
        if not os.environ.get('KALEBOS_NO_SAMPLER'):
            threading.Thread(target=loop, daemon=True).start()
