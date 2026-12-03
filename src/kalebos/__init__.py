"""KalebOS: an intent-driven operating environment built on Kaleb."""
import os as _os


def _read_version():
    here = _os.path.dirname(_os.path.abspath(__file__))
    for p in (_os.path.join(here, 'VERSION'), _os.path.join(here, '..', '..', 'VERSION')):
        try:
            with open(p) as f:
                return f.read().strip()
        except OSError:
            pass
    return '0.0.0-dev'


__version__ = _read_version()
