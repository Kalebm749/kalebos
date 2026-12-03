"""Rewindable software: installs and removals are events on the timeline, so the system can follow the timeline.

  restore packages   makes the installed software match the moment the Tide is parked on
                     (packages installed after that moment go; ones removed since come back).
  undo install       removes what you installed last."""
from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from .host import Card, Table, run_args, priv


def installed_set():
    code, out = run_args(['dpkg-query', '-W', '-f=${Package} ${Status}\n'], 30)
    return {l.split()[0] for l in out.splitlines() if l.endswith('install ok installed')}


def state_from(events):
    """Net set of KalebOS-managed packages after replaying pkg events (oldest first)."""
    have = set()
    for e in events:
        d = e.get('data') or {}
        if d.get('op') == 'install':
            have |= set(d.get('pkgs', []))
        elif d.get('op') == 'remove':
            have -= set(d.get('pkgs', []))
    return have


def install(interp, session):
    def events(upto=None):
        evs = [e for e in session.stream.events if e['kind'] == 'pkg']
        evs.sort(key=lambda e: e['ts'])
        if upto is not None:
            evs = [e for e in evs if e['ts'] <= upto]
        return evs

    def compute(installed=None):
        installed = installed_set() if installed is None else installed
        cur = session.stream.cursor
        want = state_from(events(cur))
        ever = state_from(events(None)) | {p for e in events() for p in (e.get('data') or {}).get('pkgs', [])}
        to_install = sorted(want - installed)
        to_remove = sorted((ever - want) & installed)
        return to_install, to_remove

    def plan():
        ti, tr = compute()
        if not ti and not tr:
            return Card('Software matches the timeline', 'Nothing to install or remove.')
        rows = [[p, 'install'] for p in ti] + [[p, 'remove'] for p in tr]
        return Table(['package', 'would'], rows)

    def restore():
        if session.stream.cursor is None and not events():
            return Card('Nothing recorded', 'Install something with  install <name>  and it becomes part of the timeline.')
        ti, tr = compute()
        if not ti and not tr:
            return Card('Already matches', 'The installed software already matches this moment on the timeline.')
        steps = []
        if tr:
            steps.append(['apt-get', 'remove', '-y'] + tr)
        if ti:
            steps += [['apt-get', 'update'], ['apt-get', 'install', '-y'] + ti]
        label = 'restore packages' + (f' (+{len(ti)})' if ti else '') + (f' (-{len(tr)})' if tr else '')
        session.start_job(label, steps)       # not recorded as new installs: it brings the system TO the timeline
        return Card('Restoring software', ('Installing: ' + ', '.join(ti) + '\n' if ti else '') +
                    ('Removing: ' + ', '.join(tr) + '\n' if tr else '') + 'Working in the background.')

    def undo_install():
        evs = [e for e in events() if (e.get('data') or {}).get('op') == 'install']
        if not evs:
            raise KalebError('no install to undo')
        pk = evs[-1]['data']['pkgs']
        session.start_job('remove ' + ' '.join(pk), [['apt-get', 'remove', '-y'] + pk], {'op': 'remove', 'pkgs': pk})
        return Card('Undoing the install', 'Removing ' + ', '.join(pk) + ' in the background.')

    interp.register_module('Pkgs', {
        'plan': Prop(plan), 'restore': Prop(restore), 'undoInstall': Prop(undo_install),
        'compute': Builtin('compute', lambda inst=None: compute(set(inst) if inst is not None else None)),
    })
    session._pkg_compute = compute
