"""Derived views of the Stream: a local search index and projections. They are rebuilt from the log
(never written into it), so the immutable history stays the single source of truth."""
import math
import re
import time
from collections import Counter, defaultdict

STOP = set('a an the and or of to in on for with is are was be it this that at by from as i my me we you your do did does'
           ' not no yes ok said just have has had get got one'.split())
SEARCHABLE = ('said', 'note', 'task', 'event', 'circuit', 'pkg', 'system', 'clip', 'project', 'branch')


def stem(w):
    for suf in ('ing', 'edly', 'ed', 'es', 's', 'ly'):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[:-len(suf)]
    return w


def tokens(text):
    return [stem(w) for w in re.findall(r"[a-z0-9_#\-\.]{2,}", (text or '').lower().replace('_', ' ')) if w not in STOP]


class Index:
    """TF-IDF over events, plus term co-occurrence so a search for 'network' also finds 'wifi' work."""

    def __init__(self, stream):
        self.stream = stream
        self.built = -1
        self.docs, self.tf, self.df, self.cooc = {}, {}, Counter(), defaultdict(Counter)

    def refresh(self):
        st = self.stream
        if self.built == st.version:
            return
        evs = st.visible()
        void = st.voided(evs)
        self.docs, self.tf, self.df, self.cooc = {}, {}, Counter(), defaultdict(Counter)
        for e in evs:
            if e['kind'] not in SEARCHABLE or e['id'] in void:
                continue
            body = e.get('text') or ''
            if e['kind'] == 'event':
                d = e.get('data') or {}
                body += ' ' + str(d.get('source', '')) + ' ' + str(d.get('type', ''))
            toks = tokens(body)
            if not toks:
                continue
            c = Counter(toks)
            self.docs[e['id']] = e
            self.tf[e['id']] = c
            for t in c:
                self.df[t] += 1
            ts = list(c)
            for a in ts:                       # co-occurrence inside one event
                for b in ts:
                    if a != b:
                        self.cooc[a][b] += 1
        self.built = st.version

    def expand(self, qtoks, k=3):
        """Query expansion: terms that keep company with the query terms (a small local 'semantic' step)."""
        extra = Counter()
        for t in qtoks:
            for u, n in self.cooc.get(t, {}).items():
                if u not in qtoks and n >= 2:
                    extra[u] += n
        return [u for u, _ in extra.most_common(k)]

    def search(self, query, limit=20, semantic=True):
        self.refresh()
        q = tokens(query)
        if not q:
            return []
        N = max(len(self.docs), 1)
        exp = self.expand(q) if semantic else []
        scored = []
        for eid, c in self.tf.items():
            s = 0.0
            for t in q:
                if t in c:
                    s += (1 + math.log(c[t])) * math.log(1 + N / (1 + self.df[t]))
                else:       # prefix match for partial words
                    for u in c:
                        if len(t) >= 4 and u.startswith(t):
                            s += 0.5 * math.log(1 + N / (1 + self.df[u]))
                            break
            for t in exp:
                if t in c:
                    s += 0.25 * math.log(1 + N / (1 + self.df[t]))
            if s > 0:
                scored.append((s, self.docs[eid]))
        scored.sort(key=lambda x: (-x[0], -x[1]['ts']))
        return [(round(s, 2), e) for s, e in scored[:limit]]

    def related(self, event_id, limit=8):
        """Why are two events related? shared rare terms, same working session, explicit references."""
        self.refresh()
        base = self.docs.get(event_id)
        if base is None:
            return []
        N = max(len(self.docs), 1)
        out = []
        for eid, c in self.tf.items():
            if eid == event_id:
                continue
            shared = [t for t in self.tf[event_id] if t in c]
            score = sum(math.log(1 + N / (1 + self.df[t])) for t in shared)
            why = ['shares: ' + ', '.join(shared[:4])] if shared else []
            e = self.docs[eid]
            if e.get('ref') == event_id or base.get('ref') == eid:
                score += 5
                why.append('direct reference')
            if abs(e['ts'] - base['ts']) < 600:
                score += 0.7
                why.append('within 10 minutes')
            if score > 1.0 and why:
                out.append((round(score, 2), e, why))
        out.sort(key=lambda x: -x[0])
        return out[:limit]


def projects(stream):
    """Projection: project name -> {'events': [ids], 'created': ts}. From 'project' events (never edited)."""
    res = {}
    for e in stream.visible():
        if e['kind'] != 'project':
            continue
        d = e.get('data') or {}
        name = d.get('name') or e['text']
        p = res.setdefault(name, {'events': [], 'created': e['ts'], 'archived': False})
        if d.get('op') == 'add':
            for i in d.get('ids', []):
                if i not in p['events']:
                    p['events'].append(i)
        elif d.get('op') == 'remove':
            p['events'] = [i for i in p['events'] if i not in d.get('ids', [])]
        elif d.get('op') == 'archive':
            p['archived'] = True
    return res


def day_histogram(stream, days=14):
    now = time.time()
    c = Counter()
    for e in stream.visible():
        if e['kind'] in ('said', 'note', 'task', 'event', 'circuit', 'pkg'):
            c[int((now - e['ts']) // 86400)] += 1
    return [c.get(i, 0) for i in range(days - 1, -1, -1)]
