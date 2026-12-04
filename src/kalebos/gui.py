"""KalebOS graphical shell (Tk): Frutiger Aero palette (copper, forest green, deep muddy red)
rendered as *liquid glass*: translucent panels that are frosted, tinted copies of the glowing
backdrop behind them, with refractive highlights and light-catching rims.

One screen, three parts:
  * the Lens   - a single input bar where you say what you want
  * the Stream - everything that has happened, newest at the bottom (drawn straight onto the glass)
  * the Tide   - a scrubber across the top: drag it to rewind the whole OS
"""
import math
import os
import queue
import re
import subprocess
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from .host import cpu_fraction, mem_info, disk_info, uptime_seconds, ip_addresses, human_duration
from .runtime import Session

TIDE_SPAN = 24 * 3600  # the scrubber covers the last 24h
M = 18                 # outer margin
SIDE_W = 276


# ---------------------------------------------------------------- colour helpers
def _rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def _hex(r, g, b):
    return '#%02x%02x%02x' % (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))


def lerp(c1, c2, t):
    a, b = _rgb(c1), _rgb(c2)
    return _hex(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


def ramp(stops, n):
    out = []
    for i in range(n):
        t = i / max(n - 1, 1)
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if t <= p1 or (p1, c1) == stops[-1]:
                u = 0 if p1 == p0 else min(max((t - p0) / (p1 - p0), 0), 1)
                out.append(lerp(c0, c1, u))
                break
    return out


def rr_points(x0, y0, x1, y1, r):
    return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1,
            x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]


def screen_size(root):
    """Current X screen size. Tk caches it at startup, so ask RandR (VM windows get resized)."""
    try:
        r = subprocess.run(['xrandr', '--current'], capture_output=True, text=True, timeout=3)
        m = re.search(r'current (\d+) x (\d+)', r.stdout)
        if m:
            return int(m.group(1)), int(m.group(2))
    except (OSError, subprocess.SubprocessError):
        pass
    return root.winfo_screenwidth(), root.winfo_screenheight()


class App(tk.Tk):
    SC = 6   # glass/backdrop are computed on a coarse grid (SC px per cell): they are smooth by nature

    def __init__(self, session=None):
        super().__init__()
        self.session = session or Session()
        self.session.on_theme = self._theme_from_thread
        self.session.on_edit = self._edit_from_thread
        self.session.on_surface = self._surface_from_thread
        self.session.get_clipboard = self._get_clip
        self.session.set_clipboard = self._set_clip
        self._pending_surface = None
        self.surf = None
        self.session.on_lock = self._lock_from_thread
        self._pending_lock = False
        self.locker = None
        self._last_input = time.time()
        self._pending_edit = None
        self.editor = None
        self.kiosk = bool(os.environ.get('KALEBOS_KIOSK'))
        self.title('KalebOS')
        self.th = dict(self.session.THEMES[self.session.theme_name])
        self.history, self.hist_i = [], 0
        self.transient = []
        self.suggestions = []
        self.busy = False
        self.results = queue.Queue()
        self._pending_theme = None
        self._imgs = []
        self._last_n = -1
        self._cpu = 0.0
        self._ips = None
        self._geom = None
        self._rl = None
        self.hint_text = ''

        fams = set(tkfont.families())
        mono = next((f for f in ('DejaVu Sans Mono', 'Liberation Mono', 'Courier New') if f in fams), 'monospace')
        sans = next((f for f in ('DejaVu Sans', 'Liberation Sans', 'Arial') if f in fams), 'sans-serif')
        self.f_mono = tkfont.Font(family=mono, size=12)
        self.f_mono_b = tkfont.Font(family=mono, size=12, weight='bold')
        self.f_sans = tkfont.Font(family=sans, size=12)
        self.f_title = tkfont.Font(family=sans, size=13, weight='bold')
        self.f_small = tkfont.Font(family=sans, size=10)
        self.f_small_b = tkfont.Font(family=sans, size=10, weight='bold')
        self.f_big = tkfont.Font(family=mono, size=17)
        self.f_logo = tkfont.Font(family=sans, size=19, weight='bold')
        self.f_clock = tkfont.Font(family=sans, size=15, weight='bold')
        self.f_hero = tkfont.Font(family=sans, size=30, weight='bold')

        self.cv = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        self.cv.pack(fill='both', expand=True)
        self.sc = tk.Canvas(self.cv, highlightthickness=0, borderwidth=0, cursor='arrow')  # the stream, on glass
        self.entry = tk.Entry(self.cv, font=self.f_big, borderwidth=0, highlightthickness=0,
                              insertwidth=3, relief='flat')
        self.w_text = self.cv.create_window(0, 0, anchor='nw', window=self.sc)
        self.w_entry = self.cv.create_window(0, 0, anchor='nw', window=self.entry)
        self.items, self.rows = [], []
        self.scroll, self.total_h, self.stick = 0, 0, True
        self.bd = None
        self._bd_key = None

        self.entry.bind('<Return>', self.on_submit)
        self.entry.bind('<KeyRelease>', self.on_key)
        self.entry.bind('<Up>', lambda e: self.hist(-1))
        self.entry.bind('<Down>', lambda e: self.hist(1))
        self.entry.bind('<Tab>', self.on_tab)
        self.entry.bind('<Control-Left>', lambda e: self.step(-300))
        self.entry.bind('<Control-Right>', lambda e: self.step(300))
        self.entry.bind('<Prior>', lambda e: (self.wheel(-12), 'break')[1])
        self.entry.bind('<Next>', lambda e: (self.wheel(12), 'break')[1])
        self.bind_all('<Escape>', lambda e: self.entry.delete(0, 'end'))
        for ev in ('<Key>', '<Motion>', '<Button>'):
            self.bind_all(ev, lambda e: setattr(self, '_last_input', time.time()), add='+')
        for w in (self.sc, self.entry, self.cv):
            w.bind('<Button-4>', lambda e: self.wheel(-3))
            w.bind('<Button-5>', lambda e: self.wheel(3))
            w.bind('<MouseWheel>', lambda e: self.wheel(-3 if e.delta > 0 else 3))
        self.circ_i, self.circ_pause = {}, set()
        self.sc_rect = None
        self.sc.bind('<Button-1>', lambda e: (self.circ_click(e), 'break')[1])
        self.cv.bind('<Button-1>', self.on_click)
        self.cv.bind('<B1-Motion>', self.on_click)
        self.cv.bind('<Configure>', lambda e: self._debounce_layout())

        self.fit_screen()
        self.apply_theme(self.session.theme_name)
        self.session.stream.emit('system', 'KalebOS session started')
        self.render()
        self.on_key()
        self.tick()
        self.circ_tick()
        self.after(2000, self.chart_tick)
        self.poll()
        self.after(150, self.grab_focus)
        threading.Thread(target=self.session.apply_saved_settings, daemon=True).start()
        if self.session.settings().get('lock_at_start') and self.session.has_passphrase():
            self.after(300, self.show_lock)

    # ------------------------------------------------------------ window
    def fit_screen(self):
        if self.kiosk:
            self.overrideredirect(True)
            w, h = screen_size(self)
            self.geometry(f'{w}x{h}+0+0')
        else:
            self.geometry('1180x760')

    def grab_focus(self):
        self.focus_force()
        self.entry.focus_force()

    def _lock_from_thread(self):
        self._pending_lock = True

    # ------------------------------------------------------------ the lock screen
    def show_lock(self):
        if self.locker or not self.session.has_passphrase():
            return
        t, g = self.th, self._geom or self.rects()
        W, H = g['W'], g['H']
        self.close_editor(save=True)
        fr = tk.Frame(self.cv, bg=t['sky'][1])
        box = tk.Frame(fr, bg=t['sky'][1])
        box.place(relx=0.5, rely=0.46, anchor='center')
        tk.Label(box, text='KalebOS', font=self.f_hero, bg=t['sky'][1], fg=t['accent']).pack()
        self.lock_clock = tk.Label(box, text=time.strftime('%H:%M'), font=self.f_clock, bg=t['sky'][1], fg=t['fg'])
        self.lock_clock.pack(pady=(0, 18))
        e = tk.Entry(box, show='\u25cf', font=self.f_big, width=18, justify='center', bg=t['field'], fg=t['ink'],
                     insertbackground=t['rim'][2], relief='flat', borderwidth=0, highlightthickness=3,
                     highlightbackground=t['rim'][1], highlightcolor=t['rim'][2])
        e.pack(ipady=8)
        self.lock_msg = tk.Label(box, text='locked \u2014 type your passphrase', font=self.f_small, bg=t['sky'][1], fg=t['dim'])
        self.lock_msg.pack(pady=10)
        e.bind('<Return>', lambda ev: self.try_unlock(e))
        self.lock_win = self.cv.create_window(0, 0, anchor='nw', window=fr, width=W, height=H)
        self.locker = (fr, e)
        e.focus_force()
        self.lock_tick()

    def lock_tick(self):
        if self.locker:
            self.lock_clock.configure(text=time.strftime('%H:%M'))
            self.locker[1].focus_set()
            self.after(1000, self.lock_tick)

    def try_unlock(self, e):
        if self.session.check_passphrase(e.get()):
            self.cv.delete(self.lock_win)
            self.locker[0].destroy()
            self.locker = None
            self._last_input = time.time()
            self.entry.focus_set()
        else:
            e.delete(0, 'end')
            self.lock_msg.configure(text='not that one', fg=self.th['bad'])
            self.after(1500, lambda: self.locker and self.lock_msg.configure(text='locked \u2014 type your passphrase', fg=self.th['dim']))

    # ------------------------------------------------------------ Win: surfaces driven by Kaleb programs (the IDE)
    def _surface_from_thread(self, sf):
        self._pending_surface = sf

    def _get_clip(self):
        try:
            return self.clipboard_get()
        except tk.TclError:
            return ''

    def _set_clip(self, s):
        self.clipboard_clear()
        self.clipboard_append(s)

    def surf_color(self, c):
        t = self.th
        if not c:
            return t['fg']
        pal = {'bg': lerp(t['glass'], '#000000', 0.55), 'panel': lerp(t['glass'], '#ffffff', 0.08), 'panel2': lerp(t['glass'], '#ffffff', 0.16),
               'sel': lerp(t['glass'], t['rim'][1], 0.55), 'line': lerp(t['glass'], '#ffffff', 0.1), 'hot': lerp(t['glass'], t['rim'][2], 0.7),
               'glass': t['glass'], 'rim': t['rim'][1], 'rim2': t['rim'][0], 'errbg': lerp(t['glass'], t['red_l'], 0.5)}
        if c in pal:
            return pal[c]
        v = t.get(c)
        if isinstance(v, str):
            return v
        return c if str(c).startswith('#') else t['fg']

    def open_surface(self, sf):
        self.close_surface()
        g = self._geom
        sx0, sy0, sx1, sy1 = g['stream']
        cvs = tk.Canvas(self.cv, bg=self.surf_color('bg'), highlightthickness=2, highlightbackground=self.th['rim'][1], borderwidth=0)
        self.surf = sf
        self.surf_cv = cvs
        self.surf_win = self.cv.create_window(sx0 + 10, sy0 + 10, anchor='nw', window=cvs)
        self._geom = self.rects()
        self.surf = sf
        self.fit_surface()
        self.surf_job = None
        cw, ch = self.f_mono.measure('M'), self.f_mono.metrics('linespace')
        sf.resize(sx1 - sx0 - 24, sy1 - sy0 - 24, cw, ch)
        cvs.bind('<Key>', self.surf_key)
        cvs.bind('<Button-1>', lambda e: (cvs.focus_set(), self.surf_mouse('click', e))[1])
        cvs.bind('<Double-Button-1>', lambda e: self.surf_mouse('dclick', e))
        cvs.bind('<B1-Motion>', lambda e: self.surf_mouse('drag', e))
        cvs.bind('<ButtonRelease-1>', lambda e: self.surf_mouse('release', e))
        cvs.bind('<Button-4>', lambda e: self.surf_scroll(-3))
        cvs.bind('<Button-5>', lambda e: self.surf_scroll(3))
        cvs.bind('<MouseWheel>', lambda e: self.surf_scroll(-3 if e.delta > 0 else 3))
        cvs.bind('<Configure>', self.surf_conf)
        cvs.focus_set()
        self.surf_deliver({'type': 'open'})

    def surf_conf(self, e):
        sf = self.surf
        if sf and (abs(e.width - sf.w) > 4 or abs(e.height - sf.h) > 4):
            sf.resize(e.width - 4, e.height - 4)
            self.surf_deliver({'type': 'resize'})

    def surf_deliver(self, ev):
        sf = self.surf
        if not sf:
            return
        sf.send(ev)
        if sf.closed:
            self.close_surface()
            return
        self.surf_draw()
        if self.surf_job:
            self.after_cancel(self.surf_job)
            self.surf_job = None
        if sf.tick > 0:
            self.surf_job = self.after(sf.tick, lambda: self.surf_deliver({'type': 'tick'}))

    def surf_key(self, e):
        ks = e.keysym
        ch = e.char if e.char and e.char.isprintable() and not (e.state & 4) and not (e.state & 8) else ''
        if ks in ('Shift_L', 'Shift_R', 'Control_L', 'Control_R', 'Alt_L', 'Alt_R', 'Caps_Lock', 'Meta_L', 'Meta_R', 'ISO_Level3_Shift'):
            return 'break'
        self.surf_deliver({'type': 'key', 'key': ks, 'text': ch, 'ctrl': bool(e.state & 4), 'shift': bool(e.state & 1), 'alt': bool(e.state & 8)})
        return 'break'

    def surf_mouse(self, kind, e):
        sf = self.surf
        if not sf:
            return
        self.surf_deliver({'type': kind, 'x': e.x, 'y': e.y, 'col': max(0, e.x // sf.cw), 'row': max(0, e.y // sf.ch), 'shift': bool(e.state & 1), 'ctrl': bool(e.state & 4)})

    def surf_scroll(self, dy):
        self.surf_deliver({'type': 'scroll', 'dy': dy})

    def surf_draw(self):
        sf, cv = self.surf, self.surf_cv
        cv.delete('all')
        cw, ch = sf.cw, sf.ch
        fonts = {'mono': self.f_mono, 'monob': self.f_mono_b, 'sans': self.f_sans, 'title': self.f_title, 'small': self.f_small}
        for o in sf.scene:
            t = o.get('t')
            px = o.get('px')
            X = (lambda v: v) if px else (lambda v: v * cw)
            Y = (lambda v: v) if px else (lambda v: v * ch)
            try:
                if t == 'rect':
                    x, y = X(o.get('col', o.get('x', 0))), Y(o.get('row', o.get('y', 0)))
                    w, h = X(o.get('w', 1)), Y(o.get('h', 1))
                    cv.create_rectangle(x, y, x + w, y + h, fill=self.surf_color(o.get('c', 'panel')), outline=self.surf_color(o['o']) if o.get('o') else '')
                elif t == 'txt':
                    f = fonts.get(o.get('f') or ('monob' if o.get('b') else 'mono'), self.f_mono)
                    cv.create_text(X(o.get('col', o.get('x', 0))), Y(o.get('row', o.get('y', 0))), anchor='nw', text=str(o.get('s', '')), font=f,
                                   fill=self.surf_color(o.get('c', 'fg')))
                elif t == 'line':
                    cv.create_line(X(o.get('x1', 0)), Y(o.get('y1', 0)), X(o.get('x2', 0)), Y(o.get('y2', 0)), fill=self.surf_color(o.get('c', 'dim')), width=o.get('wd', 1))
                elif t == 'poly':
                    pts = o.get('pts', [])
                    if len(pts) >= 4:
                        cv.create_line(*[X(v) if i % 2 == 0 else Y(v) for i, v in enumerate(pts)], fill=self.surf_color(o.get('c', 'accent')), width=o.get('wd', 2))
                elif t == 'diagram':
                    d = o.get('d')
                    if d and d.get('nodes') is not None:
                        n = len(d.get('frames') or [])
                        i = max(0, min(int(o.get('frame', n - 1)), n - 1)) if n else 0
                        volts = d['frames'][i] if n else [0.0] * len(d['nodes'])
                        x0, y0, w = X(o.get('col', 0)), Y(o.get('row', 0)), X(o.get('w', 40))
                        self.draw_circuit(d, y0 - 30, x0 + w, x0 - 22, sc=cv, frame=(volts, i, n), header=False)
            except Exception:
                continue

    def close_surface(self):
        if self.surf is None:
            return
        if self.surf_job:
            self.after_cancel(self.surf_job)
            self.surf_job = None
        self.cv.delete(self.surf_win)
        self.surf_cv.destroy()
        self.surf = None
        self.entry.focus_set()

    def _edit_from_thread(self, name):
        self._pending_edit = name

    # ------------------------------------------------------------ the program editor (a glass sheet over the Stream)
    def open_editor(self, name):
        self.close_editor(save=False)
        t, g = self.th, self._geom
        path = self.session.ensure_program(name)
        frame = tk.Frame(self.cv, bg=t['field'], highlightthickness=2, highlightbackground=t['rim'][1])
        bar = tk.Frame(frame, bg=t['rim'][1])
        bar.pack(fill='x')
        self.ed_title = tk.Label(bar, text=f'  {name}.kb', bg=t['rim'][1], fg='#fff6e6', font=self.f_title, anchor='w')
        self.ed_title.pack(side='left', pady=4)
        self.ed_status = tk.Label(bar, text='Ctrl+S save   Ctrl+R run   Esc close', bg=t['rim'][1], fg='#fff1dc',
                                  font=self.f_small, anchor='e')
        self.ed_status.pack(side='right', padx=10)
        body = tk.Frame(frame, bg=t['field'])
        body.pack(fill='both', expand=True)
        body.columnconfigure(0, weight=1, uniform='ed')
        body.columnconfigure(1, weight=1, uniform='ed')
        body.rowconfigure(0, weight=1)
        text = tk.Text(body, font=self.f_mono, bg=t['field'], fg=t['ink'], insertbackground=t['rim'][2],
                       selectbackground=t['rim'][1], selectforeground='#ffffff', borderwidth=0, highlightthickness=0,
                       undo=True, wrap='none', padx=14, pady=10, tabs=('2c',), width=10)
        text.grid(row=0, column=0, sticky='nsew')
        # the live schematic: edit a wire, watch the circuit change; click a part to jump to its line
        pv = tk.Canvas(body, bg=lerp(t['glass'], '#000000', 0.45), highlightthickness=0, borderwidth=0, width=10)
        pv.grid(row=0, column=1, sticky='nsew')
        self.ed_msg = tk.Label(frame, text='', bg=t['field'], fg=t['red'], font=self.f_small, anchor='w', justify='left')
        self.ed_msg.pack(fill='x', padx=12, pady=(0, 4))
        with open(path) as f:
            text.insert('1.0', f.read())
        text.edit_reset()
        text.mark_set('insert', '1.0')
        for tag, col in (('comment', t['dim']), ('kw', t['rim'][2]), ('str', t['good']), ('arrow', t['red'])):
            text.tag_configure(tag, foreground=col)
        text.tag_configure('errline', background=lerp(t['field'], t['red_l'], 0.35))
        text.tag_configure('hot', background=lerp(t['field'], t['rim'][1], 0.35))
        text.tag_raise('comment')
        text.bind('<KeyRelease>', lambda e: self.ed_changed())
        text.bind('<ButtonRelease-1>', lambda e: self.ed_cursor())
        text.bind('<Control-s>', lambda e: (self.ed_save(), 'break')[1])
        text.bind('<Control-r>', lambda e: (self.ed_run(), 'break')[1])
        text.bind('<Escape>', lambda e: (self.close_editor(), 'break')[1])
        text.bind('<Tab>', lambda e: (text.insert('insert', '  '), 'break')[1])
        pv.bind('<Button-1>', self.ed_click)
        sx0, sy0, sx1, sy1 = g['stream']
        self.ed_win = self.cv.create_window(sx0 + 10, sy0 + 10, anchor='nw', window=frame,
                                            width=sx1 - sx0 - 20, height=sy1 - sy0 - 20)
        self.editor = (name, path, frame, text)
        self.ed_pv, self.ed_d, self.ed_i, self.ed_hit, self.ed_mark, self.ed_job = pv, None, 0, [], set(), None
        self.ed_highlight()
        text.focus_set()
        self.ed_rebuild()
        self.ed_anim()

    # ---- live schematic -------------------------------------------------
    def ed_changed(self):
        self.ed_highlight()
        self.ed_cursor()
        if self.ed_job:
            self.after_cancel(self.ed_job)
        self.ed_job = self.after(450, self.ed_rebuild)

    def ed_rebuild(self):
        """Run the buffer in a scratch interpreter (no host access) and show the circuit it builds."""
        self.ed_job = None
        if not self.editor:
            return
        from kaleb.interp import Interpreter
        from kaleb import circuit as C
        from kaleb.lexer import KalebError
        text = self.editor[3]
        src = text.get('1.0', 'end-1c')
        text.tag_remove('errline', '1.0', 'end')
        res = {}
        keep = C.INTERP

        def work():
            try:
                it = Interpreter(out=lambda s: None)
                it.run(src)
                res['cs'] = list(it.circuits)
            except KalebError as e:
                res['err'] = str(e)
            except Exception as e:
                res['err'] = f'{type(e).__name__}: {e}'

        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(2.0)
        C.INTERP = keep
        if th.is_alive():
            res['err'] = 'preview timed out (an infinite loop?)'
        if 'err' in res:
            msg = res['err']
            m = re.match(r'line (\d+):', msg)
            if m:
                text.tag_add('errline', f'{m.group(1)}.0', f'{m.group(1)}.end+1c')
            self.ed_msg.configure(text='\u2717 ' + msg[:160], fg=self.th['red'])
            self.ed_stale = True
        else:
            cs = res.get('cs') or []
            if not cs:
                self.ed_msg.configure(text='no circuit yet \u2014 write  circuit Name { ... }', fg=self.th['dim'])
                self.ed_d = None
            else:
                c = next((x for x in cs if x.cname == 'Main'), cs[-1])
                try:
                    c.power()
                    d = c.diagram()
                    self.ed_d, self.ed_i, self.ed_stale = d, 0, False
                    self.ed_msg.configure(text=f"\u2713 {c.cname}: {len(c.comps)} parts, {c.tick_n} ticks"
                                               + (f", {len(d['events'])} events" if d['events'] else ''), fg=self.th['good'])
                except Exception as e:
                    self.ed_msg.configure(text='\u2717 ' + str(e)[:160], fg=self.th['red'])
        self.ed_draw()

    def ed_anim(self):
        if not self.editor:
            return
        d = self.ed_d
        if d and d['frames']:
            self.ed_i = (self.ed_i + 1) % (len(d['frames']) + 3)
            self.ed_draw()
        self.after(350, self.ed_anim)

    def ed_draw(self):
        pv = self.ed_pv
        pv.delete('t')
        d = self.ed_d
        w = max(pv.winfo_width(), 200)
        self.ed_hit = []
        if not d:
            pv.create_text(w / 2, 60, text='(the live schematic appears here)', fill=self.th['dim'], font=self.f_small, tags='t')
            return
        fr = d['frames']
        i = min(self.ed_i, len(fr) - 1) if fr else 0
        frame = (fr[i] if fr else [0.0] * len(d['nodes']), i, len(fr))
        self.draw_circuit(d, 0, w, -4, sc=pv, frame=frame, hit=self.ed_hit, mark=self.ed_mark, header=False)
        pv.create_text(w - 10, pv.winfo_height() - 8, anchor='se', text=f'tick {i}   \u00b7   click a part to jump to its line',
                       font=self.f_small, fill=self.th['dim'], tags='t')
        if getattr(self, 'ed_stale', False):
            pv.create_text(10, 8, anchor='nw', text='\u26a0 showing the last good version', font=self.f_small_b,
                           fill=self.th['warn'], tags='t')

    def _part_pattern(self, nd):
        """Where a part is written: `val gate`, `Lamp("light")`, or just its kind."""
        nm, kind = nd['name'], nd['kind']
        return [rf'\yval\s+{re.escape(nm)}\y', rf'"{re.escape(nm)}"', rf'\y{kind}\(']

    def ed_click(self, e):
        for x0, y0, x1, y1, nd in self.ed_hit:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                text = self.editor[3]
                for pat in self._part_pattern(nd):
                    idx = text.search(pat, '1.0', stopindex='end', regexp=True)
                    if idx:
                        line = idx.split('.')[0]
                        text.mark_set('insert', f'{line}.0')
                        text.see(f'{line}.0')
                        text.tag_remove('hot', '1.0', 'end')
                        text.tag_add('hot', f'{line}.0', f'{line}.end+1c')
                        self.ed_mark = {nd['id']}
                        text.focus_set()
                        self.ed_draw()
                        return
        self.ed_mark = set()
        self.ed_draw()

    def ed_cursor(self):
        """Light up the parts that the cursor's line talks about."""
        if not self.editor or not self.ed_d:
            return
        text = self.editor[3]
        text.tag_remove('hot', '1.0', 'end')
        line = text.get('insert linestart', 'insert lineend')
        mark = set()
        for nd in self.ed_d['nodes']:
            for pat in self._part_pattern(nd):
                if re.search(pat.replace('\\y', r'\b'), line):
                    mark.add(nd['id'])
                    break
        if mark != self.ed_mark:
            self.ed_mark = mark
            self.ed_draw()

    KW = r'\y(circuit|component|val|var|def|if|else|match|case|for|yield|class|trait|object|extends|intent|true|false)\y'

    def ed_highlight(self):
        if not self.editor:
            return
        text = self.editor[3]
        for tag in ('comment', 'kw', 'str', 'arrow'):
            text.tag_remove(tag, '1.0', 'end')
        for tag, pat in (('kw', self.KW), ('str', r'"[^"\n]*"'), ('arrow', r'-->'), ('comment', r'//[^\n]*')):
            idx = '1.0'
            count = tk.IntVar()
            while True:
                idx = text.search(pat, idx, stopindex='end', regexp=True, count=count)
                if not idx:
                    break
                end = f'{idx}+{count.get()}c'
                text.tag_add(tag, idx, end)
                idx = end

    def ed_save(self):
        if not self.editor:
            return False
        name, path, frame, text = self.editor
        with open(path, 'w') as f:
            f.write(text.get('1.0', 'end-1c') + '\n' if not text.get('1.0', 'end-1c').endswith('\n') else text.get('1.0', 'end-1c'))
        self.ed_status.configure(text='saved \u2713   Ctrl+R run   Esc close')
        return True

    def ed_run(self):
        if not self.editor or self.busy:
            return
        name = self.editor[0]
        self.ed_save()
        self.close_editor(save=False)
        self.entry.delete(0, 'end')
        self.entry.insert(0, f'run {name}')
        self.on_submit()

    def close_editor(self, save=True):
        if not self.editor:
            return
        if save:
            self.ed_save()
        if getattr(self, 'ed_job', None):
            self.after_cancel(self.ed_job)
            self.ed_job = None
        self.cv.delete(self.ed_win)
        self.editor[2].destroy()
        self.editor = None
        self.entry.focus_set()

    def _theme_from_thread(self, name):
        self._pending_theme = name

    def _debounce_layout(self):
        if self._rl:
            self.after_cancel(self._rl)
        self._rl = self.after(120, self.relayout)

    # ------------------------------------------------------------ geometry
    def rects(self):
        W, H = max(self.cv.winfo_width(), 400), max(self.cv.winfo_height(), 300)
        side = SIDE_W if W > 900 else 0
        r = {'W': W, 'H': H}
        r['head'] = (M, 12, W - M, 74)
        r['pill'] = (M, H - 96, W - M, H - 40)
        stream_r = W - M - (side + 14 if side else 0)
        r['stream'] = (M, 86, stream_r, H - 110)
        r['side'] = (W - M - side, 86, W - M, H - 110) if side else None
        r['hint_y'] = H - 22
        return r

    def relayout(self):
        self._rl = None
        self._geom = self.rects()
        g = self._geom
        px0, py0, px1, py1 = g['pill']
        self.cv.coords(self.w_entry, px0 + 58, py0 + 11)
        self.cv.itemconfigure(self.w_entry, width=px1 - px0 - 58 - 28, height=py1 - py0 - 22)
        self.draw_static()
        self.reflow()
        self.draw_dynamic()
        self.fit_surface()

    def fit_surface(self):
        if self.surf is None:
            return
        sx0, sy0, sx1, sy1 = self._geom['stream']
        self.cv.coords(self.surf_win, sx0 + 10, sy0 + 10)
        self.cv.itemconfigure(self.surf_win, width=sx1 - sx0 - 20, height=sy1 - sy0 - 20)
        self.cv.tag_raise(self.surf_win)

    # ------------------------------------------------------------ theme
    def apply_theme(self, name):
        self.th = dict(self.session.THEMES[name])
        t = self.th
        self._bd_key = None
        self.cv.configure(bg=t['sky'][1])
        self.entry.configure(bg=t['field'], fg=t['ink'], insertbackground=t['rim'][2],
                             selectbackground=t['rim'][1], selectforeground=t['ink'])
        self.relayout()
        self.render()

    # ------------------------------------------------------------ liquid glass
    def build_backdrop(self, W, H):
        """A glowing sky (as an RGB grid of SC-pixel cells): vertical dusk gradient plus soft copper,
        green and red light pools. Panels sample this grid, which is what makes them look see-through."""
        t, SC = self.th, self.SC
        key = (W, H, t['sky'], t['rim'][1])
        if self._bd_key == key:
            return
        w, h = W // SC + 2, H // SC + 2
        col = [_rgb(c) for c in ramp([(0, t['sky'][0]), (0.45, t['sky'][1]), (1, t['sky'][2])], h)]
        pools = [  # (cx, cy, radius, colour, strength) in grid units
            (0.14 * w, 0.30 * h, 0.42 * w, t['rim'][1], 0.55),
            (0.82 * w, 0.18 * h, 0.40 * w, lerp(t['sky'][0], '#ffffff', 0.35), 0.45),
            (0.60 * w, 0.98 * h, 0.55 * w, t['red_l'], 0.60),
            (0.30 * w, 0.75 * h, 0.35 * w, t['orb'][1], 0.35),
        ]
        pr = [(cx, cy, rad * rad, _rgb(c), st) for cx, cy, rad, c, st in pools]
        grid = []
        for j in range(h):
            br, bg_, bb = col[j]
            row = []
            for i in range(w):
                r_, g_, b_ = br, bg_, bb
                for cx, cy, r2, (pr_, pg, pb), st in pr:
                    d = ((i - cx) ** 2 + (j - cy) ** 2) / r2
                    if d < 1:
                        k = (1 - d) ** 2 * st
                        r_ += (pr_ - r_) * k
                        g_ += (pg - g_) * k
                        b_ += (pb - b_) * k
                row.append((r_, g_, b_))
            grid.append(row)
        self.bd, self.bd_w, self.bd_h, self._bd_key = grid, w, h, key
        img = tk.PhotoImage(width=w, height=h)
        img.put(' '.join('{' + ' '.join(_hex(*p) for p in row) + '}' for row in grid))
        self._bg_img = img.zoom(SC)

    def glass_image(self, rect, panel, tint, ta, lift0=0.06, corner=0):
        """Pixels for `rect`, as a piece of glass whose outline is `panel`: frosted backdrop + tint,
        a bright refraction band across the top and a diagonal caustic streak."""
        SC = self.SC
        x0, y0, x1, y1 = (int(v) for v in rect)
        px0, py0, px1, py1 = panel
        pw, ph = max(px1 - px0, 1), max(py1 - py0, 1)
        gx0, gy0 = x0 // SC, y0 // SC
        gw, gh = (x1 - x0) // SC + 1, (y1 - y0) // SC + 1
        tr, tg, tb = _rgb(tint)
        rows = []
        for j in range(gh):
            gy = min(gy0 + j, self.bd_h - 1)
            ay = (gy0 + j) * SC + SC // 2
            vy = (ay - py0) / ph
            spec = 0.20 * (1 - vy / 0.46) ** 1.5 if 0 <= vy < 0.46 else 0.0
            lift = lift0 + spec - (0.10 * (vy - 0.78) / 0.22 if vy > 0.78 else 0.0)
            brow = self.bd[gy]
            bw = self.bd_w
            out = []
            for i in range(gw):
                b = brow[min(gx0 + i, bw - 1)]
                ax = (gx0 + i) * SC + SC // 2
                l2 = lift
                band = 1 - abs((ax - px0) / pw + vy * 0.6 - 0.24) / 0.05
                if band > 0:
                    l2 += 0.11 * band
                r_ = b[0] + (tr - b[0]) * ta
                g_ = b[1] + (tg - b[1]) * ta
                b_ = b[2] + (tb - b[2]) * ta
                out.append(_hex(r_ + (255 - r_) * l2, g_ + (255 - g_) * l2, b_ + (255 - b_) * l2))
            rows.append('{' + ' '.join(out) + '}')
        img = tk.PhotoImage(width=gw, height=gh)
        img.put(' '.join(rows))
        big = img.zoom(SC)
        # crop to the exact rect (the grid may start a few px before it)
        ox, oy = x0 - gx0 * SC, y0 - gy0 * SC
        out = tk.PhotoImage(width=x1 - x0, height=y1 - y0)
        out.tk.call(out, 'copy', big, '-from', ox, oy, ox + (x1 - x0), oy + (y1 - y0))
        if corner:
            r = corner
            w_, h_ = x1 - x0, y1 - y0
            for i in range(r):
                for j in range(r):
                    if math.hypot(r - i - 0.5, r - j - 0.5) > r:
                        for (cx, cy) in ((i, j), (w_ - 1 - i, j), (i, h_ - 1 - j), (w_ - 1 - i, h_ - 1 - j)):
                            out.transparency_set(cx, cy, True)
        self._imgs.append(out)
        return out

    def glass_panel(self, rect, r, tint, ta, rim_col=None, lift0=0.06, shadow=True):
        t, cv = self.th, self.cv
        x0, y0, x1, y1 = rect
        if shadow:
            for k, (dx, dy, st) in enumerate(((2, 5, 'gray50'), (4, 8, 'gray25'))):
                cv.create_polygon(rr_points(x0 + dx, y0 + dy, x1 + dx, y1 + dy, r), smooth=True,
                                  fill=lerp(t['sky'][2], '#000000', 0.6), outline='', stipple=st, tags='static')
        img = self.glass_image(rect, rect, tint, ta, lift0, corner=r)
        cv.create_image(int(x0), int(y0), anchor='nw', image=img, tags='static')
        rim = rim_col or t['rim'][0]
        # light-catching rim: bright top-left, soft glow inward, dim bottom edge
        for k, a in enumerate((0.85, 0.45, 0.22, 0.10)):
            cv.create_polygon(rr_points(x0 + k, y0 + k, x1 - k, y1 - k, max(r - k, 2)), smooth=True, fill='',
                              outline=lerp(tint, rim, a), width=1, tags='static')
        cv.create_polygon(rr_points(x0 - 1, y0 - 1, x1 + 1, y1 + 1, r + 1), smooth=True, fill='',
                          outline=lerp(t['sky'][2], '#000000', 0.5), width=1, tags='static')
        # refraction blob: a soft bright lens near the top-left corner
        bw, bh = min(160, (x1 - x0) * 0.45), min(44, (y1 - y0) * 0.5)
        cv.create_polygon(rr_points(x0 + 14, y0 + 6, x0 + 14 + bw, y0 + 6 + bh * 0.5, bh * 0.25), smooth=True,
                          fill='#ffffff', outline='', stipple='gray12', tags='static')

    def draw_static(self):
        g = self._geom
        if not g:
            return
        t, cv = self.th, self.cv
        W, H = g['W'], g['H']
        cv.delete('static')
        self._imgs = []
        self.build_backdrop(W, H)
        cv.create_image(0, 0, anchor='nw', image=self._bg_img, tags='static')
        self.bubbles(W, H)
        # header (copper-tinted glass), stream + pulse (forest glass), the Lens (frosted light glass)
        self.glass_panel(g['head'], 22, t['rim'][1], 0.42, rim_col='#fff1dc', lift0=0.10)
        x0, y0, x1, y1 = g['head']
        self.orb(x0 + 36, (y0 + y1) / 2, 18)
        for dx, dy, col in ((1, 2, lerp(t['rim'][2], '#000000', 0.4)), (0, 0, '#fff6e6')):
            cv.create_text(x0 + 66 + dx, (y0 + y1) / 2 + dy, text='KalebOS', anchor='w', fill=col,
                           font=self.f_logo, tags='static')
        self.glass_panel(g['stream'], 22, t['glass'], 0.55)
        if g['side']:
            self.glass_panel(g['side'], 22, t['glass'], 0.58)
        px0, py0, px1, py1 = g['pill']
        self.glass_panel((px0, py0, px1, py1), 28, t['rim'][1], 0.30, rim_col='#fff1dc', lift0=0.14)
        # the input capsule (an opaque light glass pill so the text field blends in)
        cv.create_polygon(rr_points(px0 + 6, py0 + 6, px1 - 6, py1 - 6, 22), smooth=True,
                          fill=t['field'], outline=lerp(t['field'], '#ffffff', 0.7), tags='static')
        cv.create_polygon(rr_points(px0 + 14, py0 + 8, px1 - 14, py0 + 20, 6), smooth=True,
                          fill='#ffffff', outline='', stipple='gray25', tags='static')
        cv.create_text(px0 + 32, (py0 + py1) / 2 - 2, text='›', fill=t['rim'][2], font=self.f_big, tags='static')
        # the stream's canvas sits inside its panel, painted with the same glass
        sx0, sy0, sx1, sy1 = g['stream']
        ix0, iy0, ix1, iy1 = sx0 + 12, sy0 + 12, sx1 - 12, sy1 - 12
        self.sc_rect = (ix0, iy0, ix1, iy1)
        cv.coords(self.w_text, ix0, iy0)
        cv.itemconfigure(self.w_text, width=ix1 - ix0, height=iy1 - iy0)
        self.sc.configure(width=ix1 - ix0, height=iy1 - iy0)
        self.sc_bg = self.glass_image((ix0, iy0, ix1, iy1), g['stream'], t['glass'], 0.55)
        self.sc.delete('bg')
        self.sc.create_image(0, 0, anchor='nw', image=self.sc_bg, tags='bg')
        self.sc.tag_lower('bg')

    def bubbles(self, W, H):
        t, cv = self.th, self.cv
        import random
        rnd = random.Random(11)
        for _ in range(12):
            x, y, rad = rnd.random() * W, rnd.random() * H, rnd.choice((22, 34, 52, 80, 120))
            cv.create_oval(x - rad, y - rad, x + rad, y + rad, outline=lerp(t['sky'][1], '#ffffff', 0.22),
                           width=2, tags='static')
            cv.create_oval(x - rad * 0.72, y - rad * 0.78, x - rad * 0.08, y - rad * 0.28,
                           fill='#ffffff', outline='', stipple='gray12', tags='static')

    def orb(self, cx, cy, r):
        t, cv = self.th, self.cv
        o = t['orb']
        cv.create_oval(cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3, fill=t['rim'][1], outline=t['rim'][2], width=2, tags='static')
        cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=o[2], outline='', tags='static')
        cv.create_oval(cx - r + 3, cy - r + 3, cx + r - 3, cy + r - 3, fill=o[1], outline='', tags='static')
        cv.create_oval(cx - r + 5, cy - r + 6, cx + r - 6, cy + 2, fill=o[0], outline='', stipple='gray50', tags='static')
        cv.create_oval(cx - r * 0.55, cy - r * 0.8, cx + r * 0.2, cy - r * 0.25, fill='#ffffff', outline='',
                       stipple='gray50', tags='static')

    # ------------------------------------------------------------ dynamic chrome
    def tube(self, x0, y, x1, frac, col):
        t, cv = self.th, self.cv
        cv.create_polygon(rr_points(x0, y, x1, y + 10, 5), smooth=True, fill=lerp(t['glass'], '#000000', 0.5),
                          outline=lerp(t['glass'], '#ffffff', 0.25), tags='dyn')
        w = max(10, (x1 - x0) * max(0.01, min(1, frac)))
        cv.create_polygon(rr_points(x0 + 1, y + 1, x0 + w - 1, y + 9, 4), smooth=True, fill=col, outline='', tags='dyn')
        cv.create_polygon(rr_points(x0 + 3, y + 1, x0 + w - 3, y + 4, 2), smooth=True, fill=lerp(col, '#ffffff', 0.6),
                          outline='', stipple='gray50', tags='dyn')

    def draw_dynamic(self):
        g = self._geom
        if not g:
            return
        cv, t = self.cv, self.th
        cv.delete('dyn')
        st = self.session.stream
        now = time.time()
        x0, y0, x1, y1 = g['head']
        tx0, tx1 = x0 + 200, x1 - 230
        ty = (y0 + y1) / 2 + 2
        if tx1 - tx0 > 120:
            self.tide_x = (tx0, tx1)
            cv.create_polygon(rr_points(tx0, ty - 5, tx1, ty + 5, 5), smooth=True,
                              fill=lerp(t['rim'][2], '#000000', 0.45), outline=lerp(t['rim'][0], '#ffffff', 0.3), tags='dyn')
            bins, counts = 96, [0] * 96
            for e in (st.visible() if st.cursor is None else st.events):
                if e['kind'] in ('result', 'void', 'system', 'branch', 'switch', 'circuit'):
                    continue
                age = now - e['ts']
                if 0 <= age < TIDE_SPAN:
                    counts[bins - 1 - int(age / TIDE_SPAN * bins)] += 1
            mx = max(counts) or 1
            for i, n in enumerate(counts):
                if n:
                    x = tx0 + (i + 0.5) / bins * (tx1 - tx0)
                    r = 2.5 + 3.5 * n / mx
                    cv.create_oval(x - r, ty - r, x + r, ty + r, fill=t['good'], outline=lerp(t['good'], '#ffffff', 0.6), tags='dyn')
            for hrs in (24, 18, 12, 6, 0):
                x = tx0 + (1 - hrs * 3600 / TIDE_SPAN) * (tx1 - tx0)
                cv.create_text(x, y1 - 9, text='now' if hrs == 0 else f'-{hrs}h', fill='#fff1dc',
                               font=self.f_small, anchor='e' if hrs == 0 else 'center', tags='dyn')
            cur = st.cursor
            px = tx1 if cur is None else tx0 + max(0, min(1, 1 - (now - cur) / TIDE_SPAN)) * (tx1 - tx0)
            col = t['orb'] if cur is None else (t['red_l'], t['red'], t['red'])
            # a liquid droplet knob
            cv.create_oval(px - 12, ty - 12, px + 12, ty + 12, fill=col[2] if cur is None else col[1],
                           outline=lerp(t['rim'][0], '#ffffff', 0.5), width=2, tags='dyn')
            cv.create_oval(px - 9, ty - 9, px + 9, ty + 9, fill=col[1], outline='', tags='dyn')
            cv.create_oval(px - 7, ty - 9, px + 7, ty, fill=col[0], outline='', stipple='gray50', tags='dyn')
            cv.create_oval(px - 5, ty - 8, px + 1, ty - 3, fill='#ffffff', outline='', stipple='gray50', tags='dyn')
        cur = st.cursor
        label = time.strftime('%H:%M') if cur is None else '⏪ ' + time.strftime('%a %H:%M', time.localtime(cur))
        for dx, dy, col in ((1, 1, lerp(t['rim'][2], '#000000', 0.4)), (0, 0, '#fff6e6')):
            cv.create_text(x1 - 24 + dx, y0 + 24 + dy, text=label, anchor='e', fill=col, font=self.f_clock, tags='dyn')
        cv.create_text(x1 - 24, y0 + 46, text=f'timeline: {st.branch}', anchor='e', fill='#fff1dc',
                       font=self.f_small_b, tags='dyn')
        cv.create_text(g['pill'][0] + 36, g['hint_y'], text=self.hint_text, anchor='w', fill=t['fg'],
                       font=self.f_small, tags='dyn')
        if g['side']:
            self.draw_side(g['side'])

    def draw_side(self, rect):
        cv, t = self.cv, self.th
        x0, y0, x1, y1 = rect
        L, R = x0 + 26, x1 - 26
        y = y0 + 30
        cv.create_text(L, y, text='PULSE', anchor='w', fill=t['accent'], font=self.f_small_b, tags='dyn')
        y += 28
        used, total = mem_info()
        du, dt = disk_info()
        for label, frac, txt in (('cpu', self._cpu, f'{self._cpu * 100:.0f}%'),
                                 ('memory', used / max(total, 1), f'{used} MB'),
                                 ('disk', du / max(dt, 1), f'{du // 1024} GB')):
            cv.create_text(L, y, text=label, anchor='w', fill=t['fg'], font=self.f_small, tags='dyn')
            cv.create_text(R, y, text=txt, anchor='e', fill=t['dim'], font=self.f_small, tags='dyn')
            col = t['bad'] if frac > 0.9 else t['warn'] if frac > 0.7 else t['good']
            self.tube(L, y + 12, R, frac, col)
            y += 38
        from .settings import battery
        b = battery()
        if b:
            cv.create_text(L, y, text='battery', anchor='w', fill=t['fg'], font=self.f_small, tags='dyn')
            cv.create_text(R, y, text=f'{b[0]}% {b[1].lower()}', anchor='e', fill=t['dim'], font=self.f_small, tags='dyn')
            self.tube(L, y + 12, R, b[0] / 100, t['bad'] if b[0] < 15 else t['warn'] if b[0] < 35 else t['good'])
            y += 38
        ips = ip_addresses() if self._ips is None else self._ips
        self._ips = ips
        cv.create_oval(L, y - 5, L + 10, y + 5, fill=t['good'] if ips else t['red_l'],
                       outline=lerp(t['good'] if ips else t['red_l'], '#ffffff', 0.5), tags='dyn')
        cv.create_text(L + 18, y, text=(ips[0][1] if ips else 'offline'), anchor='w', fill=t['fg'], font=self.f_small, tags='dyn')
        y += 20
        cv.create_text(L, y, text=f'up {human_duration(uptime_seconds())}', anchor='w', fill=t['dim'], font=self.f_small, tags='dyn')
        y += 34
        jobs = self.session.running_jobs()
        if jobs:
            cv.create_text(L, y, text='WORKING', anchor='w', fill=t['accent'], font=self.f_small_b, tags='dyn')
            y += 22
            for j in jobs[-3:]:
                cv.create_text(L, y, text='⟳ ' + j['label'][:27], anchor='w', fill=t['warn'], font=self.f_small, tags='dyn')
                y += 20
            y += 14
        st = self.session.stream
        done = {e['ref'] for e in st.of('done')}
        tasks = [e for e in st.of('task') if e['id'] not in done]
        cv.create_text(L, y, text=f'OPEN TASKS  {len(tasks)}', anchor='w', fill=t['accent'], font=self.f_small_b, tags='dyn')
        y += 22
        for e in tasks[-5:]:
            cv.create_text(L, y, text='○ ' + e['text'][:26], anchor='w', fill=t['good'], font=self.f_small, tags='dyn')
            y += 20
        y += 16
        notes = st.of('note')
        if y < y1 - 40:
            cv.create_text(L, y, text=f'NOTES  {len(notes)}', anchor='w', fill=t['accent'], font=self.f_small_b, tags='dyn')
            y += 22
            for e in notes[-4:]:
                if y < y1 - 20:
                    cv.create_text(L, y, text='• ' + e['text'][:26], anchor='w', fill=t['warn'], font=self.f_small, tags='dyn')
                y += 20

    # ------------------------------------------------------------ the stream, drawn on glass
    def render(self):
        """Rebuild the list of display items from the Stream, then lay them out."""
        st = self.session.stream
        it = []
        evs = [e for e in st.visible() if e['kind'] != 'void'][-250:]
        if st.cursor is not None:
            it.append(('banner', f"⏪  Viewing {time.strftime('%a %H:%M:%S', time.localtime(st.cursor))} — "
                                 "the past is read-only. Say “now” to return, or “branch <name>” to fork from here."))
        shown = 0
        for e in evs:
            k = e['kind']
            if k == 'said':
                it.append(('said', f"› {e['text']}")); shown += 1
            elif k == 'result':
                for view in (e.get('data') or {}).get('views') or [{'kind': 'text', 'text': e['text']}]:
                    self.add_view(it, view)
            elif k == 'system':
                tag = 'ok' if e['text'].startswith('✓') else 'err' if e['text'].startswith('✗') else 'dim'
                it.append((tag, f"{time.strftime('%H:%M', time.localtime(e['ts']))}  {e['text']}"))
        for q, views in self.transient:
            it.append(('said', f'› {q}'))
            for view in views:
                self.add_view(it, view)
        if not shown and not self.transient:
            it += [('hero', 'KalebOS'),
                   ('welcome', 'There are no windows, files or menus here. Say what you want in the bar below. '
                               'Everything you do is kept on one timeline that you can search, rewind and branch.'),
                   ('gap', 10)]
            for line in ('note buy milk', 'power flashlight', 'wifi scan', 'install htop', 'rewind 5 minutes', 'circuits', 'help'):
                it.append(('mono', '    ' + line))
        self.items = it
        self._last_n = len(st.events)
        self.reflow()
        self.draw_dynamic()

    def add_view(self, it, v):
        k = v['kind']
        if k == 'text':
            it.append(('text', v['text']))
        elif k == 'card':
            title = v['title']
            bad = title in ('That did not work', 'Kaleb error', 'The past is read-only', 'Offline', 'No internet yet')
            it.append(('err' if bad else 'title', title))
            for ln in (v['body'] or '').split('\n') if v['body'] else []:
                it.append(('mono', ln))
        elif k == 'table':
            hs, rows = v['headers'], v['rows']
            w = [len(h) for h in hs]
            for r in rows:
                for i, c in enumerate(r):
                    w[i] = max(w[i], len(c))
            it.append(('thead', '  '.join(h.upper().ljust(w[i]) for i, h in enumerate(hs)).rstrip()))
            for r in rows:
                it.append(('mono', '  '.join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip()))
        elif k == 'bars':
            for label, frac, txt in v['rows']:
                it.append(('bar', label, frac, txt))
        elif k == 'circuit':
            it.append(('circ', v))
        elif k == 'chart':
            it.append(('chart', v))
        elif k == 'graph':
            it.append(('graph', v))

    def reflow(self):
        """Word-wrap items into positioned rows and redraw."""
        if not getattr(self, 'sc_rect', None):
            return
        x0, y0, x1, y1 = self.sc_rect
        width = x1 - x0 - 44
        th = self.th
        F = {'said': (self.f_mono_b, th['accent'], 6), 'text': (self.f_sans, th['fg'], 18),
             'welcome': (self.f_sans, th['fg'], 18), 'title': (self.f_title, th['fg'], 18),
             'err': (self.f_title, th['bad'], 18), 'mono': (self.f_mono, th['fg'], 18),
             'thead': (self.f_mono_b, th['accent2'], 18), 'dim': (self.f_small, th['dim'], 18),
             'ok': (self.f_small_b, th['good'], 18), 'hero': (self.f_hero, th['accent'], 18),
             'banner': (self.f_title, th['fg'], 18)}
        wrap_kinds = {'text', 'welcome', 'title', 'err', 'banner', 'dim', 'ok'}
        rows, y = [], 14
        for item in self.items:
            kind = item[0]
            if kind == 'gap':
                y += item[1]
                continue
            if kind == 'bar':
                rows.append((y, 'bar', item, None, None, 18))
                y += self.f_mono.metrics('linespace') + 4
                continue
            if kind == 'graph':
                rows.append((y, 'graph', item[1], None, None, 0))
                y += 330
                continue
            if kind == 'chart':
                rows.append((y, 'chart', item[1], None, None, 0))
                y += 196
                continue
            if kind == 'circ':
                d = item[1]
                nr = max([n['row'] for n in d['nodes']] or [0]) + 1
                h = 34 + nr * 46 + 14
                rows.append((y, 'circ', d, None, None, h))
                y += h + 10
                continue
            font, color, ind = F[kind]
            ls = font.metrics('linespace')
            if kind == 'said':
                y += 12
            if kind == 'hero':
                y += 14
            text = item[1]
            lines = self.wrap(text, font, width - ind) if kind in wrap_kinds else [text]
            if kind == 'banner':
                rows.append((y - 2, 'bannerbox', (len(lines), ls), None, None, 0))
            for ln in lines:
                rows.append((y, kind, ln, font, color, ind))
                y += ls + (2 if kind != 'mono' and kind != 'thead' else 0)
            if kind in ('title', 'err'):
                y += 1
            if kind == 'banner':
                y += 10
        self.rows, self.total_h = rows, y + 16
        self.draw_stream()

    def wrap(self, text, font, width):
        out = []
        for para in text.split('\n'):
            words, cur = para.split(' '), ''
            for w in words:
                trial = (cur + ' ' + w) if cur else w
                if font.measure(trial) <= width or not cur:
                    cur = trial
                else:
                    out.append(cur)
                    cur = w
            out.append(cur)
        return out

    def draw_stream(self):
        sc, th = self.sc, self.th
        sc.delete('t')
        x0, y0, x1, y1 = self.sc_rect
        vh, vw = y1 - y0, x1 - x0
        self.graph_hits = []
        max_scroll = max(0, self.total_h - vh)
        if self.stick:
            self.scroll = max_scroll
        self.scroll = max(0, min(self.scroll, max_scroll))
        top, bot = self.scroll - 30, self.scroll + vh + 30
        for (y, kind, a, font, color, ind) in self.rows:
            if y < top or y > bot:
                continue
            yy = y - self.scroll
            if kind == 'bannerbox':
                n, ls = a
                sc.create_polygon(rr_points(10, yy - 4, vw - 10, yy + n * (ls + 2) + 6, 12), smooth=True,
                                  fill=th['red'], outline=th['red_l'], tags='t')
                continue
            if kind == 'bar':
                label, frac, txt = a[1], a[2], a[3]
                sc.create_text(ind + 18, yy, anchor='nw', text=label, font=self.f_mono, fill=th['fg'], tags='t')
                bx0, bx1 = ind + 18 + self.f_mono.measure('memory  '), ind + 18 + self.f_mono.measure('memory  ') + 220
                sc.create_polygon(rr_points(bx0, yy + 3, bx1, yy + 15, 6), smooth=True, fill=lerp(th['glass'], '#000000', 0.5),
                                  outline=lerp(th['glass'], '#ffffff', 0.3), tags='t')
                w = max(12, (bx1 - bx0) * max(0.01, min(1, frac)))
                col = th['bad'] if frac > 0.9 else th['warn'] if frac > 0.7 else th['rim'][1]
                sc.create_polygon(rr_points(bx0 + 1, yy + 4, bx0 + w - 1, yy + 14, 5), smooth=True, fill=col, outline='', tags='t')
                sc.create_polygon(rr_points(bx0 + 4, yy + 4, bx0 + w - 4, yy + 8, 2), smooth=True, fill=lerp(col, '#ffffff', 0.6),
                                  outline='', stipple='gray50', tags='t')
                sc.create_text(bx1 + 14, yy, anchor='nw', text=txt, font=self.f_mono, fill=th['fg'], tags='t')
                continue
            if kind == 'circ':
                self.draw_circuit(a, yy, vw, ind)
                continue
            if kind == 'chart':
                self.draw_chart(a, yy, vw, ind)
                continue
            if kind == 'graph':
                self.draw_graph(a, yy, vw)
                continue
            if kind == 'said':
                sc.create_text(ind + 18, yy, anchor='nw', text=a, font=font, fill=color, tags='t')
                continue
            sc.create_text(ind + 18, yy, anchor='nw', text=a, font=font, fill=color, tags='t')
        # a slim glass scroll indicator
        if self.total_h > vh:
            h = max(30, vh * vh / self.total_h)
            ty = (vh - h) * (self.scroll / max(1, max_scroll))
            sc.create_polygon(rr_points(vw - 8, ty + 4, vw - 3, ty + h - 4, 2), smooth=True,
                              fill=lerp(th['rim'][1], '#ffffff', 0.35), outline='', tags='t')

    GLYPH = {'Battery': '\u26a1', 'Ground': '\u23da', 'Lamp': '\u25ef', 'Out': '\u25b7', 'Clock': '\u223f',
             'Sense': '\u25c9', 'Act': '\u2699', 'Button': '\u25a3', 'Not': '\u00ac', 'And': '&', 'Or': '\u22651',
             'Xor': '\u2295', 'Switch': '\u2438', 'Counter': '#', 'Latch': 'SR', 'FlipFlop': 'D'}

    def circ_frame(self, d):
        """The voltages to show right now: live from the machine, or the recorded run, looped."""
        if d.get('live'):
            c = self.session.interp.globals.vars.get(d['name'])
            if c is not None and hasattr(c, 'state'):
                return c.state(), -1, 0
        fr = d['frames']
        if not fr:
            return [0.0] * len(d['nodes']), 0, 0
        key = id(d)
        i = self.circ_i.get(key, 0)
        return fr[min(i, len(fr) - 1)], min(i, len(fr) - 1), len(fr)

    def draw_graph(self, d, y0, vw):
        """A spatial graph: nodes laid out by a force simulation; each node is a button that runs its action."""
        sc, th = self.sc, self.th
        x0, x1, top, bot = 40, vw - 40, y0 + 34, y0 + 300
        sc.create_text(x0, y0 + 4, anchor='nw', text=d['title'], font=self.f_title, fill=th['fg'], tags='t')
        sc.create_polygon(rr_points(x0 - 12, top - 8, x1 + 12, bot + 8, 10), smooth=True, fill=lerp(th['glass'], '#ffffff', 0.12),
                          outline=lerp(th['glass'], '#ffffff', 0.5), tags='t')
        pad = 46
        pos = {n['id']: (x0 + pad + n['x'] * (x1 - x0 - 2 * pad), top + 24 + n['y'] * (bot - top - 48)) for n in d['nodes']}
        for a, b in d['edges']:
            sc.create_line(*pos[a], *pos[b], fill=lerp(th['accent'], th['glass'], 0.4), width=2, tags='t')
        cols = {'note': th['accent'], 'task': th['warn'], 'project': th['good']}
        for n in d['nodes']:
            x, y = pos[n['id']]
            c = cols.get(n['kind'], th['accent2'])
            sc.create_oval(x - 9, y - 9, x + 9, y + 9, fill=c, outline=lerp(c, '#ffffff', 0.7), width=2, tags='t')
            sc.create_text(x, y + 13, anchor='n', text=n['label'], font=self.f_small, fill=th['fg'], tags='t')
            self.graph_hits.append((id(d), y0 - 0, x, y, n.get('action', '')))
        self.graph_y = getattr(self, 'graph_y', {})
        self.graph_y[id(d)] = y0
        if d.get('note'):
            sc.create_text(x0, bot + 12, anchor='nw', text=d['note'], font=self.f_small, fill=th['dim'], tags='t')

    def draw_chart(self, d, y0, vw, ind, sc=None):
        """A real chart: gridlines, one line per series (area under the first), legend and min/max labels."""
        sc, th = sc or self.sc, self.th
        y0 += 16
        x0, x1, top, bot = ind + 22, vw - 30, y0 + 26, y0 + 136
        sc.create_text(x0, y0 - 6, anchor='nw', text=d['title'] + (f"   ({d['unit']})" if d['unit'] else ''), font=self.f_title, fill=th['fg'], tags='t')
        sc.create_polygon(rr_points(x0 - 6, top - 4, x1 + 6, bot + 6, 8), smooth=True, fill=lerp(th['glass'], '#ffffff', 0.15),
                          outline=lerp(th['glass'], '#ffffff', 0.5), tags='t')
        allv = [v for s in d['series'] for v in s['pts']] or [0]
        lo, hi = min(0.0, min(allv)), max(allv + [0.0])
        if hi - lo < 1e-6:
            hi = lo + 1
        for g in range(5):
            gy = top + (bot - top) * g / 4
            sc.create_line(x0, gy, x1, gy, fill=lerp(th['glass'], '#ffffff', 0.45), tags='t')
            sc.create_text(x0 + 2, gy - 1, anchor='sw', text=f"{hi - (hi - lo) * g / 4:.3g}", font=self.f_small, fill=th['dim'], tags='t')
        cols = [th['accent'], th['accent2'], th['warn'], th['good'], th['bad']]
        style = d.get('style', 'line')
        for si, s in enumerate(d['series']):
            pts = s['pts']
            if not pts:
                continue
            c = cols[si % len(cols)]
            if style == 'bar':
                n = len(pts)
                bw = (x1 - x0) / max(n, 1)
                for i, v in enumerate(pts):
                    bx = x0 + i * bw
                    by = bot - (v - lo) / (hi - lo) * (bot - top)
                    sc.create_rectangle(bx + 2, by, bx + bw - 2, bot, fill=c, outline='', tags='t')
                if d.get('labels'):
                    for i, lab in enumerate(d['labels'][:n]):
                        if n <= 14 or i % max(1, n // 12) == 0:
                            sc.create_text(x0 + i * bw + bw / 2, bot + 8, text=lab[:8], font=self.f_small, fill=th['dim'], tags='t')
                break
            n = len(pts)
            xy = [(x0 + (x1 - x0) * i / max(n - 1, 1), bot - (v - lo) / (hi - lo) * (bot - top)) for i, v in enumerate(pts)]
            if len(xy) == 1:
                xy = [(x0, xy[0][1]), (x1, xy[0][1])]
            if si == 0 and len(xy) > 1:
                sc.create_polygon([(x0, bot)] + xy + [(xy[-1][0], bot)], fill=lerp(lerp(th['glass'], '#ffffff', 0.15), c, 0.28), outline='', tags='t')
            sc.create_line(*[q for p in xy for q in p], fill=c, width=2, smooth=len(xy) > 3, tags='t')
            sc.create_oval(xy[-1][0] - 3, xy[-1][1] - 3, xy[-1][0] + 3, xy[-1][1] + 3, fill=c, outline='', tags='t')
        lx = x1
        for si, s in reversed(list(enumerate(d['series']))):
            lab = s['name']
            lx -= self.f_small.measure(lab) + 22
            sc.create_rectangle(lx, y0 + 6, lx + 10, y0 + 14, fill=cols[si % len(cols)], outline='', tags='t')
            sc.create_text(lx + 14, y0 + 3, anchor='nw', text=lab, font=self.f_small, fill=th['fg'], tags='t')
        if d.get('labels') and style != 'bar':
            sc.create_text(x0, bot + 8, anchor='nw', text=d['labels'][0], font=self.f_small, fill=th['dim'], tags='t')
            sc.create_text(x1, bot + 8, anchor='ne', text=d['labels'][-1], font=self.f_small, fill=th['dim'], tags='t')
        if d.get('note'):
            sc.create_text(x0, bot + 22, anchor='nw', text=d['note'], font=self.f_small, fill=th['dim'], tags='t')

    def draw_circuit(self, d, y0, vw, ind, sc=None, frame=None, hit=None, mark=(), header=True):
        sc, th = sc or self.sc, self.th
        volts, i, n = frame or self.circ_frame(d)
        nodes = d['nodes']
        ncols = max([nd['col'] for nd in nodes] or [0]) + 1
        left, top = ind + 22, y0 + 30
        avail = vw - left - 40
        bw, bh = max(58, min(88, avail / ncols - 20)), 30
        gap = max(14, min(90, (avail - bw) / max(ncols - 1, 1) - bw)) if ncols > 1 else 40
        pos = {nd['id']: (left + nd['col'] * (bw + gap), top + nd['row'] * 46) for nd in nodes}
        hot, cold = th['warn'], lerp(th['glass'], '#ffffff', 0.35)
        if header:
            state = 'LIVE' if d.get('live') else (f"tick {i}/{n - 1}" + ('  \u23f8' if id(d) in self.circ_pause else '  \u25b6') if n else 'idle')
            sc.create_text(ind + 18, y0 + 4, anchor='nw', text=f"\u26a1 {d['name']}", font=self.f_title, fill=th['accent'], tags='t')
            sc.create_text(vw - 30, y0 + 6, anchor='ne', text=state + '   (click to pause)', font=self.f_small, fill=th['dim'], tags='t')
        # wires first
        for a, b in d['edges']:
            ax, ay = pos[a][0] + bw, pos[a][1] + bh / 2
            bx, by = pos[b][0], pos[b][1] + bh / 2
            v = volts[a] if a < len(volts) else 0
            on = v >= 2.5
            mid = (ax + bx) / 2 if bx > ax else ax + 12
            pts = [ax, ay, mid, ay, mid, by, bx, by] if bx > ax else [ax, ay, ax + 12, ay, ax + 12, by - 22, bx - 12, by - 22, bx - 12, by, bx, by]
            col = lerp(cold, hot, min(1, v / 5)) if v > 0 else lerp(th['glass'], '#000000', 0.15)
            if on:
                sc.create_line(*pts, fill=lerp(hot, '#ffffff', 0.2), width=7, stipple='gray25', tags='t')
            sc.create_line(*pts, fill=col, width=3 if on else 2, tags='t')
        for nd in nodes:
            x, y = pos[nd['id']]
            v = volts[nd['id']] if nd['id'] < len(volts) else 0
            on = v >= 2.5
            k = nd['kind']
            lamp = k in ('Lamp', 'Act')
            if lamp and on:
                sc.create_oval(x - 6, y - 8, x + bw + 6, y + bh + 8, fill=th['warn'], outline='', stipple='gray25', tags='t')
            fill = lerp(th['glass'], th['warn'], 0.55) if (lamp and on) else lerp(th['glass'], '#ffffff', 0.12 if on else 0.04)
            marked = nd['id'] in mark
            if hit is not None:
                hit.append((x, y, x + bw, y + bh, nd))
            if marked:
                sc.create_polygon(rr_points(x - 4, y - 4, x + bw + 4, y + bh + 4, 12), smooth=True, fill='', outline=th['accent2'], width=3, tags='t')
            sc.create_polygon(rr_points(x, y, x + bw, y + bh, 9), smooth=True, fill=fill,
                              outline=hot if on else lerp(th['glass'], '#ffffff', 0.3), width=2 if on else 1, tags='t')
            sc.create_polygon(rr_points(x + 4, y + 2, x + bw - 4, y + 9, 3), smooth=True, fill='#ffffff', outline='', stipple='gray12', tags='t')
            g = self.GLYPH.get(k, '')
            tx = x + 7
            if g:
                sc.create_text(tx, y + bh / 2, anchor='w', text=g, font=self.f_small_b, fill=th['fg'], tags='t')
                tx += 17
            room = max(3, int((x + bw - tx - 2) / 6.2))
            nm = nd['name'] if len(nd['name']) <= room else nd['name'][:room - 1] + '\u2026'
            sc.create_text(tx, y + bh / 2 - 6, anchor='w', text=nm, font=self.f_small, fill=th['fg'], tags='t')
            sc.create_text(tx, y + bh / 2 + 7, anchor='w', text=f'{v:g}V', font=self.f_small, fill=hot if on else th['dim'], tags='t')

    def chart_tick(self):
        """Live surfaces: charts that carry a `live` spec are refreshed from the Observatory every 2 seconds."""
        changed = False
        try:
            for r in self.rows:
                a = r[2] if r[1] == 'chart' else None
                if a and a.get('live'):
                    with self.session.interp_lock:
                        v = self.session.submit_internal('chart ' + a['live'])
                    if v and v[0].get('kind') == 'chart':
                        a['series'], a['labels'] = v[0]['series'], v[0]['labels']
                        changed = True
        except Exception:
            pass
        if changed and self.sc_rect:
            self.draw_stream()
        self.after(2000, self.chart_tick)

    def circ_tick(self):
        """Advance every visible circuit animation one tick (and redraw while one is moving)."""
        moving = False
        for (y, kind, a, f, c, ind) in self.rows:
            if kind != 'circ':
                continue
            if a.get('live'):
                moving = True
            elif a['frames'] and id(a) not in self.circ_pause:
                i = self.circ_i.get(id(a), 0) + 1
                self.circ_i[id(a)] = 0 if i >= len(a['frames']) + 3 else i      # hold the last frame a moment, then loop
                moving = True
        if moving and self.sc_rect:
            self.draw_stream()
        self.after(350, self.circ_tick)

    def circ_click(self, e):
        for gid, y0, gx, gy, action in getattr(self, 'graph_hits', []):
            if action and abs(e.x - gx) < 14 and abs(e.y - gy) < 14:
                self.entry.delete(0, 'end')
                self.entry.insert(0, action)
                self.on_submit()
                return
        for (y, kind, a, f, c, ind) in self.rows:
            if kind == 'circ':
                top = y - self.scroll
                if top <= e.y <= top + 34 + (max(n['row'] for n in a['nodes']) + 1) * 46 + 14:
                    if id(a) in self.circ_pause:
                        self.circ_pause.discard(id(a))
                    else:
                        self.circ_pause.add(id(a))
                    self.draw_stream()
                    return
        self.entry.focus_set()

    def wheel(self, n):
        self.stick = False
        self.scroll += n * 24
        vh = self.sc_rect[3] - self.sc_rect[1]
        if self.scroll >= self.total_h - vh:
            self.stick = True
        self.draw_stream()
        return 'break'

    # ------------------------------------------------------------ the Tide interaction
    def on_click(self, e):
        g = self._geom
        if not g or not hasattr(self, 'tide_x'):
            return
        x0, y0, x1, y1 = g['head']
        if not (y0 <= e.y <= y1):
            return
        tx0, tx1 = self.tide_x
        if e.x < tx0 - 14 or e.x > tx1 + 18:
            return
        f = (e.x - tx0) / (tx1 - tx0)
        st = self.session.stream
        if f >= 0.985:
            st.now()
        else:
            st.rewind_to(time.time() - (1 - max(0, f)) * TIDE_SPAN)
        self.transient = []
        self.stick = True
        self.render()

    def step(self, secs):
        st = self.session.stream
        new = (st.cursor if st.cursor is not None else time.time()) + secs
        if new >= time.time():
            st.now()
        else:
            st.rewind_to(new)
        self.stick = True
        self.render()
        return 'break'

    # ------------------------------------------------------------ timers
    def tick(self):
        self._cpu = cpu_fraction()
        mins = self.session.settings().get('autolock', 0)
        if mins and not self.locker and time.time() - self._last_input > mins * 60:
            self.show_lock()
        if time.time() - getattr(self, '_last_snap', 0) > 60:
            self._last_snap = time.time()
            threading.Thread(target=self.session.maybe_snapshot, daemon=True).start()   # files follow the timeline
        if int(time.time()) % 20 < 2:
            self._ips = None
        if len(self.session.stream.events) != self._last_n and not self.busy:
            self.render()       # a background job finished
        else:
            self.draw_dynamic()
        if self.kiosk:
            if os.environ.get('KALEBOS_AUTORES', '1') != '0':
                try:  # follow the hypervisor window size
                    subprocess.run(['xrandr', '--auto'], capture_output=True, timeout=3)
                except (OSError, subprocess.SubprocessError):
                    pass
            sw, sh = screen_size(self)
            if (self.winfo_width(), self.winfo_height()) != (sw, sh):
                self.geometry(f'{sw}x{sh}+0+0')
        self.after(2000, self.tick)

    def poll(self):
        try:
            text, views, was_past = self.results.get_nowait()
        except queue.Empty:
            if self._pending_lock:
                self._pending_lock = False
                self.show_lock()
            self.after(60, self.poll)
            return
        self.busy = False
        if self._pending_lock:
            self._pending_lock = False
            self.after(50, self.show_lock)
        if self._pending_edit:
            name, self._pending_edit = self._pending_edit, None
            self.after(50, lambda: self.open_editor(name))
        if self._pending_surface:
            sf, self._pending_surface = self._pending_surface, None
            self.after(50, lambda: self.open_surface(sf))
        if self._pending_theme:
            name, self._pending_theme = self._pending_theme, None
            self.apply_theme(name)
        if self.session.stream.cursor is not None:
            self.transient.append((text, views))
        else:
            self.transient = []
        self.stick = True
        self.render()
        self.on_key()
        self.after(60, self.poll)

    # ------------------------------------------------------------ input
    def set_hint(self, s):
        self.hint_text = s
        self.draw_dynamic()

    def on_key(self, e=None):
        if e is not None and e.keysym in ('Return', 'Up', 'Down', 'Tab', 'Control_L', 'Control_R', 'Prior', 'Next'):
            return
        text = self.entry.get()
        self.suggestions = self.session.suggest(text)
        if self.busy:
            self.set_hint('working…')
        elif text.strip() and self.suggestions:
            self.set_hint('   '.join(p for p, _ in self.suggestions[:4]) + '          tab ⇥ completes')
        elif not text.strip():
            self.set_hint('say what you want  ·  try: note, power flashlight, wifi scan, install, rewind, help')
        else:
            self.set_hint('not an intent — will run as Kaleb code')

    def on_tab(self, e):
        if self.suggestions:
            lit = self.suggestions[0][0].split('{')[0]
            self.entry.delete(0, 'end')
            self.entry.insert(0, lit)
        return 'break'

    def hist(self, d):
        if not self.history:
            return 'break'
        self.hist_i = max(0, min(len(self.history), self.hist_i + d))
        self.entry.delete(0, 'end')
        if self.hist_i < len(self.history):
            self.entry.insert(0, self.history[self.hist_i])
        return 'break'

    def on_submit(self, e=None):
        text = self.entry.get().strip()
        if not text or self.busy:
            return
        self.entry.delete(0, 'end')
        self.history.append(text)
        self.hist_i = len(self.history)
        self.busy = True
        self.set_hint('working…')
        was_past = self.session.stream.cursor is not None

        def work():
            try:
                views = self.session.submit(text)
            except Exception as ex:  # never let the shell die
                views = [{'kind': 'card', 'title': 'That did not work', 'body': f'{type(ex).__name__}: {ex}'}]
            self.results.put((text, views, was_past))

        threading.Thread(target=work, daemon=True).start()


def _announce_ready(app):
    """CI boots the ISO with `kalebos.selftest`; once the shell is up and has drawn, tell the self-test service,
    which reports it on the serial console (this user cannot write the serial port itself)."""
    try:
        with open('/proc/cmdline') as f:
            if 'kalebos.selftest' not in f.read():
                return
        app.update_idletasks()
        from .selftest import GUI_READY
        with open(GUI_READY, 'w') as f:
            f.write('ready\n')
    except OSError:
        pass


def main():
    app = App()
    app.after(4000, lambda: _announce_ready(app))
    app.mainloop()


if __name__ == '__main__':
    main()
