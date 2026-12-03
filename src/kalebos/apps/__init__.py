"""Native applications. Each is a NativeApp; install() registers them with the session."""
import importlib

from kaleb.values import Builtin, Prop

APP_MODULES = ['sietch', 'archives', 'oracle', 'spice', 'choam', 'mentat', 'prescience', 'guild', 'houses',
               'codex', 'observatory', 'workshop', 'tide', 'planner']


def install(session):
    from .base import NativeApp
    from . import registry_intents
    interp = session.interp
    session.apps = {}
    for mod in APP_MODULES:
        try:
            m = importlib.import_module(f'.{mod}', __name__)
        except ModuleNotFoundError as e:
            if e.name and e.name.endswith(mod):
                continue                 # not built yet: skip quietly
            raise
        app = m.App(session)
        session.registry.add(app)
        session.apps[app.name.lower()] = app
        interp.register_module(app.module or app.name, app.api())
        for pats, help_, fn in app.intents():
            session.py_intent(pats, help_, fn)
    registry_intents.install(session)
    for app in session.apps.values():
        app.start()
