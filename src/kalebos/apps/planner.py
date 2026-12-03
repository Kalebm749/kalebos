"""Planner: say several things at once and see exactly what will happen before it does.
This is not an AI. It splits your sentence at 'then' / 'and then' / commas / semicolons, matches each piece to a Lens
intent with the same matcher the shell uses, and shows the resulting list of operations. Nothing runs until you say so;
a preview runs the Stream-only steps on a throwaway branch."""
import re
import time

from kaleb.lexer import KalebError
from kaleb.values import Builtin, Prop
from ..host import Card, Table
from .base import NativeApp

SPLIT = re.compile(r'\s*(?:,\s*and then\s+|,\s*then\s+|\s+and then\s+|\s+then\s+|\s+after that\s+|;\s*|\s+afterwards\s+)', re.I)
MACHINE = {'install', 'remove', 'uninstall', 'delete', 'trash', 'move', 'copy', 'wifi', 'connect', 'disconnect', 'volume', 'mute', 'brightness', 'display',
           'keyboard', 'timezone', 'lock', 'sleep', 'power', 'go', 'run', 'upgrade', 'restore', 'allow', 'revoke', 'sandbox', 'codex', 'mount', 'eject', 'open',
           'guild', 'choam', 'spice', 'stop', 'undelete', 'make', 'edit', 'share', 'update', 'set', 'autolock', 'reboot', 'shutdown'}
STREAM = {'note', 'todo', 'task', 'done', 'forget', 'branch', 'switch', 'rewind', 'now', 'undo', 'remember', 'jot', 'finish', 'complete', 'add', 'wire',
          'sietch', 'oracle', 'tide', 'workspace', 'dashboard', 'design'}


def effect(text):
    w = text.strip().split()[0].lower() if text.strip() else ''
    return 'machine' if w in MACHINE else 'stream' if w in STREAM else 'read'


class App(NativeApp):
    name = 'Planner'
    summary = 'Multi-step requests: "first note X, then show notes" becomes an inspectable list of operations you approve, preview on a branch, then run.'
    capabilities = ['plan', 'conversation', 'multi-step', 'automation', 'preview', 'sequence', 'natural language']
    permissions = ['stream.read', 'stream.write']

    def match(self, clause):
        for it in self.session.intents:
            if it.match(clause) is not None:
                return it
        return None

    def build(self, text):
        text = re.sub(r'^(plan|first)\s+', '', str(text).strip(), flags=re.I)
        clauses = [c.strip() for c in SPLIT.split(text) if c.strip()]
        if not clauses:
            raise KalebError('plan what? plan note buy milk, then show notes')
        steps = []
        for c in clauses:
            it = self.match(c)
            steps.append({'text': c, 'intent': (it.patterns[0] if it else None), 'effect': effect(c) if it else '?'})
        st = self.load_state({})
        st['plan'] = steps
        self.save_state(st)
        self.publish('planned', f'{len(steps)} steps', steps=len(steps))
        return self.show()

    def plan(self):
        return self.load_state({}).get('plan')

    def show(self):
        p = self.plan()
        if not p:
            return Card('No plan', 'Say what you want in steps:  plan note buy milk, then show notes')
        rows = [[i + 1, s['text'], s['intent'] or 'NO MATCH', {'read': 'only reads', 'stream': 'writes to your Stream', 'machine': 'CHANGES THE MACHINE', '?': '?'}[s['effect']]] for i, s in enumerate(p)]
        bad = [s for s in p if s['intent'] is None]
        note = ('Some steps match nothing, so the plan cannot run. Fix the wording and plan again.' if bad else
                'Nothing has happened yet.  plan preview  → try it on a throwaway branch   ·   plan run  → do it   ·   plan drop')
        return [Table(['#', 'you said', 'operation (intent)', 'effect'], rows), Card('Plan', note)]

    def run(self):
        p = self.plan()
        if not p:
            raise KalebError('no plan. plan note buy milk, then show notes')
        if any(s['intent'] is None for s in p):
            raise KalebError('the plan has steps that match nothing: ' + ', '.join(s['text'] for s in p if s['intent'] is None))
        out = []
        for i, s in enumerate(p):
            views = self.session.submit(s['text'])
            out.append(Card(f"Step {i + 1}: {s['text']}", ''))
            out += views
            if views and views[0].get('title') in ('That did not work', 'Kaleb error', 'Hmm'):
                out.append(Card('Stopped', f'Step {i + 1} failed, so the rest did not run.'))
                break
        self.publish('plan-run', f'{len(p)} steps', steps=len(p))
        self.save_state({})
        return out

    def preview(self):
        p = self.plan()
        if not p:
            raise KalebError('no plan to preview')
        home = self.stream.branch
        name = f'plan-preview-{int(time.time()) % 100000}'
        self.stream.fork(name)
        rows = []
        try:
            for i, s in enumerate(p):
                if s['intent'] is None:
                    rows.append([i + 1, s['text'], 'no matching intent'])
                elif s['effect'] == 'machine':
                    rows.append([i + 1, s['text'], 'would change the machine: not previewed'])
                else:
                    v = self.session._dispatch(s['text'])
                    txt = ' / '.join(self.session._view_text(x) for x in v)[:90].replace('\n', ' ')
                    rows.append([i + 1, s['text'], txt])
        finally:
            self.stream.switch(home)
        return [Table(['#', 'step', 'what it would do'], rows),
                Card('Previewed', f"Ran the safe steps on branch '{name}'. Your '{home}' timeline is untouched.\nSee the difference:  tide diff {home} and {name}   ·   remove it:  discard {name}   ·   do it for real:  plan run")]

    def drop(self):
        self.save_state({})
        return 'Plan dropped.'

    def api(self):
        return {'plan': Builtin('plan', lambda t: self.build(t)), 'current': Prop(lambda: self.plan() or [])}

    def intents(self):
        return [
            (['plan {text}', 'first {text}'], 'plan <step>, then <step> - see the operations before they run', self.build),
            (['plan', 'show plan'], 'plan - the current plan', self.show),
            (['plan run', 'go ahead', 'do it'], 'plan run - execute the plan', self.run),
            (['plan preview'], 'plan preview - try the safe steps on a throwaway branch', self.preview),
            (['plan drop'], 'plan drop - forget it', self.drop),
        ]
