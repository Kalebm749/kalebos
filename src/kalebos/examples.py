"""Example programs that ship with KalebOS: sorting, data structures, search, dynamic programming, classes, circuits.

    examples                list them          example <name>        read one
    try example <name>      copy it to your programs and run it      copy example <name>    copy only
    ide example <name>      copy into the IDE project "examples" and open the IDE with it"""
import os
import re
import shutil

from kaleb.lexer import KalebError

from . import host
from .stream import home_dir
from .things import things_dir

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'examples')


def catalog():
    out = []
    for f in sorted(os.listdir(DIR)):
        if not f.endswith('.kb'):
            continue
        lines = open(os.path.join(DIR, f)).read().split('\n')
        title = lines[0].lstrip('/ ').strip() if lines and lines[0].startswith('//') else ''
        teaches = next((l.lstrip('/ ').strip()[len('Teaches:'):].strip() for l in lines[:6] if l.lstrip('/ ').strip().startswith('Teaches:')), '')
        out.append((f[:-3], title, teaches))
    return out


def find(name):
    name = re.sub(r'[^A-Za-z0-9_-]', '', str(name).strip().lower().replace(' ', '_'))
    p = os.path.join(DIR, name + '.kb')
    if os.path.exists(p):
        return name, p
    near = [n for n, _, _ in catalog() if name and (name in n or n in name)]
    raise KalebError(f"no example called '{name}'." + (f'  Did you mean: {", ".join(near)}?' if near else '  Say  examples  to list them.'))


def install(session):
    def listing():
        rows = [[n, t, ''] for n, t, _ in catalog()]
        return [host.Table(['example', 'what it is', ''], [[n, t.split(':')[0] if len(t) > 60 else t, ''] for n, t, _ in catalog()]),
                host.Card('Examples', f'{len(rows)} programs.  example <name> reads one;  try example <name> runs it;  ide example <name> opens it in the IDE.')]

    def show_example(name):
        n, p = find(name)
        src = open(p).read()
        return host.Card(n, src.rstrip() + f'\n\ntry example {n}   runs it     copy example {n}   makes your own copy     ide example {n}   opens it in the IDE')

    def copy_to_programs(name):
        n, p = find(name)
        dest = n
        k = 2
        while os.path.exists(session.program_path(dest)):
            dest = f'{n}{k}'
            k += 1
        shutil.copyfile(p, session.program_path(dest))
        return n, dest

    def copy_example(name):
        n, dest = copy_to_programs(name)
        return host.Card('Copied', f'{n}.kb is now your program "{dest}".  run {dest}   edit {dest}')

    def try_example(name):
        n, dest = copy_to_programs(name)
        try:
            v = session.run_program(dest)
        except KalebError as e:
            return host.Card(f'{n} failed', str(e))
        out = v if isinstance(v, list) else ([host.Card(f'{n} ran', f'Your copy is the program "{dest}".')] if v is None else [host.Card(f'{n} ran', f'Your copy is the program "{dest}".'), host.Card('Result', str(v))])
        return out

    def ide_example(name):
        n, p = find(name)
        proj = os.path.join(things_dir(), 'projects', 'examples')
        os.makedirs(proj, exist_ok=True)
        shutil.copyfile(p, os.path.join(proj, n + '.kb'))
        d = os.path.join(home_dir(), 'ide')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'last'), 'w') as f:
            f.write('examples')
        return session.submit('ide')

    P = session.py_intent
    P(['examples', 'show examples', 'example programs'], 'examples - sample programs: sorting, data structures, algorithms, classes, circuits', listing)
    P(['example {name}', 'show example {name}', 'read example {name}'], 'example <name> - read one of the example programs', show_example)
    P(['try example {name}', 'run example {name}'], 'try example <name> - copy an example to your programs and run it', try_example)
    P(['copy example {name}'], 'copy example <name> - make your own editable copy of an example', copy_example)
    P(['ide example {name}'], 'ide example <name> - open an example in the IDE', ide_example)
