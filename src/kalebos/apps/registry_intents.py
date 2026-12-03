"""Application discovery: no menu. Say what you want; find apps by what they can do; pin favourites;
write your own apps in Kaleb and share them as .kbapp bundles."""
import json
import os
import re
import zipfile

from kaleb.lexer import KalebError
from kaleb.values import Builtin, KFunc, show
from ..host import Card, Table
from ..stream import home_dir

SCAN = [  # (regex over Kaleb source, permission it implies)
    (r'\bSys\.(run|runOk|job|pkgJob|priv)\b|Act\("run"', 'exec'), (r'\bNet\.|\bGuild\.', 'network'),
    (r'\bThings\.(copy|move|delete|make)\b|\bPrograms\.(delete|edit)\b', 'files'),
    (r'\bCHOAM\.(install|remove)\b|\bPkgs\.', 'packages'), (r'\bSettings\.|\bCodex\.', 'system'),
    (r'Act\(|\bKaleb\.live\b', 'circuits.live'), (r'\bStream\.emit\b|\.publish\(', 'stream.write')]


def scan_permissions(src):
    return sorted({p for rx, p in SCAN if re.search(rx, src)})


def install(session):
    reg = session.registry
    interp = session.interp
    st = session.stream
    session.user_apps = {}            # name -> KFunc handler
    pins_path = lambda: os.path.join(home_dir(), 'pins.json')

    def pins():
        try:
            return json.load(open(pins_path()))
        except (OSError, ValueError):
            return []

    def save_pins(p):
        json.dump(p, open(pins_path(), 'w'))

    def define(name, summary='', caps=None, perms=None, fn=None):
        """app("Tally", "counts things", List("count"), List("files")) { _x => Card(...) }"""
        if isinstance(summary, KFunc):
            fn, summary = summary, ''
        if fn is None:
            return Builtin('app', lambda f: define(name, summary, caps, perms, f))
        name = str(name)
        if name.lower() in session.apps:
            raise KalebError(f"'{name}' is a native application name")
        reg.user[name] = {'summary': str(summary), 'capabilities': [str(c) for c in (caps or [])],
                          'permissions': [str(p) for p in (perms or [])], 'depends': [],
                          'source': getattr(session, '_loading_file', None)}
        session.user_apps[name] = fn
        return None

    interp.register('app', Builtin('app', define))

    def launch(name):
        n = str(name).strip()
        app = session.apps.get(n.lower())
        if app:
            return app.launch()
        for un, fn in session.user_apps.items():
            if un.lower() == n.lower():
                st.publish('apps', 'launched', f'{un}', app=un)
                with session.as_app(un):
                    return interp.call(fn, None)
        return None

    def open_(name):
        v = launch(name)
        if v is not None:
            return v
        c = interp.globals.vars.get(name) or next((v for k, v in interp.globals.vars.items()
                                                   if k.lower() == str(name).lower() and hasattr(v, 'cname')), None)
        if c is not None and hasattr(c, 'cname'):
            return session.interp.call(interp.globals.vars['Kaleb'].members['view'], c) if False else \
                __import__('kalebos.host', fromlist=['CircuitView']).CircuitView(c.power() if not c.powered else c)
        return Card('Nothing to open', f"No application, circuit or program called '{name}'. Say  apps  to discover what is here.")

    def apps_table(entries):
        pn = set(p.lower() for p in pins())
        rows = [[('★ ' if e['name'].lower() in pn else '') + e['name'], e['kind'], e['summary'][:60]] for e in entries]
        return Table(['application', 'kind', 'what it does'], rows)

    def apps_():
        return apps_table(reg.entries())

    def find_app(q):
        r = reg.search(q)
        return apps_table(r) if r else Card('No application does that', f"Nothing matches '{q}'. You can write one: say  new app {str(q).split()[0] if q else 'Mine'}")

    def about(name):
        e = reg.find(name)
        if not e:
            raise KalebError(f"no application called '{name}'")
        body = [e['summary'], '', 'capabilities: ' + (', '.join(e['capabilities']) or '-'),
                'permissions:  ' + (', '.join(e['permissions']) or 'none'),
                'depends:      ' + (', '.join(e['depends']) or 'none'), 'kind:         ' + e['kind']]
        if session.houses:
            g = session.houses.granted(e['name'])
            body.append('granted:      ' + (', '.join(sorted(g)) or 'nothing' if e['kind'] == 'user' else 'full (native)'))
        return Card(e['name'], '\n'.join(body))

    def pin(name):
        e = reg.find(name)
        if not e:
            raise KalebError(f"no application called '{name}'")
        p = pins()
        if e['name'] not in p:
            p.append(e['name'])
            save_pins(p)
        st.publish('apps', 'pinned', e['name'], app=e['name'])
        return f"Pinned {e['name']}."

    def unpin(name):
        p = [x for x in pins() if x.lower() != str(name).lower()]
        save_pins(p)
        return f'Unpinned {name}.'

    def pinned():
        p = pins()
        return Table(['pinned', 'open with'], [[n, f'open {n.lower()}'] for n in p]) if p else \
            Card('Nothing pinned', 'Pin what you use:  pin spice')

    def new_app(name):
        name = re.sub(r'[^A-Za-z0-9]', '', str(name)) or 'Mine'
        cap = name[:1].upper() + name[1:]
        p = session.program_path(name.lower() + '_app')
        if not os.path.exists(p):
            with open(p, 'w') as f:
                f.write(f'''// {cap}: an application written in Kaleb. `open {cap}` launches it. Edit with: edit {name.lower()}_app
app("{cap}", "describe what it does", List("example"), List()) {{ _x =>
  Card("{cap}", "Hello from {cap}. Change me.\\nThe time is " + Time.clock(Time.now))
}}
''')
        session.on_edit and session.on_edit(os.path.basename(p)[:-3])
        return Card(f'New app: {cap}', f'{p}\nSave it (Ctrl+S) then say  open {cap}.')

    def share(name):
        e = reg.find(name)
        if not e or e['kind'] != 'user':
            raise KalebError(f"'{name}' is not an app you wrote in Kaleb")
        src = e.get('source')
        if not src or not os.path.exists(src):
            raise KalebError('its source file is not on disk')
        from ..things import things_dir
        out = os.path.join(things_dir(), e['name'] + '.kbapp')
        src_text = open(src).read()
        manifest = {'name': e['name'], 'summary': e['summary'], 'capabilities': e['capabilities'],
                    'permissions': sorted(set(e['permissions']) | set(scan_permissions(src_text))), 'format': 1,
                    'file': os.path.basename(src)}
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json', json.dumps(manifest, indent=1))
            z.writestr(manifest['file'], src_text)
        st.publish('apps', 'shared', e['name'], app=e['name'])
        return Card('Shared', f"{out}\nPermissions it will ask for: {', '.join(manifest['permissions']) or 'none'}")

    def install_app(path):
        from ..things import resolve
        p = resolve(path)
        with zipfile.ZipFile(p) as z:
            man = json.loads(z.read('manifest.json'))
            fn = os.path.basename(man.get('file', ''))
            if not fn.endswith('.kb') or '/' in fn:
                raise KalebError('bad bundle')
            src = z.read(fn).decode()
        # a bundle is checked before it runs anywhere: parse it in a sandbox with no machine access
        from kaleb.interp import Interpreter
        Interpreter(out=lambda s: None).run(src)
        need = sorted(set(man.get('permissions', [])) | set(scan_permissions(src)))
        dest = session.program_path(os.path.splitext(fn)[0])
        open(dest, 'w').write(src)
        session._loading_file = dest
        try:
            interp.run(src)
        finally:
            session._loading_file = None
        st.publish('apps', 'installed', man.get('name', fn), app=man.get('name'), permissions=need)
        return Card('App installed: ' + man.get('name', fn),
                    'It starts with NO permissions. It asks for: ' + (', '.join(need) or 'nothing') +
                    '\nGrant only what you trust:  allow ' + man.get('name', fn) + ' <permission>\nThen:  open ' + man.get('name', fn))

    P = session.py_intent
    P(['apps', 'applications', 'what can i open'], 'apps - everything you can open (native, yours, shared)', apps_)
    P(['find app {q}', 'what can {q}', 'which app can {q}', 'app for {q}'], 'find app <what you want to do> - search apps by capability', find_app)
    P(['open {name}', 'launch {name}', 'start app {name}'], 'open <app> - launch an application', open_)
    P(['about app {name}', 'inspect app {name}'], 'about app <name> - what it does and what it may touch', about)
    P(['pin {name}'], 'pin <app> - keep it close', pin)
    P(['unpin {name}'], 'unpin <app>', unpin)
    P(['pinned', 'favourites'], 'pinned - your pinned apps', pinned)
    P(['new app {name}'], 'new app <name> - write your own application in Kaleb', new_app)
    P(['share app {name}'], 'share app <name> - export as a .kbapp bundle in ~/things', share)
    P(['install app {path}'], 'install app <bundle.kbapp> - add a shared app (starts with no permissions)', install_app)
