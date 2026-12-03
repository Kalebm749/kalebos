"""Boot self-test: `python3 -m kalebos.selftest` exercises the system headlessly and prints one marker line.

    KALEBOS-SELFTEST: PASS ...     or     KALEBOS-SELFTEST: FAIL <what>

The ISO runs it at boot when the kernel command line has `kalebos.selftest` (service kalebos-selftest), writing to the serial
console so CI can read the result, then powers off. It uses a throwaway home so nothing persists."""
import json
import os
import shutil
import sys
import tempfile
import time


def checks():
    from . import __version__

    yield 'version', lambda: bool(__version__) and not __version__.endswith('dev')

    def session():
        from .runtime import Session
        s = Session()
        assert not s.errors, s.errors
        return s

    s = session()
    flat = lambda views: json.dumps(views)
    yield 'session loads every intent and app', lambda: len(s.intents) > 100 and len(s.registry.entries()) >= 14
    yield 'lens: notes round trip', lambda: 'selftest note' in flat(s.submit('note selftest note') + s.submit('notes'))
    yield 'kaleb: arithmetic', lambda: s.submit('(1 to 10).sum')[0].get('text', '').strip() == '55'
    yield 'examples ship', lambda: 'mergesort' in flat(s.submit('examples')) and '1 3 3 9 10 27' in flat(s.submit('try example mergesort'))
    yield 'circuits power', lambda: 'lit' in flat(s.submit('power flashlight')).lower() or 'bulb' in flat(s.submit('power flashlight')).lower()

    def kaleb_self_hosted():
        from kaleb import selfhost
        out = []
        selfhost.run('println(List(3,1,2).sorted)', 1, out=out.append)
        return ''.join(out).strip() == 'List(1, 2, 3)'
    yield 'kaleb written in kaleb', kaleb_self_hosted

    def ide():
        s.submit('ide')
        sf = s.surface
        sf.send({'type': 'tick'})
        for c in 'abc':
            sf.send({'type': 'key', 'key': c, 'text': c, 'ctrl': False, 'shift': False, 'alt': False})
        return sf.error is None and any(o.get('t') == 'txt' and 'main.kb' in o.get('s', '') for o in sf.scene)
    yield 'ide opens and edits', ide

    def tk():
        import tkinter  # noqa: F401  (the GUI needs it; opening a display is the X session's job)
        return True
    yield 'tkinter importable', tk


def main():
    home, things = tempfile.mkdtemp(), tempfile.mkdtemp()
    os.environ.update(KALEBOS_HOME=home, KALEBOS_THINGS=things, KALEBOS_NO_SAMPLER='1')
    os.environ.setdefault('HOME', things)
    t0 = time.time()
    failed, n = [], 0
    try:
        for name, fn in checks():
            n += 1
            try:
                ok = fn()
            except Exception as e:  # noqa: BLE001
                ok, name = False, f'{name} ({type(e).__name__}: {str(e)[:80]})'
            print(f'  {"ok  " if ok else "FAIL"} {name}', flush=True)
            if not ok:
                failed.append(name)
    except Exception as e:  # noqa: BLE001
        failed.append(f'setup ({type(e).__name__}: {str(e)[:80]})')
    finally:
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(things, ignore_errors=True)
    if failed:
        print('KALEBOS-SELFTEST: FAIL ' + '; '.join(failed), flush=True)
        return 1
    print(f'KALEBOS-SELFTEST: PASS {n} checks in {time.time() - t0:.1f}s', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
