import time


def clock(ts, full=False):
    return time.strftime('%a %b %d %H:%M' if full else '%H:%M', time.localtime(ts))


def ago(ts):
    d = max(0, time.time() - ts)
    for n, u in ((86400, 'd'), (3600, 'h'), (60, 'm')):
        if d >= n:
            return f'{int(d // n)}{u} ago'
    return 'just now'


def brief(e, n=70):
    kind = e['kind']
    d = e.get('data') or {}
    if kind == 'event' and isinstance(d, dict):
        kind = f"{d.get('source')}.{d.get('type')}"
    txt = (e.get('text') or '').replace('\n', ' ')
    return f"{kind}: {txt[:n]}"


def emap(e):
    return {'id': e['id'], 'ts': e['ts'], 'kind': e['kind'], 'text': e['text'] or '', 'branch': e.get('branch', 'main')}


def day_start(ts):
    lt = time.localtime(ts)
    return time.mktime(lt[:3] + (0, 0, 0, 0, 0, -1))


def window(text, parse_when):
    """'yesterday' / 'today' / 'last 3 hours' / '2 hours ago' -> (start, end)."""
    t = str(text or 'today').strip().lower()
    now = time.time()
    if t == 'today':
        return day_start(now), now
    if t == 'yesterday':
        s = day_start(now - 86400)
        return s, s + 86400
    if t.startswith('last '):
        t = t[5:]
    ts = parse_when(t)
    if ts is None:
        return None
    return ts, now
