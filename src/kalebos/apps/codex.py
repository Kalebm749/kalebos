"""Codex: the system configuration reference. Every section reads the real machine (lscpu, /proc, /sys, xrandr, amixer,
systemctl, apt, upower-style battery files) and points at the intent that changes it."""
import os
import re
import shutil
import tarfile
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, run_args, ip_addresses
from ..stream import home_dir
from .base import NativeApp
from .util import clock


def read(p, default=''):
    try:
        return open(p).read().strip()
    except OSError:
        return default


class App(NativeApp):
    name = 'Codex'
    summary = 'The system reference and settings: hardware, display, audio, network, users, startup services, power, themes, updates, recovery.'
    capabilities = ['settings', 'hardware', 'display', 'audio', 'services', 'startup', 'power', 'battery', 'theme', 'updates', 'recovery', 'backup', 'configuration', 'system information']
    permissions = ['stream.read', 'system', 'files']

    def sudo(self, args, t=60):
        return run_args((['sudo', '-n'] if os.geteuid() != 0 else []) + args, t)

    # ---- sections ----
    def hardware(self):
        cpu = re.search(r'model name\s*:\s*(.+)', read('/proc/cpuinfo'))
        cores = read('/proc/cpuinfo').count('processor\t:')
        mem = re.search(r'MemTotal:\s+(\d+)', read('/proc/meminfo'))
        st = os.statvfs('/')
        rows = [['processor', cpu.group(1) if cpu else '?'], ['cores', cores], ['memory', f'{int(mem.group(1)) // 1024} MB' if mem else '?'],
                ['disk /', f'{st.f_blocks * st.f_frsize // 2**30} GB, {st.f_bavail * st.f_frsize // 2**30} GB free'],
                ['machine', f"{read('/sys/class/dmi/id/sys_vendor', '?')} {read('/sys/class/dmi/id/product_name', '')}".strip()],
                ['firmware', 'UEFI' if os.path.isdir('/sys/firmware/efi') else 'BIOS'],
                ['kernel', os.uname().release], ['virtual machine', 'yes' if 'hypervisor' in read('/proc/cpuinfo') else 'no']]
        pci = run_args(['lspci'], 5)[1].splitlines() if shutil.which('lspci') else []
        if pci:
            rows += [['device', l.split(' ', 1)[-1][:70]] for l in pci[:8]]
        return Table(['part', 'detail'], rows)

    def display(self):
        code, out = run_args(['xrandr', '--current'], 5)
        rows = []
        cur = None
        for l in out.splitlines():
            m = re.match(r'(\S+) connected', l)
            if m:
                cur = m.group(1)
            elif cur and '*' in l and re.match(r'\s+\d+x\d+', l):
                rows.append([cur, l.split()[0], l.split()[1].replace('*', '').replace('+', '') + ' Hz'])
        return Table(['output', 'mode', 'refresh'], rows) if rows else Card('Display', 'No display information (not running under X). Change with:  display 1920x1080')

    def audio(self):
        code, out = run_args(['amixer', 'sget', 'Master'], 4)
        m = re.search(r'\[(\d+)%\].*\[(on|off)\]', out)
        cards = read('/proc/asound/cards') or 'no sound card'
        return Card('Audio', (f'Master volume {m.group(1)}%  ({"muted" if m.group(2) == "off" else "on"})\n' if m else '') + cards + '\nChange with:  volume 60   ·   mute')

    def network(self):
        rows = [[n, a] for n, a in ip_addresses()]
        code, out = run_args(['nmcli', '-t', '-f', 'DEVICE,TYPE,STATE,CONNECTION', 'dev'], 5) if shutil.which('nmcli') else (1, '')
        rows += [['nm', l.replace(':', ' · ')] for l in out.splitlines() if not l.startswith('lo')]
        return Table(['interface', 'detail'], rows) if rows else Card('Network', 'Nothing configured. See:  guild')

    def users(self):
        return self.session.houses.users() if self.session.houses else Card('Users', 'Houses is not running')

    def services(self, all_=False):
        if not shutil.which('systemctl'):
            raise KalebError('systemd is not available here')
        code, out = run_args(['systemctl', 'list-unit-files', '--type=service', '--state=enabled', '--no-legend', '--no-pager'], 8)
        rows = [[l.split()[0].replace('.service', ''), l.split()[1]] for l in out.splitlines() if l.strip()]
        return Table(['starts at boot', 'state'], rows[:40]) if rows else Card('Startup services', 'No enabled services reported.')

    def service(self, name, on):
        self.require('system')
        if not re.fullmatch(r'[A-Za-z0-9_.@\-]{1,60}', str(name)):
            raise KalebError('bad service name')
        code, out = self.sudo(['systemctl', 'enable' if on else 'disable', str(name)], 30)
        if code != 0:
            raise KalebError((out or 'systemctl failed')[:150])
        self.publish('service', f"{name} {'enabled' if on else 'disabled'} at boot", name=str(name), on=on)
        return f"{name} will {'now' if on else 'no longer'} start at boot."

    def power(self):
        base = '/sys/class/power_supply'
        rows = []
        for d in (os.listdir(base) if os.path.isdir(base) else []):
            rows.append([d, read(f'{base}/{d}/type'), (read(f'{base}/{d}/capacity') + '%') if read(f'{base}/{d}/capacity') else '-', read(f'{base}/{d}/status', 'online' if read(f'{base}/{d}/online') == '1' else '-')])
        gov = read('/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor', '(not exposed)')
        return [Table(['supply', 'type', 'charge', 'status'], rows) if rows else Card('Power', 'Mains power; no battery.'), Card('CPU governor', gov + '\nSleep with:  sleep')]

    def themes(self):
        s = self.session
        rows = [[k, '●' if k == s.theme_name else ''] for k in s.THEMES]
        return [Table(['theme', 'now'], rows), Card('Change', 'theme <name>')]

    def updates(self):
        code, out = run_args(['apt', 'list', '--upgradable'], 30)
        lines = [l for l in out.splitlines() if '/' in l and 'Listing' not in l]
        if not lines:
            return Card('Updates', 'Nothing to upgrade (or the package lists are old: choam refresh).')
        return [Table(['package', 'available'], [[l.split('/')[0], l.split()[1]] for l in lines[:25]]), Card('Apply', f'{len(lines)} upgradable. Say:  upgrade')]

    def overview(self):
        rows = [['hardware', 'codex hardware'], ['display', 'codex display'], ['audio', 'codex audio'], ['network', 'codex network'], ['users', 'codex users'],
                ['startup services', 'codex services'], ['power', 'codex power'], ['themes', 'codex themes'], ['updates', 'codex updates'], ['recovery', 'codex recovery']]
        return [Table(['section', 'open with'], rows), Card('Settings you can change', 'keyboard <layout> · timezone <zone> · volume <n> · display <WxH> · theme <name> · autolock <minutes>')]

    # ---- recovery: back up everything that is yours; restore it; safe mode ----
    def backups_dir(self):
        d = os.path.join(home_dir(), 'backups')
        os.makedirs(d, exist_ok=True)
        return d

    def recovery(self):
        d = self.backups_dir()
        files = sorted(os.listdir(d))
        rows = [[f, f'{os.path.getsize(os.path.join(d, f)) // 1024} KB', clock(os.path.getmtime(os.path.join(d, f)), True)] for f in files[-10:]]
        return [Card('Recovery', 'Your Stream, settings, circuits and apps live in ~/.kaleb and ~/things.\n  codex backup          save them\n  codex restore <name>  bring a backup back (current state is saved first)\n  rewind <when>         Tide: go back in time without restoring anything'),
                Table(['backup', 'size', 'made'], rows) if rows else Card('No backups yet', 'codex backup')]

    def backup(self):
        self.require('files')
        name = time.strftime('kalebos-%Y%m%d-%H%M%S.tar.gz')
        path = os.path.join(self.backups_dir(), name)
        home = home_dir()
        with tarfile.open(path, 'w:gz') as t:
            for n in os.listdir(home):
                if n == 'backups':
                    continue
                t.add(os.path.join(home, n), arcname='kaleb/' + n)
        self.publish('backup', name, file=name)
        return Card('Backup saved', f'{name}\n{os.path.getsize(path) // 1024} KB')

    def restore(self, name):
        self.require('files')
        src = os.path.join(self.backups_dir(), os.path.basename(str(name)))
        if not os.path.exists(src):
            raise KalebError("no such backup. List them:  codex recovery")
        self.backup()
        home = home_dir()
        with tarfile.open(src) as t:
            for m in t.getmembers():
                if not m.name.startswith('kaleb/') or '..' in m.name or m.islnk() or m.issym():
                    continue
                m.name = m.name[len('kaleb/'):]
                if m.name:
                    t.extract(m, home)
        self.publish('restore', os.path.basename(src))
        return Card('Restored', f'{os.path.basename(src)}\nRestart the session to reload everything.')

    def api(self):
        return {'hardware': Prop(self.hardware), 'services': Prop(self.services), 'power': Prop(self.power), 'updates': Prop(self.updates),
                'backup': Builtin('backup', lambda: self.backup() and True), 'enable': Builtin('enable', lambda n: self.service(n, True)),
                'disable': Builtin('disable', lambda n: self.service(n, False))}

    def intents(self):
        return [
            (['codex', 'system', 'settings reference'], 'codex - the system reference', self.overview),
            (['codex hardware', 'hardware'], 'codex hardware', self.hardware),
            (['codex display'], 'codex display', self.display),
            (['codex audio'], 'codex audio', self.audio),
            (['codex network'], 'codex network', self.network),
            (['codex users'], 'codex users', self.users),
            (['codex services', 'startup'], 'codex services - what starts at boot', self.services),
            (['codex enable {name}'], 'codex enable <service> - start at boot', lambda n: self.service(n, True)),
            (['codex disable {name}'], 'codex disable <service>', lambda n: self.service(n, False)),
            (['codex power'], 'codex power - batteries and governor', self.power),
            (['codex themes'], 'codex themes', self.themes),
            (['codex updates'], 'codex updates - upgradable packages', self.updates),
            (['codex recovery'], 'codex recovery - backups and how to go back', self.recovery),
            (['codex backup'], 'codex backup - save ~/.kaleb', self.backup),
            (['codex restore {name}'], 'codex restore <backup>', self.restore),
        ]
