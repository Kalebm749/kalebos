"""Settings, power and the lock screen: all said in the Lens, remembered in ~/.kaleb/settings.json."""
import hashlib
import hmac
import json
import os
import re
import shutil
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from .host import Card, Table, run_args, priv
from .stream import home_dir

DEFAULTS = {'keyboard': None, 'volume': None, 'autolock': 0, 'lock_at_start': False}


def _path():
    return os.path.join(home_dir(), 'settings.json')


def load():
    try:
        with open(_path()) as f:
            return dict(DEFAULTS, **json.load(f))
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save(d):
    with open(_path(), 'w') as f:
        json.dump(d, f)


def _lock_path():
    return os.path.join(home_dir(), 'lock.json')


def _hash(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode(), salt, 120_000).hex()


def has_passphrase():
    return os.path.exists(_lock_path())


def check_passphrase(pw):
    try:
        d = json.load(open(_lock_path()))
        return hmac.compare_digest(_hash(str(pw), bytes.fromhex(d['salt'])), d['hash'])
    except (OSError, ValueError, KeyError):
        return False


def current_timezone():
    code, out = run_args(['timedatectl', 'show', '-p', 'Timezone', '--value'], 3)
    if code == 0 and out and '\n' not in out:
        return out
    try:
        return open('/etc/timezone').read().strip() or 'unknown'
    except OSError:
        return 'unknown'


def battery():
    """(percent, state) of the first battery, or None (desktops and VMs have none)."""
    base = '/sys/class/power_supply'
    try:
        for d in sorted(os.listdir(base)):
            if d.startswith('BAT'):
                cap = int(open(f'{base}/{d}/capacity').read())
                st = open(f'{base}/{d}/status').read().strip()
                return cap, st
    except (OSError, ValueError):
        pass
    return None


def install(interp, session):
    def mutating():
        if session.stream.cursor is not None:
            raise KalebError('The past is read-only. Say "now" to come back first.')

    def say(ok, text):
        session.stream.emit('system', ('✓ ' if ok else '✗ ') + text)

    dry = lambda: bool(os.environ.get('KALEBOS_DRYRUN'))

    # ------------------------------------------------------------- keyboard
    def keyboard(layout=None):
        if not layout:
            code, out = run_args(['setxkbmap', '-query'], 5)
            cur = re.search(r'layout:\s*(\S+)', out)
            return Card('Keyboard', (cur.group(1) if cur else 'unknown') +
                        '\n\nChange it:  keyboard us   keyboard gb   keyboard de   keyboard fr   keyboard dvorak\nList all:  keyboards')
        layout = str(layout).strip().lower()
        if layout == 'dvorak':
            args = ['setxkbmap', 'us', '-variant', 'dvorak']
        elif layout == 'colemak':
            args = ['setxkbmap', 'us', '-variant', 'colemak']
        elif re.fullmatch(r'[a-z]{2,6}', layout):
            args = ['setxkbmap', layout]
        else:
            raise KalebError('a layout is a short code like us, gb, de, fr, es, dvorak')
        code, out = (0, '') if dry() else run_args(args, 5)
        if code != 0:
            raise KalebError(f'no such layout ({out[:60]})')
        s = load()
        s['keyboard'] = layout
        save(s)
        say(True, f'keyboard layout: {layout}')
        return Card('Keyboard', f'Layout is now {layout}. It will be restored every boot.')

    def keyboards():
        code, out = run_args(['localectl', 'list-x11-keymap-layouts'], 5)
        if code != 0 or not out:
            out = 'us gb de fr es it pt se no dk fi ru pl cz tr jp'.replace(' ', '\n')
        return Card('Keyboard layouts', '  '.join(out.split()[:120]))

    # ------------------------------------------------------------- timezone
    def tz_names():
        base = '/usr/share/zoneinfo'
        out = []
        for dp, dn, fn in os.walk(base):
            if any(x in dp for x in ('posix', 'right')):
                continue
            for f in fn:
                p = os.path.relpath(os.path.join(dp, f), base)
                if '/' in p or p in ('UTC', 'GMT'):
                    out.append(p)
        return sorted(out)

    def timezone(zone=None):
        if not zone:
            return Card('Time zone', current_timezone() + '\n\nChange it:  timezone America/New_York\nSearch:  timezones london')
        z = str(zone).strip().replace(' ', '_')
        names = tz_names()
        if z not in names:
            near = [n for n in names if z.lower() in n.lower()][:6]
            raise KalebError(f"no zone '{z}'" + (' — did you mean: ' + ', '.join(near) if near else '. Try:  timezones <city>'))
        if not dry():
            code, out = run_args(priv(['timedatectl', 'set-timezone', z]), 15)
            if code != 0:
                raise KalebError(out[:100])
        say(True, f'time zone: {z}')
        return Card('Time zone', f'Now {z}.')

    def timezones(q=''):
        q = str(q or '').lower()
        hits = [n for n in tz_names() if q in n.lower()][:30]
        return Card('Time zones', '\n'.join(hits)) if hits else Card('Time zones', 'None match.')

    # ------------------------------------------------------------- sound, light, screen
    def volume(level=None):
        if level in (None, ''):
            code, out = run_args(['amixer', 'sget', 'Master'], 5)
            m = re.search(r'\[(\d+)%\]', out)
            return Card('Volume', (m.group(1) + '%' if m else 'no sound device found') + '\n\nvolume 60   mute   unmute')
        lv = max(0, min(100, int(str(level).strip().rstrip('%'))))
        code, out = (0, '') if dry() else run_args(['amixer', '-q', 'sset', 'Master', f'{lv}%', 'unmute'], 5)
        if code != 0:
            raise KalebError('no sound device found')
        s = load()
        s['volume'] = lv
        save(s)
        say(True, f'volume {lv}%')
        return Card('Volume', f'{lv}%')

    def mute(on=True):
        if not dry():
            run_args(['amixer', '-q', 'sset', 'Master', 'mute' if on else 'unmute'], 5)
        return 'Muted.' if on else 'Unmuted.'

    def brightness(level=None):
        if shutil.which('brightnessctl'):
            if level in (None, ''):
                code, out = run_args(['brightnessctl', '-m'], 5)
                parts = out.split(',')
                return Card('Brightness', parts[3] if len(parts) > 3 else out)
            lv = max(1, min(100, int(str(level).strip().rstrip('%'))))
            code, out = run_args(priv(['brightnessctl', 'set', f'{lv}%']), 5)
            if code != 0:
                raise KalebError(out[:100])
            return Card('Brightness', f'{lv}%')
        raise KalebError('this machine has no adjustable backlight (virtual machines and desktops usually do not)')

    def displays():
        code, out = run_args(['xrandr', '--current'], 5)
        rows = []
        cur = None
        for l in out.splitlines():
            m = re.match(r'(\S+) connected', l)
            if m:
                cur = m.group(1)
            elif cur and re.match(r'\s+\d+x\d+', l):
                mode = l.split()[0]
                rows.append([cur, mode, '●' if '*' in l else ''])
        return Table(['output', 'mode', 'now'], rows[:30]) if rows else Card('Displays', 'No display information (not running under X).')

    def display(mode):
        m = re.fullmatch(r'(\d{3,5})x(\d{3,5})', str(mode).strip().lower())
        if not m:
            raise KalebError('say a size like  display 1920x1080  (list them:  displays)')
        code, out = run_args(['xrandr', '--current'], 5)
        mo = re.search(r'^(\S+) connected', out, re.M)
        if not mo:
            raise KalebError('no connected display found')
        code, out = run_args(['xrandr', '--output', mo.group(1), '--mode', f'{m.group(1)}x{m.group(2)}'], 8)
        if code != 0:
            raise KalebError(out[:100] or 'that size is not available')
        return Card('Display', f'{m.group(1)} x {m.group(2)}')

    # ------------------------------------------------------------- power, battery, lock
    def power_status():
        b = battery()
        if b is None:
            return Card('Power', 'On mains power (no battery detected).')
        return Card('Power', f'Battery {b[0]}%  ·  {b[1]}')

    def set_passphrase(pw):
        pw = str(pw or '')
        if len(pw) < 4:
            raise KalebError('use at least 4 characters')
        salt = os.urandom(16)
        fd = os.open(_lock_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as f:
            json.dump({'salt': salt.hex(), 'hash': _hash(pw, salt)}, f)
        say(True, 'passphrase set')
        return Card('Passphrase set', 'Say  lock  to lock now, or  autolock 10 minutes  to lock when idle.')

    def lock():
        if not has_passphrase():
            return Card('Set a passphrase first', 'Say:  set passphrase <your passphrase>\nThen  lock  will work.')
        if session.on_lock:
            session.on_lock()
        return 'Locking.'

    def autolock(minutes=None):
        if minutes in (None, ''):
            m = load()['autolock']
            return Card('Autolock', f'{m} minutes' if m else 'Off. Try:  autolock 10 minutes')
        m = str(minutes).strip().lower()
        n = 0 if m in ('off', '0', 'never') else int(re.sub(r'\D', '', m) or 0)
        if n and not has_passphrase():
            raise KalebError('set a passphrase first:  set passphrase <it>')
        s = load()
        s['autolock'] = n
        save(s)
        return Card('Autolock', f'Locks after {n} idle minutes.' if n else 'Autolock is off.')

    def lock_at_start(on):
        if on and not has_passphrase():
            raise KalebError('set a passphrase first:  set passphrase <it>')
        s = load()
        s['lock_at_start'] = bool(on)
        save(s)
        return Card('Lock at start', 'KalebOS will start locked.' if on else 'KalebOS will start unlocked.')

    def sleep():
        if has_passphrase() and session.on_lock:
            session.on_lock()
        if not dry():
            import subprocess
            subprocess.Popen(['systemctl', 'suspend'] if os.geteuid() == 0 else ['sudo', '-n', 'systemctl', 'suspend'])
        return 'Sleeping. Wake it with a key press.'

    def overview():
        s = load()
        b = battery()
        tzo = current_timezone()
        code, kb = run_args(['setxkbmap', '-query'], 3)
        km = re.search(r'layout:\s*(\S+)', kb)
        rows = [['keyboard', (km.group(1) if km else s['keyboard'] or '?'), 'keyboard <layout>'],
                ['time zone', tzo or '?', 'timezone <zone>'],
                ['volume', f"{s['volume']}%" if s['volume'] is not None else 'default', 'volume <0-100>'],
                ['display', 'see:  displays', 'display 1920x1080'],
                ['battery', f'{b[0]}% {b[1]}' if b else 'none', 'power'],
                ['lock', 'passphrase set' if has_passphrase() else 'no passphrase', 'set passphrase <it>'],
                ['autolock', f"{s['autolock']} min" if s['autolock'] else 'off', 'autolock 10 minutes']]
        return Table(['setting', 'now', 'change with'], rows)

    def apply_saved():
        """Re-apply the remembered settings at session start."""
        s = load()
        if s.get('keyboard') and not dry():
            try:
                keyboard(s['keyboard'])
            except KalebError:
                pass
        if s.get('volume') is not None and not dry():
            run_args(['amixer', '-q', 'sset', 'Master', f"{s['volume']}%"], 5)

    session.on_lock = None
    session.apply_saved_settings = apply_saved
    session.check_passphrase = check_passphrase
    session.has_passphrase = has_passphrase
    session.settings = load
    interp.register_module('Settings', {
        'overview': Prop(overview), 'keyboard': Builtin('keyboard', keyboard), 'keyboards': Prop(keyboards),
        'timezone': Builtin('timezone', timezone), 'timezones': Builtin('timezones', timezones),
        'volume': Builtin('volume', volume), 'mute': Builtin('mute', lambda on=True: mute(bool(on))),
        'brightness': Builtin('brightness', brightness), 'displays': Prop(displays), 'display': Builtin('display', display),
        'power': Prop(power_status), 'setPassphrase': Builtin('setPassphrase', set_passphrase),
        'lock': Prop(lock), 'autolock': Builtin('autolock', autolock), 'lockAtStart': Builtin('lockAtStart', lambda on: lock_at_start(bool(on))),
        'sleep': Prop(sleep),
    })
