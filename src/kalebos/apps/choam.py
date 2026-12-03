"""CHOAM: the software marketplace. A front end to APT (which stays the package manager underneath):
search, browse, inspect, dependencies, install/remove with progress, repositories, integrity checks,
native KalebOS apps, and package history with rollback through the Stream."""
import glob
import os
import re
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table, run_args, priv, is_online
from .base import NativeApp
from .util import clock

NAME = re.compile(r'^[a-z0-9][a-z0-9+.\-]*$')
REPO = re.compile(r'^deb(?: \[[^\]\n"`$;&|]*\])? https?://[A-Za-z0-9.\-/_~:%+]+ [a-z0-9\-/]+( [a-z0-9\-]+)+$')


def need_name(p):
    p = str(p).strip().lower()
    if not NAME.match(p):
        raise KalebError('package names use only a-z 0-9 + - .')
    return p


class App(NativeApp):
    name = 'CHOAM'
    summary = 'The software marketplace over APT: search, inspect, dependencies, install and remove with progress, repositories, integrity checks, native apps, history and rollback.'
    capabilities = ['install', 'software', 'packages', 'apt', 'search software', 'repositories', 'verify', 'rollback', 'dependencies', 'uninstall']
    permissions = ['stream.read', 'packages', 'network', 'exec']

    def search(self, q):
        words = [w for w in re.split(r'\s+', str(q).strip().lower()) if w]
        if not words or not all(re.match(r'^[a-z0-9+.\-]+$', w) for w in words):
            raise KalebError('search with plain words')
        code, out = run_args(['apt-cache', 'search'] + words, 20)
        rows = []
        for l in out.splitlines():
            if ' - ' in l:
                n, d = l.split(' - ', 1)
                rows.append([n, d[:70]])
        if not rows:
            return Card('Nothing found', "No package matches. On a fresh boot run  update  first to fetch the catalogue.")
        inst = self.installed_set()
        rows = [[('✓ ' if n in inst else '') + n, d] for n, d in rows[:25]]
        return Table(['package', 'what it is'], rows)

    def installed_set(self):
        from ..pkgs import installed_set
        try:
            return installed_set()
        except Exception:
            return set()

    def inspect(self, pkg):
        pkg = need_name(pkg)
        code, out = run_args(['apt-cache', 'show', pkg], 15)
        if code != 0 or not out:
            raise KalebError(f"no package '{pkg}'")
        first = out.split('\n\n')[0]
        keep = {}
        for line in first.splitlines():
            m = re.match(r'^([A-Za-z\-]+): (.*)$', line)
            if m:
                keep.setdefault(m.group(1), m.group(2))
        desc = keep.get('Description', '')
        long = '\n'.join(l.strip() for l in first.split('Description', 1)[-1].splitlines()[1:6]) if 'Description' in first else ''
        code, st = run_args(['dpkg-query', '-W', '-f=${Status}', pkg], 5)
        body = [desc, '', f"version:  {keep.get('Version', '?')}", f"section:  {keep.get('Section', '?')}", f"size:     {int(keep.get('Installed-Size', 0)) // 1024} MB installed, {int(keep.get('Size', 0)) // 1024} KB download",
                f"homepage: {keep.get('Homepage', '-')}", f"state:    {'installed' if 'installed' in st and 'not-' not in st else 'not installed'}", '', long]
        return Card(pkg, '\n'.join(body).strip())

    def depends(self, pkg, reverse=False):
        pkg = need_name(pkg)
        code, out = run_args(['apt-cache', 'rdepends' if reverse else 'depends', '--no-recommends', '--no-suggests', pkg], 20)
        if code != 0:
            raise KalebError(f"no package '{pkg}'")
        rows = []
        for l in out.splitlines()[1:]:
            l = l.strip()
            if reverse and l and not l.startswith('Reverse'):
                rows.append(['needed by', l])
            elif not reverse and ':' in l:
                k, v = l.split(':', 1)
                rows.append([k.strip().lower(), v.strip()])
        return Table(['relation', 'package'], rows[:40]) if rows else Card(pkg, 'No relations found.')

    def browse(self, section=''):
        code, out = run_args(['apt-cache', 'dumpavail'], 60) if False else (1, '')
        sections = ['admin', 'devel', 'editors', 'games', 'graphics', 'math', 'net', 'sound', 'text', 'utils', 'video', 'web', 'science']
        if not section:
            return Card('Browse', 'Sections: ' + ', '.join(sections) + '\n\nSay  software in <section>  e.g.  software in games')
        s = str(section).lower()
        if s not in sections:
            raise KalebError('sections: ' + ', '.join(sections))
        code, out = run_args(['apt-cache', 'search', '--names-only', '.'], 30)
        names = [l.split(' - ')[0] for l in out.splitlines() if ' - ' in l]
        code, sec = run_args(['sh', '-c', f"apt-cache show --no-all-versions $(printf '%s ' {' '.join(names[:300])}) 2>/dev/null | awk '/^Package:/{{p=$2}} /^Section:/{{if($2==\"{s}\")print p}}' | head -25"], 40) if names else (1, '')
        rows = [[n, ''] for n in sec.split()[:25]]
        return Table(['package', ''], rows) if rows else Card('Section ' + s, 'Nothing listed (the catalogue may be empty: run  update).')

    def need_net(self):
        if not is_online():
            raise KalebError('no internet yet. Connect first:  wifi scan   then   wifi connect <network> password <pw>')

    def install(self, pkgs):
        self.require('packages')
        ps = [need_name(p) for p in str(pkgs).split()]
        if not ps:
            raise KalebError('name a package')
        self.need_net()
        self.session.start_job('install ' + ' '.join(ps), [['apt-get', 'update'], ['apt-get', 'install', '-y'] + ps], {'op': 'install', 'pkgs': ps})
        self.publish('install-started', ' '.join(ps), packages=ps)
        return Card('Installing ' + ', '.join(ps), 'Working in the background. Say  choam progress  to watch, or wait for the note here.')

    def remove(self, pkgs):
        self.require('packages')
        ps = [need_name(p) for p in str(pkgs).split()]
        self.session.start_job('remove ' + ' '.join(ps), [['apt-get', 'remove', '-y'] + ps], {'op': 'remove', 'pkgs': ps})
        self.publish('remove-started', ' '.join(ps), packages=ps)
        return Card('Removing ' + ', '.join(ps), 'Working in the background.')

    def progress(self):
        jobs = self.session.jobs[-8:]
        rows = [[j['label'], j['state'], f"{int(time.time() - j['started'])}s"] for j in jobs]
        return Table(['job', 'state', 'age'], rows) if rows else Card('No software jobs', 'Nothing has been installed or removed this session.')

    def repos(self):
        files = ['/etc/apt/sources.list'] + sorted(glob.glob('/etc/apt/sources.list.d/*.list') + glob.glob('/etc/apt/sources.list.d/*.sources'))
        rows = []
        for f in files:
            try:
                for l in open(f).read().splitlines():
                    l = l.strip()
                    if l.startswith(('deb ', 'Types:', 'URIs:')):
                        rows.append([os.path.basename(f), l[:90]])
            except OSError:
                pass
        return Table(['file', 'entry'], rows) if rows else Card('No repositories configured', '')

    def repo_add(self, line):
        self.require('packages')
        line = str(line).strip()
        if not REPO.match(line):
            raise KalebError('a repository line looks like:  deb [signed-by=/usr/share/keyrings/x.gpg] https://host/path suite component')
        if 'signed-by=' not in line or 'trusted' in line:
            raise KalebError('only signed repositories are accepted: include [signed-by=/path/to/key.gpg]')
        name = re.sub(r'[^a-z0-9]', '', line.split('//')[1].split('/')[0].lower())[:20] or 'extra'
        code, out = run_args(priv(['sh', '-c', f"printf '%s\\n' '{line}' > /etc/apt/sources.list.d/kalebos-{name}.list"]), 10)
        if code != 0:
            raise KalebError(out[:100])
        self.publish('repo-added', line, file=f'kalebos-{name}.list')
        return Card('Repository added', f'kalebos-{name}.list\nRun  update  to fetch its catalogue. Signed repositories only.')

    def verify(self, pkg):
        pkg = need_name(pkg)
        code, out = run_args(['dpkg', '--verify', pkg], 60)
        bad = [l for l in out.splitlines() if l.strip()]
        code2, pol = run_args(['apt-cache', 'policy', pkg], 10)
        origin = re.search(r'\*\*\*.*\n\s+\d+ (\S+)', pol)
        body = f"files modified since install: {len(bad)}" + ('\n' + '\n'.join(bad[:8]) if bad else '') + \
               f"\nsource: {origin.group(1) if origin else 'unknown'}\nAPT verifies repository signatures on every install."
        self.publish('verified', pkg, package=pkg, modified=len(bad))
        return Card(f"{pkg}: {'intact' if not bad else 'CHANGED FILES'}", body)

    def history(self):
        rows = [[clock(e['ts'], True), e['data']['op'], ', '.join(e['data']['pkgs'])[:60]] for e in self.stream.events if e['kind'] == 'pkg' and e.get('data')]
        if not rows:
            try:
                for blk in open('/var/log/apt/history.log').read().split('\n\n')[-8:]:
                    st = re.search(r'Start-Date: (.*)', blk)
                    cmd = re.search(r'Commandline: (.*)', blk)
                    if st and cmd:
                        rows.append([st.group(1), 'apt', cmd.group(1)[:60]])
            except OSError:
                pass
        return Table(['when', 'did', 'packages'], rows[-25:]) if rows else Card('No history', 'Nothing installed through KalebOS yet.')

    def verify_all(self):
        code, out = run_args(['apt-get', 'check'], 30)
        return Card('Package database ' + ('is consistent' if code == 0 else 'has problems'), out[-300:] or 'No broken dependencies.')

    def api(self):
        return {'search': Builtin('search', lambda q: [l for l in run_args(['apt-cache', 'search', str(q)], 20)[1].splitlines()][:25]),
                'install': Builtin('install', self.install), 'remove': Builtin('remove', self.remove),
                'inspect': Builtin('inspect', lambda p: self.inspect(p)), 'depends': Builtin('depends', lambda p: self.depends(p)),
                'verify': Builtin('verify', lambda p: self.verify(p)), 'history': Prop(self.history), 'progress': Prop(self.progress),
                'rollback': Prop(lambda: __import__('kalebos.pkgs', fromlist=['x']) and self.session.interp.globals.vars['Pkgs'].members['restore'] if False else self.session._pkg_compute())}

    def intents(self):
        return [
            (['choam', 'marketplace', 'software store'], 'choam - the software marketplace', lambda: Card('CHOAM', 'APT-backed software marketplace.\n\n  choam search editor\n  choam info htop\n  choam needs htop      choam needed by libc6\n  choam install htop    choam remove htop\n  choam progress        choam history       choam rollback\n  choam verify bash     choam repos\n  software in games')),
            (['choam search {q}', 'find software for {q}'], 'choam search <words> - search Debian', self.search),
            (['choam info {pkg}', 'choam inspect {pkg}'], 'choam info <package> - metadata', self.inspect),
            (['choam needs {pkg}', 'choam depends {pkg}'], 'choam needs <package> - dependencies', self.depends),
            (['choam needed by {pkg}'], 'choam needed by <package> - what depends on it', lambda p: self.depends(p, True)),
            (['choam install {pkgs}'], 'choam install <packages>', self.install),
            (['choam remove {pkgs}'], 'choam remove <packages>', self.remove),
            (['choam progress'], 'choam progress - running software jobs', self.progress),
            (['choam repos', 'choam repositories'], 'choam repos - where software comes from', self.repos),
            (['choam add repo {line}'], 'choam add repo <deb line> - signed repositories only', self.repo_add),
            (['choam verify {pkg}'], 'choam verify <package> - integrity check', self.verify),
            (['choam check'], 'choam check - package database consistency', self.verify_all),
            (['choam history'], 'choam history - what was installed and removed', self.history),
            (['choam rollback', 'choam rollback to {when}'], 'choam rollback - make software match the timeline (rewind first, or say  rewind 1 hour)', lambda w=None: self.session.submit_internal('restore packages')),
            (['software in {section}'], 'software in <section> - browse', self.browse),
        ]
