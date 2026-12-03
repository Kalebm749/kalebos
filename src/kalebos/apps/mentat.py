"""Mentat: the computational workspace. Maths, data analysis, diagnostics, process inspection, dependency
analysis, Kaleb execution, circuit simulation and parameter experiments - with real numbers from the machine."""
import ast
import csv
import math
import os
import re
import statistics

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, Bars, run_args, mem_info, disk_info, cpu_fraction, uptime_seconds
from .base import NativeApp

FUNCS = {'sqrt': math.sqrt, 'sin': math.sin, 'cos': math.cos, 'tan': math.tan, 'log': math.log, 'log10': math.log10,
         'exp': math.exp, 'abs': abs, 'round': round, 'min': min, 'max': max, 'sum': sum, 'floor': math.floor, 'ceil': math.ceil,
         'factorial': math.factorial, 'gcd': math.gcd, 'atan': math.atan, 'asin': math.asin, 'acos': math.acos, 'radians': math.radians,
         'degrees': math.degrees, 'hypot': math.hypot, 'mean': statistics.fmean, 'median': statistics.median}
CONSTS = {'pi': math.pi, 'e': math.e, 'tau': math.tau}
OPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b,
       ast.Pow: lambda a, b: a ** b if abs(b) < 1000 else (_ for _ in ()).throw(ValueError('exponent too large')),
       ast.Mod: lambda a, b: a % b, ast.FloorDiv: lambda a, b: a // b}


def safe_eval(expr, names=None):
    """Arithmetic only: numbers, operators, a fixed set of functions and constants. Nothing else can run."""
    names = names or {}

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return -ev(n.operand) if isinstance(n.op, ast.USub) else ev(n.operand)
        if isinstance(n, ast.Name) and n.id in {**CONSTS, **names}:
            return {**CONSTS, **names}[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return FUNCS[n.func.id](*[ev(a) for a in n.args])
        if isinstance(n, (ast.List, ast.Tuple)):
            return [ev(x) for x in n.elts]
        raise ValueError('not arithmetic')
    return ev(ast.parse(str(expr).replace('^', '**').strip(), mode='eval'))


def fmt(x):
    if isinstance(x, float):
        return f'{x:.10g}'
    return str(x)


class App(NativeApp):
    name = 'Mentat'
    summary = 'The computational workspace: maths, statistics, CSV analysis, diagnostics, process inspection, dependency analysis, circuit experiments.'
    capabilities = ['calculate', 'math', 'statistics', 'data', 'diagnose', 'process', 'dependencies', 'experiment', 'sweep', 'compute']
    permissions = ['stream.read', 'files']

    def calc(self, expr):
        try:
            v = safe_eval(expr)
        except ZeroDivisionError:
            raise KalebError('division by zero')
        except (ValueError, SyntaxError, TypeError, OverflowError) as e:
            raise KalebError(f"cannot compute that ({e}). Mentat does arithmetic and functions: {', '.join(sorted(FUNCS)[:10])} ...")
        self.publish('computed', f'{expr} = {fmt(v)}', expression=str(expr)[:100])
        return Card(f'{expr} = {fmt(v)}' if not isinstance(v, list) else str(v), '')

    def stats(self, nums):
        xs = nums if isinstance(nums, list) else [float(x) for x in re.split(r'[\s,]+', str(nums).strip()) if x]
        xs = [float(x) for x in xs]
        if not xs:
            raise KalebError('give some numbers: mentat stats 3 5 8 13')
        rows = [['count', str(len(xs))], ['mean', fmt(statistics.fmean(xs))], ['median', fmt(statistics.median(xs))],
                ['min', fmt(min(xs))], ['max', fmt(max(xs))], ['sum', fmt(sum(xs))]]
        if len(xs) > 1:
            rows.append(['std dev', fmt(statistics.stdev(xs))])
        return Table(['statistic', 'value'], rows)

    def data(self, path):
        from ..things import resolve
        p = resolve(path)
        with open(p, newline='', errors='replace') as f:
            rows = list(csv.reader(f))
        if len(rows) < 2:
            raise KalebError('that file has no data rows')
        head, body = rows[0], rows[1:]
        out = []
        for i, h in enumerate(head):
            col = [r[i] for r in body if i < len(r) and r[i] != '']
            try:
                xs = [float(c) for c in col]
                out.append([h, 'number', f'{len(xs)}', fmt(min(xs)), fmt(statistics.fmean(xs)), fmt(max(xs))])
            except ValueError:
                out.append([h, 'text', f'{len(col)}', f'{len(set(col))} distinct', '', ''])
        return [Card(os.path.basename(p), f'{len(body)} rows, {len(head)} columns'), Table(['column', 'type', 'n', 'min / distinct', 'mean', 'max'], out)]

    def diagnose(self):
        rows = []

        def add(name, ok, evidence):
            rows.append(['✓' if ok is True else '⚠' if ok is None else '✗', name, evidence])
        used, total = mem_info()
        add('memory', used / max(total, 1) < 0.9 or None if used / max(total, 1) >= 0.9 else True, f'{used}/{total} MB used')
        du, dt = disk_info()
        add('disk', du / max(dt, 1) < 0.9 or None if du / max(dt, 1) >= 0.9 else True, f'{du // 1024}/{dt // 1024} GB used')
        try:
            load = os.getloadavg()[0]
            add('load', True if load < (os.cpu_count() or 1) else None, f'{load:.2f} (cpus: {os.cpu_count()})')
        except OSError:
            pass
        code, out = run_args(['systemctl', '--failed', '--no-legend', '--plain'], 8)
        fails = [l.split()[0] for l in out.splitlines() if l.strip() and code == 0]
        if code == 0:
            add('services', not fails or False, 'none failed' if not fails else ', '.join(fails[:4]))
        from ..host import is_online, ip_addresses
        add('network', True if ip_addresses() else None, ', '.join(a for _, a in ip_addresses()) or 'no address')
        add('internet', True if is_online(1.5) else None, 'reachable' if is_online(1.5) else 'unreachable (fine if you are offline on purpose)')
        add('uptime', True, f'{uptime_seconds() / 3600:.1f} h')
        return Table(['', 'check', 'evidence'], rows)

    def process(self, which):
        pid = None
        w = str(which).strip()
        if w.isdigit():
            pid = int(w)
        else:
            for d in os.listdir('/proc'):
                if d.isdigit():
                    try:
                        if open(f'/proc/{d}/comm').read().strip() == w:
                            pid = int(d)
                            break
                    except OSError:
                        pass
        if pid is None or not os.path.exists(f'/proc/{pid}'):
            raise KalebError(f"no process '{w}'")
        st = {}
        try:
            for l in open(f'/proc/{pid}/status'):
                k, _, v = l.partition(':')
                st[k] = v.strip()
            cmd = open(f'/proc/{pid}/cmdline').read().replace('\0', ' ').strip()
            fds = len(os.listdir(f'/proc/{pid}/fd'))
        except OSError as e:
            raise KalebError(f'cannot read process {pid}: {e}')
        kids = [d for d in os.listdir('/proc') if d.isdigit() and _ppid(d) == pid]
        rows = [['name', st.get('Name', '')], ['state', st.get('State', '')], ['parent', st.get('PPid', '')], ['threads', st.get('Threads', '')],
                ['memory', st.get('VmRSS', '?')], ['open files', str(fds)], ['children', ', '.join(kids[:8]) or 'none'], ['command', cmd[:90]]]
        return Table([f'process {pid}', ''], rows)

    def deps(self, pkg):
        from .choam import need_name
        pkg = need_name(pkg)
        code, out = run_args(['apt-cache', 'depends', '--recurse', '--no-recommends', '--no-suggests', '--no-conflicts', '--no-breaks', '--no-replaces', '--no-enhances', pkg], 40)
        if code != 0:
            raise KalebError(f"no package '{pkg}'")
        names = {l.strip() for l in out.splitlines() if l and not l.startswith(' ') and not l.startswith('<')}
        return Card(f'{pkg}: {len(names) - 1} packages in its dependency closure', ', '.join(sorted(names - {pkg})[:40]) + (' ...' if len(names) > 40 else ''))

    def sweep(self, what, part=None, lo=0, hi=5, step=1):
        """Run a circuit while sweeping one input from lo to hi, or evaluate an expression in x."""
        if part is None:
            m = re.match(r'(.+?)\s+for x (?:from )?(-?[\d.]+)\s*(?:to|\.\.)\s*(-?[\d.]+)(?: step ([\d.]+))?$', str(what))
            if not m:
                raise KalebError('try:  mentat sweep x*x for x from 1 to 5   or   mentat sweep <circuit> <part> 0 5 1')
            expr, a, b, st = m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4) or 1)
            rows, x = [], a
            while x <= b + 1e-9 and len(rows) < 200:
                rows.append([fmt(x), fmt(safe_eval(expr, {'x': x}))])
                x += st
            return Table(['x', expr], rows)
        c = self.session.interp.globals.vars.get(str(what))
        if c is None or not hasattr(c, 'comps'):
            raise KalebError(f"no circuit '{what}'")
        tgt = next((k for k in c.comps if k.name == str(part)), None)
        if tgt is None:
            raise KalebError(f"no part '{part}' in {what}")
        obs = [k for k in c.comps if k.kind in ('Lamp', 'Out', 'Probe')]
        rows, v = [], float(lo)
        while v <= float(hi) + 1e-9 and len(rows) < 100:
            c.reset()
            c.at(0, tgt, v)
            c.run(16)
            rows.append([f'{v:g}'] + [f'{k.out:g}' for k in obs])
            v += float(step)
        c.reset()
        self.publish('experiment-run', f'{what}.{part} {lo}..{hi}', circuit=str(what))
        return Table([f'{part} (V)'] + [k.name for k in obs], rows)

    def sweep_line(self, line):
        m = re.match(r'^(\w+)\s+(\w+)\s+(-?[\d.]+)\s+(-?[\d.]+)(?:\s+(-?[\d.]+))?$', str(line).strip())
        if m:
            return self.sweep(m.group(1), m.group(2), m.group(3), m.group(4), m.group(5) or 1)
        return self.sweep(line)

    def run_code(self, code):
        with self.session.interp_lock:
            v = self.session.interp.run(str(code))
        return v if v is not None else 'ok'

    def api(self):
        return {'calc': Builtin('calc', lambda e: safe_eval(e)), 'stats': Builtin('stats', lambda xs: {k: float(v) if k != 'count' else int(v) for k, v in zip(('count', 'mean', 'median', 'min', 'max'), [len(xs), statistics.fmean(xs), statistics.median(xs), min(xs), max(xs)])}),
                'diagnose': Prop(self.diagnose), 'process': Builtin('process', lambda w: self.process(w)),
                'deps': Builtin('deps', lambda p: self.deps(p)), 'sweep': Builtin('sweep', lambda c, p, lo, hi, st=1: self.sweep(c, p, lo, hi, st))}

    def intents(self):
        return [
            (['mentat', 'workspace'], 'mentat - computational workspace', lambda: Card('Mentat', 'Compute, analyse, diagnose.\n\n  calc 2^10 + sqrt(144)\n  mentat stats 3 5 8 13\n  mentat data sales.csv\n  mentat diagnose\n  mentat process <pid|name>\n  mentat deps htop\n  mentat sweep x*x for x from 1 to 5\n  mentat sweep Flashlight switch 0 5 1\n  mentat run <kaleb code>')),
            (['calc {expr}', 'calculate {expr}', 'mentat calc {expr}'], 'calc <expression> - arithmetic and functions', self.calc),
            (['mentat stats {nums}'], 'mentat stats <numbers>', self.stats),
            (['mentat data {path}'], 'mentat data <file.csv> - analyse a CSV in ~/things', self.data),
            (['mentat diagnose', 'diagnose', 'health check'], 'diagnose - system health with evidence', self.diagnose),
            (['mentat process {w}', 'inspect process {w}'], 'mentat process <pid|name> - inspect one', self.process),
            (['mentat deps {pkg}'], 'mentat deps <package> - dependency closure', self.deps),
            (['mentat sweep {what}'], 'mentat sweep x*x for x from 1 to 5   |   mentat sweep <circuit> <part> <from> <to> [step]', self.sweep_line),
            (['mentat sim {name}'], 'mentat sim <circuit> - simulate', lambda n: self.session.apps['oracle'].simulate(n)),
            (['mentat run {code}'], 'mentat run <kaleb code>', self.run_code),
        ]


def _ppid(d):
    try:
        s = open(f'/proc/{d}/stat').read()
        return int(s[s.rindex(')') + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return -1
