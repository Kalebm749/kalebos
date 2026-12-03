"""`update`: find out whether a newer KalebOS release exists and, where the system allows it, install it.

    update              check GitHub Releases for a newer version
    update install      installed system: upgrade through apt or from the release's .deb (checksum-verified)
                        live ISO: the image is read-only, so this says where to download the new ISO

Releases are produced by .github/workflows/release.yml; every file is signed (see docs/RELEASING.md)."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.request

from kaleb.lexer import KalebError

from . import __version__, host

REPO = 'Kalebm749/kalebos'
API = f'https://api.github.com/repos/{REPO}/releases/latest'


def fetch(url, binary=False):
    """Overridable in tests."""
    req = urllib.request.Request(url, headers={'User-Agent': 'kalebos-update', 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
    return data if binary else json.loads(data.decode('utf-8'))


def vtuple(v):
    return tuple(int(x) for x in re.findall(r'\d+', str(v))[:4]) or (0,)


def latest():
    rel = fetch(API)
    tag = str(rel.get('tag_name', '')).lstrip('v')
    return {'version': tag, 'notes': rel.get('body') or '', 'url': rel.get('html_url', ''),
            'assets': {a['name']: a['browser_download_url'] for a in rel.get('assets', [])}}


def is_live():
    return os.path.exists('/run/live') or os.path.exists('/lib/live/mount')


def is_packaged():
    try:
        return subprocess.run(['dpkg', '-s', 'kalebos-core'], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def check():
    try:
        rel = latest()
    except Exception as e:  # noqa: BLE001  (offline, rate limited, no releases yet)
        raise KalebError(f'could not reach GitHub Releases ({type(e).__name__}); are you online?  This is version {__version__}.')
    if vtuple(rel['version']) <= vtuple(__version__):
        return host.Card('Up to date', f'KalebOS {__version__} is the latest release.')
    how = ('This is a live session, which is read-only: download the new ISO from ' + rel['url'] if is_live() else
           'Say  update install  to upgrade.' if is_packaged() else 'Download it from ' + rel['url'])
    notes = '\n'.join(rel['notes'].split('\n')[:12])
    return host.Card(f'KalebOS {rel["version"]} is available (you have {__version__})', f'{notes}\n\n{how}')


def install():
    if is_live():
        raise KalebError('A live session cannot be updated in place. Download the new ISO and verify it as described in docs/RELEASING.md. (Installed systems update with  update install.)')
    rel = latest()
    if vtuple(rel['version']) <= vtuple(__version__):
        return host.Card('Up to date', f'KalebOS {__version__} is the latest release.')
    name = f'kalebos-core_{rel["version"]}_all.deb'
    sums = rel['assets'].get('SHA256SUMS')
    if name not in rel['assets'] or not sums:
        raise KalebError(f'release {rel["version"]} has no {name} or no SHA256SUMS; see {rel["url"]}')
    want = None
    for line in fetch(sums, True).decode().splitlines():
        h, _, f = line.partition('  ')
        if f.strip() == name:
            want = h.strip()
    blob = fetch(rel['assets'][name], True)
    if not want or hashlib.sha256(blob).hexdigest() != want:
        raise KalebError('the downloaded package does not match its published checksum; nothing was installed')
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, name)
        with open(path, 'wb') as f:
            f.write(blob)
        r = subprocess.run(['sudo', '-n', 'dpkg', '-i', path], capture_output=True, text=True, timeout=300)
    if r.returncode != 0:
        raise KalebError('dpkg could not install it: ' + (r.stderr or r.stdout).strip()[-200:])
    return host.Card(f'Updated to {rel["version"]}', 'Checksum verified. Restart KalebOS to use it.')


def install_intents(session):
    session.py_intent(['update', 'check for updates', 'updates'], 'update - is there a newer KalebOS release?', check)
    session.py_intent(['update install', 'install update', 'upgrade kalebos'], 'update install - install the newest release (installed systems)', install)
