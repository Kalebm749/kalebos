"""Things: a small file model for KalebOS (no windows, no file manager).

Your files live in ~/things. Deleting moves to a trash that can be undone, USB drives are
mountable by name, and everything here is snapshotted so that rewinding the timeline can also
rewind your files (restore files)."""
import json
import os
import re
import shutil
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from .host import Table, Card, run_args, priv
from .stream import home_dir


def things_dir():
    d = os.environ.get('KALEBOS_THINGS') or os.path.join(os.path.expanduser('~'), 'things')
    os.makedirs(d, exist_ok=True)
    return d


def allowed_roots():
    return [os.path.realpath(os.path.expanduser('~')), os.path.realpath(things_dir()), os.path.realpath(home_dir()),
            '/media', '/mnt', '/run/media']


def resolve(path):
    """A user path: relative = inside ~/things. Must stay inside your home or a mounted drive."""
    path = str(path).strip().strip('"')
    p = os.path.expanduser(path) if path.startswith('~') else (path if os.path.isabs(path) else os.path.join(things_dir(), path))
    p = os.path.realpath(p)
    if not any(p == r or p.startswith(r + os.sep) for r in allowed_roots()):
        raise KalebError(f'{path}: outside your home folder and mounted drives')
    return p


def human(n):
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'B' else f'{n:.1f} {u}'
        n /= 1024


def is_text(p):
    try:
        with open(p, 'rb') as f:
            return b'\0' not in f.read(2048)
    except OSError:
        return False


def snap_roots():
    p = os.path.join(home_dir(), 'programs')
    os.makedirs(p, exist_ok=True)
    return {'things': things_dir(), 'programs': p}


def _fingerprint():
    h = []
    for root in snap_roots().values():
        for dp, dn, fn in os.walk(root):
            for f in fn:
                try:
                    st = os.stat(os.path.join(dp, f))
                    h.append((os.path.join(dp, f), st.st_mtime_ns, st.st_size))
                except OSError:
                    pass
    return hash(tuple(sorted(h)))


def install(interp, session):
    def mutating():
        if session.stream.cursor is not None:
            raise KalebError('The past is read-only. Say "now" to come back first.')

    def say(ok, text):
        session.stream.emit('system', ('✓ ' if ok else '✗ ') + text)

    def rel(p):
        t = things_dir()
        return os.path.relpath(p, t) if p.startswith(t + os.sep) else p

    # ---------------------------------------------------------------- browse
    def ls(path=''):
        p = resolve(path or '.')
        if os.path.isfile(p):
            return show(p)
        if not os.path.isdir(p):
            raise KalebError(f'{path}: no such folder')
        rows = []
        for n in sorted(os.listdir(p), key=lambda x: (not os.path.isdir(os.path.join(p, x)), x.lower())):
            fp = os.path.join(p, n)
            try:
                st = os.stat(fp)
            except OSError:
                continue
            kind = 'folder' if os.path.isdir(fp) else ('text' if is_text(fp) else 'file')
            rows.append([n + ('/' if kind == 'folder' else ''), kind,
                         '' if kind == 'folder' else human(st.st_size),
                         time.strftime('%b %d %H:%M', time.localtime(st.st_mtime))])
        return Table(['name', 'kind', 'size', 'changed'], rows) if rows else Card(rel(p) or 'things', 'Empty. Put things here with:  make note.txt  or  copy <file> to <name>')

    def show(path):
        p = resolve(path)
        if os.path.isdir(p):
            return ls(path)
        if not os.path.exists(p):
            raise KalebError(f'{path}: no such file')
        if is_text(p):
            with open(p, errors='replace') as f:
                body = f.read(6000)
            return Card(os.path.basename(p), body + ('\n…' if os.path.getsize(p) > 6000 else ''))
        return Card(os.path.basename(p), f'{human(os.path.getsize(p))} binary file.\nOpen it with an installed app:  open {rel(p)}')

    def find(q):
        q = str(q).lower().strip()
        hits = []
        for root in (things_dir(), os.path.join(home_dir(), 'programs')):
            for dp, dn, fn in os.walk(root):
                for f in fn:
                    fp = os.path.join(dp, f)
                    why = None
                    if q in f.lower():
                        why = 'name'
                    elif os.path.getsize(fp) < 1_000_000 and is_text(fp):
                        try:
                            with open(fp, errors='replace') as fh:
                                for i, line in enumerate(fh, 1):
                                    if q in line.lower():
                                        why = f'line {i}: {line.strip()[:50]}'
                                        break
                        except OSError:
                            pass
                    if why:
                        hits.append([rel(fp), why])
        return Table(['file', 'match'], hits[:40]) if hits else Card('Nothing found', f"No file name or text contains '{q}'.")

    # ---------------------------------------------------------------- change
    def mk(path):
        mutating()
        p = resolve(path)
        if str(path).endswith('/') or '.' not in os.path.basename(p):
            os.makedirs(p, exist_ok=True)
            say(True, f'made folder {rel(p)}')
        else:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'a').close()
            say(True, f'made {rel(p)}')
        return Card('Made', rel(p))

    def copy(a, b):
        mutating()
        src, dst = resolve(a), resolve(b)
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src))
        if os.path.isdir(src):
            shutil.copytree(src, dst)
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
        say(True, f'copied {rel(src)} → {rel(dst)}')
        return Card('Copied', f'{rel(src)}  →  {rel(dst)}')

    def move(a, b):
        mutating()
        src, dst = resolve(a), resolve(b)
        if os.path.isdir(dst):
            dst = os.path.join(dst, os.path.basename(src))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(src, dst)
        say(True, f'moved {rel(src)} → {rel(dst)}')
        return Card('Moved', f'{rel(src)}  →  {rel(dst)}')

    def trash_dir():
        d = os.path.join(home_dir(), 'trash')
        os.makedirs(d, exist_ok=True)
        return d

    def delete(path):
        """Nothing is ever really deleted: it goes to the trash, with a way back."""
        mutating()
        p = resolve(path)
        if not os.path.exists(p):
            raise KalebError(f'{path}: no such file')
        stamp = time.strftime('%Y%m%d-%H%M%S')
        dst = os.path.join(trash_dir(), f'{stamp}__{os.path.basename(p)}')
        meta = {'from': p, 'at': time.time()}
        shutil.move(p, dst)
        with open(dst + '.json', 'w') as f:
            json.dump(meta, f)
        say(True, f'deleted {rel(p)} (say  undelete  to bring it back)')
        return Card('Deleted', f'{rel(p)} is in the trash.\nSay  undelete  to bring it back.')

    def trash_items():
        d = trash_dir()
        out = []
        for n in sorted(os.listdir(d)):
            if n.endswith('.json'):
                continue
            try:
                meta = json.load(open(os.path.join(d, n) + '.json'))
            except (OSError, ValueError):
                meta = {'from': os.path.join(things_dir(), n.split('__', 1)[-1])}
            out.append((n, meta))
        return out

    def trash():
        items = trash_items()
        return Table(['item', 'was at'], [[n.split('__', 1)[-1], rel(m['from'])] for n, m in items]) if items \
            else Card('Trash', 'Empty.')

    def undelete(name=''):
        mutating()
        items = trash_items()
        if name:
            items = [(n, m) for n, m in items if n.split('__', 1)[-1] == str(name)]
        if not items:
            raise KalebError('nothing like that in the trash' if name else 'the trash is empty')
        n, meta = items[-1]
        dst = meta['from']
        if os.path.exists(dst):
            dst += '.restored'
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(os.path.join(trash_dir(), n), dst)
        try:
            os.remove(os.path.join(trash_dir(), n) + '.json')
        except OSError:
            pass
        say(True, f'restored {rel(dst)}')
        return Card('Restored', rel(dst))

    def open_with(path):
        p = resolve(path)
        for opener in ('xdg-open', 'gio'):
            if shutil.which(opener):
                import subprocess
                subprocess.Popen([opener] + (['open'] if opener == 'gio' else []) + [p],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return Card('Opening', f'{rel(p)} with your default app.')
        return Card('No app to open that', f'Install one first, e.g.  install evince  (PDFs)  or  install vlc  (media), then  sh evince {p}')

    # ---------------------------------------------------------------- drives
    def drives():
        code, out = run_args(['lsblk', '-J', '-o', 'NAME,SIZE,RM,TYPE,MOUNTPOINT,LABEL,FSTYPE'], 10)
        rows = []
        try:
            for d in json.loads(out).get('blockdevices', []):
                for ch in [d] + (d.get('children') or []):
                    if ch.get('type') in ('part', 'disk') and str(ch.get('rm')) in ('1', 'True', 'true') and ch.get('fstype'):
                        rows.append([ch['name'], ch.get('label') or '', ch['size'], ch.get('mountpoint') or 'not mounted'])
        except (ValueError, TypeError):
            pass
        return Table(['drive', 'label', 'size', 'mounted at'], rows) if rows else Card('No USB drives', 'Plug one in and say  drives  again.')

    def mount(name):
        name = re.sub(r'[^A-Za-z0-9]', '', str(name))
        code, out = run_args(['udisksctl', 'mount', '-b', f'/dev/{name}'], 20)
        if code == 127:
            mp = f'/mnt/{name}'
            run_args(priv(['mkdir', '-p', mp]))
            code, out = run_args(priv(['mount', f'/dev/{name}', mp]), 20)
            out = out or f'mounted at {mp}'
        say(code == 0, f'mount {name}: {out[:80]}')
        return Card('Mounted' if code == 0 else 'Could not mount', out)

    def eject(name):
        name = re.sub(r'[^A-Za-z0-9]', '', str(name))
        code, out = run_args(['udisksctl', 'unmount', '-b', f'/dev/{name}'], 20)
        if code == 127:
            code, out = run_args(priv(['umount', f'/dev/{name}']), 20)
        say(code == 0, f'eject {name}')
        return Card('Safe to remove' if code == 0 else 'Could not eject', out or name)

    # ---------------------------------------------------------------- snapshots (time travel for files)
    def snaps_dir():
        d = os.path.join(home_dir(), 'snaps')
        os.makedirs(d, exist_ok=True)
        return d

    def list_snaps():
        out = []
        for n in sorted(os.listdir(snaps_dir())):
            if re.fullmatch(r'\d{10,}(-.*)?', n):
                out.append((float(n.split('-')[0]), n))
        return out

    def snapshot(label=''):
        ts = time.time()
        name = f'{int(ts)}' + (('-' + re.sub(r'[^A-Za-z0-9_]', '', str(label))) if label else '')
        dest = os.path.join(snaps_dir(), name)
        prev = list_snaps()
        prevdir = os.path.join(snaps_dir(), prev[-1][1]) if prev else None
        n_files = linked = 0
        for key, root in snap_roots().items():
            for dp, dn, fn in os.walk(root):
                for f in fn:
                    src = os.path.join(dp, f)
                    rp = os.path.relpath(src, root)
                    out = os.path.join(dest, key, rp)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    old = os.path.join(prevdir, key, rp) if prevdir else None
                    try:
                        st = os.stat(src)
                        if old and os.path.exists(old):
                            so = os.stat(old)
                            if so.st_size == st.st_size and int(so.st_mtime) == int(st.st_mtime):
                                os.link(old, out)           # unchanged: share the bytes with the last snapshot
                                linked += 1
                                n_files += 1
                                continue
                        shutil.copy2(src, out)
                        n_files += 1
                    except OSError:
                        pass
        os.makedirs(dest, exist_ok=True)
        session._snap_fp = _fingerprint()
        return name, n_files, linked

    def snapshots():
        rows = [[str(i + 1), time.strftime('%a %b %d %H:%M:%S', time.localtime(ts)), n.split('-', 1)[1] if '-' in n else '']
                for i, (ts, n) in enumerate(list_snaps())]
        return Table(['#', 'taken', 'label'], rows) if rows else Card('No snapshots yet', 'Say  snapshot  to take one. They also happen automatically.')

    def take(label=''):
        mutating()
        name, n, linked = snapshot(label)
        say(True, f'snapshot of {n} files ({linked} unchanged, shared)')
        return Card('Snapshot taken', f'{n} files saved ({linked} shared with the previous snapshot).\nRewind your files to it later:  restore files')

    def restore_files(which=''):
        """Put ~/things and your programs back as they were: the snapshot nearest before the timeline cursor
        (or the Nth one). A safety snapshot is taken first, so this can itself be undone."""
        mutating_ok = True
        snaps = list_snaps()
        if not snaps:
            raise KalebError('no snapshots yet')
        if str(which).strip().isdigit():
            i = int(which) - 1
            if not 0 <= i < len(snaps):
                raise KalebError('no such snapshot number; say  snapshots')
            ts, name = snaps[i]
        else:
            at = session.stream.cursor if session.stream.cursor is not None else time.time()
            before = [s for s in snaps if s[0] <= at]
            if not before:
                raise KalebError('no snapshot that old')
            ts, name = before[-1]
        saved, _, _ = snapshot('before-restore')
        src_root = os.path.join(snaps_dir(), name)
        n = 0
        for key, root in snap_roots().items():
            sdir = os.path.join(src_root, key)
            want = set()
            for dp, dn, fn in os.walk(sdir):
                for f in fn:
                    rp = os.path.relpath(os.path.join(dp, f), sdir)
                    want.add(rp)
                    out = os.path.join(root, rp)
                    os.makedirs(os.path.dirname(out), exist_ok=True)
                    shutil.copy2(os.path.join(dp, f), out)
                    n += 1
            for dp, dn, fn in os.walk(root):
                for f in fn:
                    rp = os.path.relpath(os.path.join(dp, f), root)
                    if rp not in want:
                        os.remove(os.path.join(dp, f))
        session.stream.emit('system', f"✓ files restored to {time.strftime('%a %H:%M:%S', time.localtime(ts))} ({n} files)", force=True) \
            if session.stream.cursor is not None else say(True, f"files restored to {time.strftime('%a %H:%M:%S', time.localtime(ts))} ({n} files)")
        return Card('Files rewound', f"{n} files restored to {time.strftime('%a %b %d %H:%M:%S', time.localtime(ts))}.\n"
                                     f'A safety snapshot ({saved}) was taken first. Say  restore files {len(list_snaps()) - 1}  to undo.')

    def maybe_snapshot(min_age=600):
        """Auto-snapshot: when something changed and the last snapshot is old enough."""
        try:
            snaps = list_snaps()
            if snaps and time.time() - snaps[-1][0] < min_age:
                return False
            fp = _fingerprint()
            if getattr(session, '_snap_fp', None) == fp:
                return False
            if not snaps and not any(os.listdir(r) for r in snap_roots().values() if os.path.isdir(r)):
                return False
            snapshot('auto')
            return True
        except OSError:
            return False

    session.maybe_snapshot = maybe_snapshot
    interp.register_module('Things', {
        'dir': Prop(things_dir), 'list': Builtin('list', ls), 'show': Builtin('show', show),
        'find': Builtin('find', find), 'make': Builtin('make', mk), 'copy': Builtin('copy', lambda a, b: copy(a, b)),
        'move': Builtin('move', lambda a, b: move(a, b)), 'delete': Builtin('delete', delete),
        'trash': Prop(trash), 'undelete': Builtin('undelete', undelete), 'open': Builtin('open', open_with),
        'drives': Prop(drives), 'mount': Builtin('mount', mount), 'eject': Builtin('eject', eject),
        'snapshot': Builtin('snapshot', take), 'snapshots': Prop(snapshots),
        'restoreFiles': Builtin('restoreFiles', restore_files),
    })
