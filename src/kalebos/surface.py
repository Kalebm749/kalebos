"""A generic windowed surface driven entirely by Kaleb code, plus the host calls an IDE needs.

Kaleb side (immediate mode):  Win.open("Name", handler)  where  handler(event) returns the whole scene:
    List(Map("t" -> "rect", "col" -> 0, "row" -> 0, "w" -> 10, "h" -> 1, "c" -> "glass"), Map("t" -> "txt", "col" -> 1, "row" -> 0, "s" -> "hi", "c" -> "fg"), ...)
or a Map("scene" -> List(...), "tick" -> 500, "title" -> "..", "close" -> true).
Events (a key event carries key, text, ctrl, shift, alt): Map("type" -> "key"|"click"|"drag"|"scroll"|"resize"|"tick"|"open", ...) with the surface metrics (cols, rows, cw, ch, w, h).
Ops (cells unless "px" -> true): rect, txt, line, diagram (a circuit diagram map), plus colours by theme name (fg dim accent accent2 warn good bad glass field) or "#rrggbb".
The host never interprets what the program means: windows, editing, highlighting and every IDE feature are Kaleb source."""
import hashlib
import os
import re
import threading

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop, HostModule, KSome, NONE
from kaleb.interp import Interpreter
from . import host
from .stream import home_dir


class Surface:
    def __init__(self, session, name, handler):
        self.session, self.name, self.handler = session, name, handler
        self.cols, self.rows, self.cw, self.ch, self.w, self.h = 100, 36, 8, 18, 800, 648
        self.scene, self.title, self.tick, self.closed, self.error = [], name, 0, False, None

    def metrics(self):
        return {'cols': self.cols, 'rows': self.rows, 'cw': self.cw, 'ch': self.ch, 'w': self.w, 'h': self.h}

    def resize(self, w, h, cw=None, ch=None):
        self.w, self.h = int(w), int(h)
        if cw: self.cw, self.ch = int(cw), int(ch)
        self.cols, self.rows = max(20, self.w // self.cw), max(8, self.h // self.ch)

    def send(self, ev):
        """Deliver one event to the Kaleb handler (on a big-stack thread) and keep the scene it returns."""
        if self.closed:
            return self.scene
        ev = dict(ev, **self.metrics())
        out = {}

        def run():
            try:
                with self.session.interp_lock:
                    out['v'] = self.session.interp.call(self.handler, ev)
            except KalebError as e:
                out['e'] = str(e)
            except BaseException as e:      # noqa  (a program bug must never take the shell down)
                out['e'] = f'internal error: {type(e).__name__}: {e}'
        old = threading.stack_size()
        threading.stack_size(128 * 1024 * 1024)
        t = threading.Thread(target=run)
        t.start()
        threading.stack_size(old)
        t.join(30)
        if t.is_alive():
            out['e'] = 'the handler took more than 30 s'
        if 'e' in out:
            self.error = out['e']
            self.scene = [{'t': 'rect', 'col': 0, 'row': 0, 'w': self.cols, 'h': self.rows, 'c': 'field'},
                          {'t': 'txt', 'col': 2, 'row': 1, 's': f'{self.name} stopped: a handler raised an error', 'c': 'bad', 'b': True}] + \
                         [{'t': 'txt', 'col': 2, 'row': 3 + i, 's': ln[:self.cols - 4], 'c': 'fg'} for i, ln in enumerate(out['e'].split('\n')[:8])] + \
                         [{'t': 'txt', 'col': 2, 'row': 13, 's': 'Press Escape to close.', 'c': 'dim'}]
            return self.scene
        self.error = None
        v = out.get('v')
        if isinstance(v, dict) and 'scene' in v:
            self.tick = int(v.get('tick', 0) or 0)
            self.title = str(v.get('title', self.title))
            if v.get('close'):
                self.closed = True
            v = v['scene']
        self.scene = [o for o in (v or []) if isinstance(o, dict)]
        return self.scene


def inside(path):
    p = os.path.realpath(os.path.expanduser(str(path)))
    from .things import things_dir
    roots = [os.path.realpath(things_dir()), os.path.realpath(home_dir()), os.path.realpath(os.path.expanduser('~'))]
    if not any(p == r or p.startswith(r + os.sep) for r in roots):
        raise KalebError(f"files outside your home are not available to programs: {path}")
    return p


def install(session):
    interp = session.interp
    clip = {'text': ''}
    session.surface = None
    session.on_surface = None            # the GUI sets this; headless runs leave it None

    # ---- Win ----
    def win_open(name, handler):
        s = Surface(session, str(name), handler)
        session.surface = s
        if session.on_surface:
            session.on_surface(s)
        else:
            s.send({'type': 'open'})
        return True

    def win_close():
        if session.surface:
            session.surface.closed = True
        return True

    interp.register_module('Win', {
        'open': Builtin('open', win_open), 'close': Builtin('close', win_close),
        'clipboard': Prop(lambda: (session.get_clipboard() if getattr(session, 'get_clipboard', None) else clip['text'])),
        'setClipboard': Builtin('setClipboard', lambda s: (clip.__setitem__('text', str(s)), getattr(session, 'set_clipboard', lambda x: None)(str(s)))[0] or True),
        'diagram': Builtin('diagram', lambda name: (lambda c: c.diagram() if c is not None else {})(next((x for x in interp.circuits if x.cname == str(name)), None))),
    })

    # ---- Files (sandboxed to your home; writes need the 'files' permission when called from app code) ----
    def f_list(d):
        d = inside(d)
        out = []
        for n in sorted(os.listdir(d), key=lambda x: (not os.path.isdir(os.path.join(d, x)), x.lower())):
            p = os.path.join(d, n)
            try:
                st = os.stat(p)
                out.append({'name': n, 'dir': os.path.isdir(p), 'size': st.st_size, 'mtime': st.st_mtime})
            except OSError:
                pass
        return out

    def f_read(p):
        try:
            with open(inside(p), errors='replace') as f:
                return f.read(2_000_000)
        except OSError as e:
            raise KalebError(f'cannot read {p}: {e.strerror}')

    def f_write(p, s):
        p = inside(p)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + '.tmp'
        try:
            with open(tmp, 'w') as f:
                f.write(str(s))
            os.replace(tmp, p)
        except OSError as e:
            raise KalebError(f'cannot write {p}: {e.strerror}')
        return True

    def f_delete(p):
        p = inside(p)
        try:
            os.remove(p)
        except OSError as e:
            raise KalebError(f'cannot delete {p}: {e.strerror}')
        return True

    def f_rename(a, b):
        try:
            os.replace(inside(a), inside(b))
        except OSError as e:
            raise KalebError(f'cannot rename: {e.strerror}')
        return True

    from .things import things_dir
    interp.register_module('Files', {
        'list': Builtin('list', f_list), 'read': Builtin('read', f_read), 'write': Builtin('write', f_write),
        'delete': Builtin('delete', f_delete), 'rename': Builtin('rename', f_rename),
        'exists': Builtin('exists', lambda p: os.path.exists(inside(p))), 'isDir': Builtin('isDir', lambda p: os.path.isdir(inside(p))),
        'mkdir': Builtin('mkdir', lambda p: os.makedirs(inside(p), exist_ok=True) or True),
        'mtime': Builtin('mtime', lambda p: os.path.getmtime(inside(p))),
        'home': Prop(lambda: things_dir()), 'data': Prop(lambda: home_dir()),
        'join': Builtin('join', lambda *a: os.path.join(*[str(x) for x in a])),
        'name': Builtin('name', lambda p: os.path.basename(str(p))), 'parent': Builtin('parent', lambda p: os.path.dirname(str(p))),
    })

    # ---- Text: regular expressions and hashing for tools written in Kaleb ----
    def find_all(rx, s):
        try:
            return [{'start': m.start(), 'end': m.end(), 'text': m.group(0), 'groups': [g or '' for g in m.groups()]} for m in re.finditer(str(rx), str(s))]
        except re.error as e:
            raise KalebError(f'bad pattern: {e}')

    interp.register_module('Text', {
        'findAll': Builtin('findAll', find_all),
        'replaceAll': Builtin('replaceAll', lambda rx, rep, s: re.sub(str(rx), str(rep), str(s))),
        'escape': Builtin('escape', lambda s: re.escape(str(s))),
        'hash': Builtin('hash', lambda s: hashlib.sha1(str(s).encode()).hexdigest()[:12]),
        'ord': Builtin('ord', lambda c: ord(str(c)[0])), 'chr': Builtin('chr', lambda n: chr(int(n))),
    })

    # ---- Kaleb: run, check and inspect programs from inside Kaleb ----
    def k_exec(src, name='program'):
        """Run source in this session (like `run`) and report output, error and the circuits it made."""
        before = len(interp.circuits)
        session.out_buffer.clear()
        res = {'ok': True, 'error': '', 'line': 0, 'value': '', 'circuits': []}
        keep = getattr(session, '_loading_file', None)
        try:
            v = interp.run(str(src))
            res['value'] = '' if v is None else host.show(v)
        except KalebError as e:
            res['ok'], res['error'] = False, str(e)
            m = re.match(r'line (\d+): ', str(e))
            res['line'] = int(m.group(1)) if m else 0
        finally:
            session._loading_file = keep
        res['out'] = ''.join(session.out_buffer)
        res['circuits'] = [c.cname for c in interp.circuits[before:]]
        return res

    def k_scratch(src):
        """Run source in a throwaway interpreter with no host access; return errors and the diagram of each circuit it builds."""
        from kaleb import circuit as C
        out = []
        it = Interpreter(out=out.append)
        keep = C.INTERP
        res = {'ok': True, 'error': '', 'line': 0, 'diagrams': [], 'out': ''}
        try:
            it.run(str(src))
            for c in it.circuits:
                try:
                    c.set_live(False)
                    c.reset().power(40)
                    res['diagrams'].append(c.diagram())
                except KalebError as e:
                    res['ok'], res['error'] = False, str(e)
        except KalebError as e:
            res['ok'], res['error'] = False, str(e)
            m = re.match(r'line (\d+): ', str(e))
            res['line'] = int(m.group(1)) if m else 0
        finally:
            C.INTERP = keep
        res['out'] = ''.join(out)
        return res

    def k_modules():
        return {n: sorted(m.members) for n, m in interp.globals.vars.items() if isinstance(m, HostModule)}

    def k_jobs():
        lg = getattr(session, 'lang', None)
        if lg is None:
            return []
        return [{'id': h['id'], 'kind': 'on', 'when': h['pattern'], 'owner': h['owner'] or '', 'state': 'disabled' if h['disabled'] else 'active'} for h in lg.handlers] + \
               [{'id': j['id'], 'kind': j['kind'], 'when': j['spec'], 'owner': j['owner'] or '', 'state': f"{j['runs']} runs"} for j in lg.jobs]

    def k_load(name):
        session.lang.import_module(str(name))
        return True

    from kaleb import circuit as C
    from kaleb.lexer import KEYWORDS
    st = interp.globals.vars.get('Stream')
    st.members['publish'] = Builtin('publish', lambda src, typ, text='': session.stream.publish(str(src), str(typ), str(text)) and True)
    mod = interp.globals.vars.get('Kaleb')
    mod.members.update({'parts': Prop(lambda: sorted(C.SPEC)), 'keywords': Prop(lambda: sorted(KEYWORDS))})
    mod.members.update({'exec': Builtin('exec', k_exec), 'scratch': Builtin('scratch', k_scratch), 'modules': Prop(k_modules),
                        'jobs': Prop(k_jobs), 'load': Builtin('load', k_load)})
