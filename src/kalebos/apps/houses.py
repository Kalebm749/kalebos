"""Houses: who may do what. Grants for applications, trust levels, quotas, an audit trail and *real* isolation
(Linux user/pid/net/mount namespaces, dropped capabilities, no_new_privs, resource limits). Nothing here is
simulated: `houses sandbox` really runs a program inside unshare+setpriv, and `houses processes` reads the
kernel's own view of every process."""
import grp
import os
import pwd
import re
import shlex
import shutil
import subprocess

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table
from .base import NativeApp, PERMISSIONS
from .util import clock

NS = ['user', 'pid', 'net', 'mnt', 'uts', 'ipc', 'cgroup']
TRUST = ('trusted', 'normal', 'untrusted')


def cap_names(hexmask):
    try:
        m = int(hexmask, 16)
    except ValueError:
        return []
    if m == 0:
        return []
    if shutil.which('capsh'):
        try:
            out = subprocess.run(['capsh', '--decode=%x' % m], capture_output=True, text=True, timeout=3).stdout.strip()
            return [c for c in out.split('=', 1)[-1].split(',') if c] if '=' in out else []
        except Exception:
            pass
    return ['(%d capabilities)' % bin(m).count('1')]


def proc_info(pid):
    d = {'pid': pid}
    try:
        for line in open(f'/proc/{pid}/status'):
            k, _, v = line.partition(':')
            d[k] = v.strip()
        d['exe'] = os.path.basename(os.readlink(f'/proc/{pid}/exe')) if os.access(f'/proc/{pid}/exe', os.R_OK) else d.get('Name', '?')
        d['ns'] = {n: os.readlink(f'/proc/{pid}/ns/{n}') for n in NS if os.path.exists(f'/proc/{pid}/ns/{n}')}
    except (OSError, ValueError):
        return None
    return d


class App(NativeApp):
    name = 'Houses'
    summary = 'Who may do what: application permissions, trust, quotas, audit, and real Linux isolation (namespaces, capabilities, no_new_privs).'
    capabilities = ['permissions', 'security', 'sandbox', 'isolation', 'audit', 'trust', 'quota', 'policy', 'users', 'capabilities', 'namespaces']
    permissions = ['stream.read', 'system']

    # ---- policy store ----
    def st(self):
        s = self.load_state({})
        s.setdefault('grants', {})
        s.setdefault('trust', {})
        s.setdefault('quota', {})
        s.setdefault('links', [])      # inter-app policies: {'from','to','deny'}
        return s

    def native(self, app):
        return str(app).lower() in self.session.apps

    # ---- the interface Session.require uses ----
    def allows(self, app, perm):
        a = str(app)
        s = self.st()
        if s['trust'].get(a.lower()) == 'untrusted' and perm not in s['grants'].get(a.lower(), []):
            return False
        if self.native(a):
            return perm not in s['grants'].get(a.lower() + '!', [])
        g = s['grants'].get(a.lower(), [])
        return perm in g or '*' in g

    def granted(self, app):
        a = str(app).lower()
        return set(self.st()['grants'].get(a, []))

    def link_allowed(self, src, dst):
        return not any(l['from'] in (src, '*') and l['to'] in (dst, '*') for l in self.st()['links'])

    # ---- grants ----
    def check_perm(self, perm):
        if perm not in PERMISSIONS and perm != '*':
            raise KalebError(f"unknown permission '{perm}'. Known: " + ', '.join(PERMISSIONS))

    def allow(self, app, perm):
        perm = str(perm)
        self.check_perm(perm)
        s = self.st()
        a = str(app).lower()
        if self.native(a):
            s['grants'].setdefault(a + '!', [])
            s['grants'][a + '!'] = [p for p in s['grants'][a + '!'] if p != perm]
        else:
            g = s['grants'].setdefault(a, [])
            if perm not in g:
                g.append(perm)
        self.save_state(s)
        self.publish('granted', f'{app} may {perm}', app=a, perm=perm)
        return Card('Granted', f'{app} may now: {perm} ({PERMISSIONS.get(perm, "everything")})')

    def revoke(self, app, perm):
        perm = str(perm)
        self.check_perm(perm)
        s = self.st()
        a = str(app).lower()
        if self.native(a):
            d = s['grants'].setdefault(a + '!', [])
            if perm not in d:
                d.append(perm)
        else:
            s['grants'][a] = [p for p in s['grants'].get(a, []) if p != perm]
        self.save_state(s)
        self.publish('revoked', f'{app} may not {perm}', app=a, perm=perm)
        return Card('Revoked', f'{app} can no longer: {perm}')

    def trust(self, app, level):
        level = str(level).lower()
        if level not in TRUST:
            raise KalebError('trust level is one of: ' + ', '.join(TRUST))
        s = self.st()
        s['trust'][str(app).lower()] = level
        self.save_state(s)
        self.publish('trust', f'{app} is {level}', app=str(app).lower(), level=level)
        return f"{app} is now {level}." + (' It can only use permissions granted explicitly.' if level == 'untrusted' else '')

    def quota(self, app, seconds, mb):
        s = self.st()
        s['quota'][str(app).lower()] = {'seconds': int(seconds), 'mb': int(mb)}
        self.save_state(s)
        self.publish('quota', f'{app}: {seconds}s, {mb}MB', app=str(app).lower())
        return f"Sandboxed runs of {app} get at most {seconds} s of CPU and {mb} MB of memory."

    def policy(self, src, dst, deny=True):
        s = self.st()
        s['links'] = [l for l in s['links'] if not (l['from'] == src.lower() and l['to'] == dst.lower())]
        if deny:
            s['links'].append({'from': src.lower(), 'to': dst.lower(), 'deny': True})
        self.save_state(s)
        self.publish('policy', f"{src} → {dst} {'denied' if deny else 'allowed'}", src=src, dst=dst)
        return f"{src} → {dst}: {'denied' if deny else 'allowed'}."

    # ---- views ----
    def overview(self):
        s = self.st()
        rows = []
        for e in self.session.registry.entries():
            a = e['name'].lower()
            native = e['kind'] == 'native'
            denied = s['grants'].get(a + '!', [])
            g = s['grants'].get(a, [])
            rows.append([e['name'], e['kind'], s['trust'].get(a, 'normal'),
                         ('all but ' + ', '.join(denied)) if native and denied else 'all' if native else ', '.join(g) or 'nothing',
                         ', '.join(e['permissions']) or '-'])
        return [Table(['app', 'kind', 'trust', 'may', 'asks for'], rows),
                Card('How this works', 'Native apps hold what they ask for. Apps you write start with nothing; grant with  allow <app> <permission>. '
                     'Refusals and grants are in  houses audit.')]

    def audit(self):
        rows = []
        for e in self.stream.visible():
            d = e.get('data') or {}
            if e['kind'] == 'audit':
                rows.append([clock(e['ts'], True), 'check', e['text']])
            elif e['kind'] == 'event' and d.get('source') == 'houses':
                rows.append([clock(e['ts'], True), d.get('type'), e['text']])
        return Table(['when', 'what', 'detail'], rows[-30:]) if rows else Card('Nothing audited yet', 'Permission checks by apps and every grant or revoke are recorded here.')

    def users(self):
        rows = []
        for p in pwd.getpwall():
            if p.pw_uid == 0 or p.pw_uid >= 1000 and p.pw_uid < 65000:
                gs = [g.gr_name for g in grp.getgrall() if p.pw_name in g.gr_mem]
                rows.append([p.pw_name, p.pw_uid, p.pw_shell.rsplit('/', 1)[-1], ', '.join(gs[:6]) or '-'])
        me = pwd.getpwuid(os.getuid()).pw_name
        return [Table(['user', 'uid', 'shell', 'groups'], rows), Card('You are', f'{me} (uid {os.getuid()}), ' + ('root' if os.getuid() == 0 else 'unprivileged'))]

    def processes(self, n=15):
        init = proc_info(1)
        out = []
        for pid in sorted(int(x) for x in os.listdir('/proc') if x.isdigit()):
            i = proc_info(pid)
            if not i or i['Name'].startswith('kworker'):
                continue
            caps = cap_names(i.get('CapEff', '0'))
            iso = [k for k, v in i['ns'].items() if init and init['ns'].get(k) != v and k != 'cgroup']
            out.append((len(caps), pid, i, caps, iso))
        out.sort(key=lambda x: (-x[0], x[1]))
        rows = [[p, i['Name'], i['Uid'].split()[0], 'all' if len(c) > 30 else ', '.join(c[:3]) + ('…' if len(c) > 3 else '') or 'none',
                 i.get('NoNewPrivs', '?') == '1' and 'yes' or 'no', ','.join(iso) or '-'] for _, p, i, c, iso in out[:n]]
        return Table(['pid', 'name', 'uid', 'capabilities', 'no_new_privs', 'own namespaces'], rows)

    def inspect(self, pid):
        i = proc_info(int(pid))
        if not i:
            raise KalebError(f'no process {pid}')
        caps = cap_names(i.get('CapEff', '0'))
        init = proc_info(1) or {'ns': {}}
        lines = [f"{i['Name']}  (pid {pid})", f"uid/gid:  {i['Uid'].split()[0]}/{i['Gid'].split()[0]}",
                 f"capabilities: {'none' if not caps else ', '.join(caps)}", f"no_new_privs: {i.get('NoNewPrivs', '?')}   seccomp: {i.get('Seccomp', '?')}"]
        lines += [f"namespace {k}: " + ('shared with init' if init['ns'].get(k) == v else 'ISOLATED') for k, v in i['ns'].items()]
        return Card(f"Process {pid}", '\n'.join(lines))

    def caps_here(self):
        i = proc_info(os.getpid())
        return cap_names(i.get('CapEff', '0')) if i else []

    # ---- real isolation ----
    def sandbox_cmd(self, argv, net=False, mb=512, seconds=60):
        if not shutil.which('unshare') or not shutil.which('setpriv'):
            raise KalebError('sandboxing needs util-linux (unshare, setpriv)')
        cmd = ['timeout', str(int(seconds)), 'unshare', '--user', '--map-root-user', '--pid', '--fork', '--mount-proc', '--ipc', '--uts']
        if not net:
            cmd.append('--net')
        cmd += ['setpriv', '--no-new-privs', '--bounding-set', '-all', '--inh-caps', '-all']
        return ['prlimit', f'--as={int(mb) * 1048576}'] + cmd + argv if shutil.which('prlimit') else cmd + argv

    def sandbox(self, cmdline, app=None):
        self.require('exec')
        argv = shlex.split(str(cmdline))
        if not argv:
            raise KalebError('sandbox what? houses sandbox <command>')
        q = self.st()['quota'].get((app or '').lower(), {})
        full = self.sandbox_cmd(argv, net=False, mb=q.get('mb', 512), seconds=q.get('seconds', 60))
        try:
            r = subprocess.run(full, capture_output=True, text=True, timeout=q.get('seconds', 60) + 5)
        except subprocess.TimeoutExpired:
            raise KalebError('the sandboxed program exceeded its time quota')
        out = (r.stdout + r.stderr).strip()
        self.publish('sandboxed', f"{argv[0]} exit {r.returncode}", cmd=argv[0], code=r.returncode)
        if r.returncode != 0 and 'unshare' in out:
            return Card('Sandbox unavailable here', out[:300] + '\nThis kernel may forbid unprivileged user namespaces (kernel.unprivileged_userns_clone).')
        return Card('Sandboxed: ' + ' '.join(argv)[:50], (out[-1200:] or '(no output)') + f'\n\nexit {r.returncode} · own user/pid/net/mount namespaces · no capabilities · no_new_privs')

    def prove(self):
        """Run `id`, capability and network checks *inside* a sandbox so you can see the isolation is real."""
        script = "echo uid=$(id -u); grep CapEff /proc/self/status; echo net=$(tail -n +3 /proc/net/dev | cut -d: -f1 | tr -d ' ' | tr '\\n' ' '); echo pid1=$(cat /proc/1/comm)"
        return self.sandbox('sh -c ' + shlex.quote(script))

    def api(self):
        return {'allows': Builtin('allows', lambda a, p: self.allows(str(a), str(p))),
                'granted': Builtin('granted', lambda a: sorted(self.granted(a))),
                'grant': Builtin('grant', lambda a, p: self.allow(a, p) and True),
                'revoke': Builtin('revoke', lambda a, p: self.revoke(a, p) and True),
                'overview': Prop(self.overview)}

    def start(self):
        self.session.houses = self

    def intents(self):
        return [
            (['houses', 'permissions', 'who can do what'], 'houses - permissions, trust and isolation', self.overview),
            (['allow {app} {perm}', 'grant {app} {perm}'], 'allow <app> <permission> - grant an app a permission', self.allow),
            (['revoke {app} {perm}'], 'revoke <app> <permission>', self.revoke),
            (['houses trust {app} {level}'], 'houses trust <app> trusted|normal|untrusted', self.trust),
            (['houses quota {app} {seconds} {mb}'], 'houses quota <app> <seconds> <MB> - limits for sandboxed runs', self.quota),
            (['houses deny {src} to {dst}'], 'houses deny <app> to <app> - inter-app policy', lambda src, dst: self.policy(src, dst, True)),
            (['houses permit {src} to {dst}'], 'houses permit <app> to <app>', lambda src, dst: self.policy(src, dst, False)),
            (['houses audit', 'audit'], 'houses audit - every check, grant and refusal', self.audit),
            (['houses users'], 'houses users - real users and groups', self.users),
            (['houses processes'], 'houses processes - capabilities and namespaces of running processes', self.processes),
            (['houses inspect {pid}'], 'houses inspect <pid> - what one process may do', self.inspect),
            (['houses sandbox {cmd}', 'sandbox {cmd}'], 'houses sandbox <command> - run in real namespaces with no capabilities', self.sandbox),
            (['houses prove'], 'houses prove - show the sandbox is real from inside', self.prove),
        ]
