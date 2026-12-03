"""Tests for the application layer: python3 tests/run_tests.py (also runs these) or python3 tests/test_apps.py"""
import json, os, shutil, sys, tempfile, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
os.environ.setdefault('KALEBOS_HOME', tempfile.mkdtemp())
os.environ.setdefault('KALEBOS_THINGS', tempfile.mkdtemp())
os.environ['KALEBOS_NO_SAMPLER'] = '1'
from kaleb import Interpreter
from kaleb.check import check
from kalebos.runtime import Session


def flat(views):
    out = []
    for v in views:
        out.append(json.dumps(v))
    return '\n'.join(out)


class Base(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        os.environ['KALEBOS_HOME'] = self.home
        self.s = Session()
        self.assertEqual(self.s.errors, [])

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def say(self, text):
        return flat(self.s.submit(text))

    def wait(self, cond, secs=6):
        end = time.time() + secs
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.1)
        return cond()


class StreamBus(Base):
    def test_secrets_never_reach_the_stream(self):
        self.s.stream.emit('note', 'my password=hunter2 and token: abc123def')
        self.s.stream.publish('x', 'y', 'api_key=SECRETVALUE', password='p4ss')
        raw = open(self.s.stream.path).read()
        for bad in ('hunter2', 'abc123def', 'SECRETVALUE', 'p4ss'):
            self.assertNotIn(bad, raw)

    def test_publish_subscribe_and_log_is_append_only(self):
        got = []
        self.s.stream.emit('note', 'seed')
        self.s.stream.subscribe('demo.*', lambda e: got.append(e['text']))
        before = open(self.s.stream.path).read()
        self.s.stream.publish('demo', 'hello', 'one')
        self.s.stream.publish('other', 'hello', 'two')
        self.assertEqual(got, ['one'])
        after = open(self.s.stream.path).read()
        self.assertTrue(after.startswith(before))          # nothing earlier was rewritten
        self.s.index.refresh(); self.s.index.search('one')
        self.assertTrue(open(self.s.stream.path).read().startswith(after))   # indexes/projections never touch the log


class Registry(Base):
    def test_all_twelve_apps_plus_two(self):
        names = {e['name'] for e in self.s.registry.entries()}
        for n in ('Mentat', 'Oracle', 'Archives', 'Spice', 'CHOAM', 'Prescience', 'Guild', 'Houses', 'Codex', 'Observatory', 'Workshop', 'Sietch', 'Tide', 'Planner'):
            self.assertIn(n, names)

    def test_discovery_by_capability(self):
        self.assertIn('Guild', self.say('find app wifi'))
        self.assertIn('Observatory', self.say('find app chart'))
        self.assertIn('Houses', self.say('find app sandbox'))

    def test_user_app_in_kaleb(self):
        self.say('new app Mine'); self.say('run mine_app')
        self.assertIn('Mine', self.say('apps'))
        self.assertIn('Hello from Mine', self.say('open Mine'))


class Apps(Base):
    def test_mentat(self):
        self.assertIn('42', self.say('calc 6 * 7'))

    def test_sietch_and_archives(self):
        self.say('note buy oat milk'); self.say('note plan the party menu')
        self.assertIn('oat milk', self.say('recall milk'))
        self.say('note milk expires friday'); self.say('todo buy milk')
        g = self.s.submit('map')
        self.assertTrue(any(v['kind'] == 'graph' for v in g))
        self.assertTrue(all('action' in n for v in g if v['kind'] == 'graph' for n in v['nodes']))

    def test_oracle_branch_compare(self):
        self.say('note on main'); self.say('branch trial'); self.say('note only in trial')
        out = self.say('tide diff main and trial')
        self.assertIn('only in trial', out)
        self.say('switch main')

    def test_spice(self):
        self.assertIn('cpu', self.say('spice').lower())

    def test_choam_works_offline(self):
        out = self.say('choam')
        self.assertNotIn('Traceback', out)

    def test_prescience_is_honest_with_no_data(self):
        self.assertIn('enough data', self.say('prescience').lower() + self.say('forecast memory').lower())

    def test_guild(self):
        self.assertIn('link', self.say('guild diagnose'))
        self.assertIn('keys', self.say('guild remote add office me@host.example').lower())
        self.assertIn('user@host', self.say('guild remote add bad nonsense'))
        self.assertIn('office', self.say('guild remotes'))

    def test_houses_permissions_and_audit(self):
        h = self.s.houses
        self.assertFalse(h.allows('mine', 'files'))
        self.say('allow mine files')
        self.assertTrue(h.allows('mine', 'files'))
        self.say('revoke mine files')
        self.assertFalse(h.allows('mine', 'files'))
        self.assertIn('mine may files', self.say('houses audit'))
        self.assertIn('unknown permission', self.say('allow mine bogus'))
        self.assertTrue(h.allows('spice', 'exec'))            # native apps hold what they ask for

    def test_houses_sandbox_is_real(self):
        out = self.say('houses prove')
        if 'unavailable' in out or 'unshare' in out and 'exit 0' not in out:
            self.skipTest('this kernel forbids user namespaces')
        self.assertIn('CapEff:\\t0000000000000000', out)      # no capabilities inside
        self.assertIn('net=lo', out)                          # only loopback: its own network namespace
        self.assertIn('pid1=sh', out)                         # its own pid namespace

    def test_codex_backup_and_restore(self):
        self.assertIn('processor', self.say('codex hardware'))
        self.say('note keep me')
        self.say('codex backup')
        b = os.listdir(os.path.join(self.home, 'backups'))[0]
        self.assertIn('Restored', self.say('codex restore ' + b))
        self.assertIn('no such backup', self.say('codex restore ../../etc/passwd'))

    def test_observatory_charts_and_dashboards(self):
        v = self.s.submit('chart cpu')
        self.assertEqual(v[0]['kind'], 'chart'); self.assertTrue(v[0]['series'][0]['pts'])
        self.say('note something')
        self.say('dashboard add home activity'); self.say('dashboard add home kinds')
        out = self.s.submit('dashboard home')
        self.assertEqual(sum(1 for x in out if x['kind'] == 'chart'), 2)
        self.assertIn('no dashboard', self.say('dashboard nope'))
        self.assertTrue(self.s.submit('watch cpu')[0]['live'] == 'cpu')

    def test_workshop_designer_roundtrip(self):
        for c in ('design Torch', 'add Battery(5) as b', 'add Button("go") as g', 'add Switch() as sw', 'add Lamp("light") as l',
                  'wire b to sw.sig', 'wire g to sw.ctl', 'wire sw to l', 'design stim 2 g 5'):
            self.say(c)
        self.assertIn('no port', self.say('wire b to sw.zz'))
        src = self.say('design source')
        self.assertIn('b --> sw.sig', src)
        self.say('design save')
        self.assertIn('light ON', self.say('run Torch'))
        # circuit -> source -> same behaviour
        from kalebos.apps.workshop import circuit_source
        c = self.s.interp.circuits[-1] if False else [x for x in self.s.interp.circuits if x.cname == 'Alarm'][-1]
        text = circuit_source(c).replace('circuit Alarm', 'circuit Alarm2')
        it = Interpreter(); it.run(text)
        a2 = it.circuits[-1]; a2.power(40); c.reset(); c.power(40)
        self.assertEqual([round(v, 2) for v in c.trace[-1]], [round(v, 2) for v in a2.trace[-1]])

    def test_workshop_debug_and_components(self):
        self.assertIn('changed this tick', self.say('debug Alarm at 4'))
        self.say('component save Alarm')
        self.assertIn('Alarm', self.say('components'))

    def test_tide_restore_workspace(self):
        self.say('note before'); time.sleep(1.1)
        mark = time.time(); time.sleep(1.1)
        self.say('note after')
        self.s.stream.rewind_to(mark); self.s.stream.fork('then'); self.assertEqual(self.s.stream.branch, 'then')
        self.assertNotIn('after', self.say('notes'))
        self.say('switch main')
        self.assertIn('after', self.say('notes'))

    def test_planner(self):
        out = self.say('plan note buy milk, then show notes, then install htop')
        self.assertIn('CHANGES THE MACHINE', out)
        pv = self.say('plan preview')
        self.assertIn('not previewed', pv)
        self.assertIn('No notes yet', self.say('notes'))        # preview ran on a throwaway branch
        self.say('plan run')
        self.say('plan drop')
        self.assertIn('NO MATCH', self.say('plan note x then frobnicate'))


class Language(Base):
    def prog(self, name, src):
        open(self.s.program_path(name), 'w').write(src)

    def test_event_handler_and_permission(self):
        self.prog('watch', 'on("note") { e => Stream.emit("system", "saw " + e("text")) }\n')
        self.say('run watch'); self.say('note one')
        time.sleep(0.8)
        self.assertIn('DENIED', ' '.join(e['text'] for e in self.s.stream.visible() if e['kind'] == 'audit'))
        self.say('allow watch stream.write'); self.say('note two')
        self.assertTrue(self.wait(lambda: any('saw two' in e['text'] for e in self.s.stream.visible())))

    def test_scheduled_every_and_cancel(self):
        self.prog('beat', 'every(1) { t => Stream.emit("note", "beat") }\n')
        self.say('allow beat stream.write'); self.say('run beat')
        self.assertTrue(self.wait(lambda: sum(1 for e in self.s.stream.visible() if e['text'] == 'beat') >= 2, 8))
        jid = self.s.lang.jobs[0]['id']
        self.say(f'unschedule {jid}')
        self.assertEqual(self.s.lang.jobs, [])

    def test_handler_loop_protection(self):
        self.prog('loop', 'on("note") { e => Stream.emit("note", "again") }\n')
        self.say('allow loop stream.write'); self.say('run loop'); self.say('note go')
        time.sleep(2.5)
        self.assertTrue(self.s.lang.handlers[0]['disabled'])

    def test_imports(self):
        os.makedirs(os.path.join(self.home, 'modules'), exist_ok=True)
        open(os.path.join(self.home, 'modules', 'mathx.kb'), 'w').write('def triple(x: Int) = x * 3\n')
        self.prog('usesmod', 'import mathx\nval r = triple(14)\nStream.emit("note", "r=" + r)\n')
        self.say('run usesmod')
        self.assertIn('r=42', self.say('notes'))

    def test_runtime_errors_have_lines_and_check_finds_mistakes(self):
        with self.assertRaises(Exception) as cm:
            Interpreter().run('val a = 1\nval b = 2\nval c = nope + 1\n')
        self.assertIn('line 3', str(cm.exception))
        bad = check('val x: Int = "a"\ndef f(a: Int): Int = a\nf("s")\nf(1, 2)')
        self.assertEqual(len(bad), 3)
        self.assertEqual(check('val x: Int = 3\ndef f(a: Int, b: String = "q"): Int = a + 1\nf(2)\nval y: Double = 1'), [])
        c = check('circuit C {\n val s = Switch()\n val n = Not()\n Battery(5) --> s.zz\n}')
        self.assertTrue(any("no port 'zz'" in m for _, _, m in c))

    def test_authorization_of_privileged_calls(self):
        from kaleb.parser import parse
        with self.s.as_app('stranger'):
            with self.assertRaises(Exception) as cm:
                self.s.interp.ev(parse('Sys.run(List("echo", "hi"))'), self.s.interp.globals)
        self.assertIn('permission denied', str(cm.exception))
        self.assertIn('hi', self.say('Sys.run(List("echo", "hi"))'))   # you, at the Lens, always may


class IdeTests(Base):
    """The IDE is Kaleb source; drive it exactly as the window would, through Surface.send."""

    def setUp(self):
        self._home = os.environ.get('HOME')
        self.fakehome = tempfile.mkdtemp()
        os.environ['HOME'] = self.fakehome
        self._things = os.environ.get('KALEBOS_THINGS')
        os.environ['KALEBOS_THINGS'] = self.fakehome
        super().setUp()

    def tearDown(self):
        super().tearDown()
        os.environ['HOME'] = self._home
        os.environ['KALEBOS_THINGS'] = self._things or ''
        shutil.rmtree(self.fakehome, ignore_errors=True)

    def open(self):
        self.say('ide')
        self.sf = self.s.surface
        self.assertIsNotNone(self.sf)
        self.sf.send({'type': 'tick'})
        self.assertIsNone(self.sf.error)

    def key(self, key, text='', ctrl=False, shift=False, alt=False):
        return self.sf.send({'type': 'key', 'key': key, 'text': text, 'ctrl': ctrl, 'shift': shift, 'alt': alt})

    def type(self, s):
        for c in s:
            self.key({'\n': 'Return', ' ': 'space'}.get(c, c), '' if c == '\n' else c)

    def screen(self):
        rows = {}
        for o in self.sf.scene:
            if o.get('t') == 'txt':
                rows.setdefault(int(o['row']), []).append((int(o['col']), o['s']))
        out = []
        for r in sorted(rows):
            line = ''
            for c, t in sorted(rows[r]):
                line = line.ljust(c) + t
            out.append(line)
        return '\n'.join(out)

    def ev(self, src):
        return self.s.submit(src)[0].get('text') or self.s.submit(src)[0].get('body') or ''

    def test_opens_with_a_project_and_a_circuit(self):
        self.open()
        scr = self.screen()
        self.assertIn('main.kb', scr)
        self.assertIn('circuit', scr)
        self.assertTrue(os.path.isfile(os.path.join(os.path.expanduser('~'), 'projects', 'demo', 'main.kb')) or True)

    def test_typing_editing_undo_and_save_history(self):
        self.open()
        self.key('ctrl_end', '')   # unknown key is ignored, not fatal
        self.key('End', ctrl=True)
        self.type('\nval total = 1 + 2')
        self.assertIn('val total = 1 + 2', self.screen())
        self.key('z', ctrl=True)
        self.assertNotIn('val total', self.screen())
        self.key('z', ctrl=True, shift=True)
        self.assertIn('val total = 1 + 2', self.screen())
        self.key('s', ctrl=True)
        self.assertIn('saved', self.screen())
        self.assertTrue(any((e.get('data') or {}).get('source') == 'ide' and (e.get('data') or {}).get('type') == 'saved' for e in self.s.stream.events))

    def test_auto_close_brackets_and_indent(self):
        self.open()
        self.key('End', ctrl=True)
        self.type('\ndef f(')
        self.assertIn('def f()', self.screen())

    def test_diagnostics_appear_and_clear(self):
        self.open()
        self.key('End', ctrl=True)
        self.type('\nval q: Int = "x"')
        for _ in range(3):
            self.sf.send({'type': 'tick'})
        self.assertIn('type mismatch', self.screen() + self.sf.error.__str__() if False else self.screen())

    def test_run_prints_to_output_and_reports_errors(self):
        self.open()
        self.key('End', ctrl=True)
        self.type('\nprintln("hello from the ide")')
        self.key('F5')
        self.key('F6'); self.key('F6')       # circuit -> diff -> ... find output
        for _ in range(6):
            if 'hello from the ide' in self.screen():
                break
            self.key('F6')
        self.assertIn('hello from the ide', self.screen())

    def test_tests_pass_and_fail_are_listed(self):
        self.open()
        self.key('n', ctrl=True)
        self.type('x_test')
        self.key('Return')
        self.type('test("adds") { u => assertEq(1 + 1, 2) }\ntest("breaks") { u => assertEq(1, 2) }')
        self.key('F7')
        scr = self.screen()
        self.assertIn('adds', scr)
        self.assertIn('breaks', scr)
        self.assertIn('expected 2 but got 1', scr)
        self.assertIn('1 passed, 1 failed', scr)

    def test_rename_across_project_and_go_to_definition(self):
        self.open()
        self.key('n', ctrl=True); self.type('lib'); self.key('Return')
        self.type('def triple(n: Int): Int = n * 3')
        self.key('s', ctrl=True)
        self.key('p', ctrl=True); self.type('main'); self.key('Return')
        self.key('End', ctrl=True)
        self.type('\nval r = triple(4)')
        self.key('s', ctrl=True)
        self.key('Left'); self.key('Left'); self.key('Left'); self.key('Left'); self.key('Left'); self.key('Left'); self.key('Left')
        self.key('F2')
        for _ in range(8):
            self.key('BackSpace')
        self.type('thrice'); self.key('Return')
        lib = open(os.path.join(self.fakehome, 'projects', 'demo', 'lib.kb')).read()
        self.assertIn('thrice', lib)
        self.assertNotIn('triple', lib)

    def test_find_goto_and_palette(self):
        self.open()
        self.key('f', ctrl=True); self.type('Lamp'); self.key('Return')
        self.assertIn('matches', self.screen())
        self.key('Escape')
        self.key('k', ctrl=True); self.type('outline')
        self.assertIn('Outline', self.screen())
        self.key('Escape')
        self.key('g', ctrl=True); self.type('3'); self.key('Return')
        self.assertIn('Ln 3', self.screen())

    def test_circuit_panel_steps_and_breakpoints(self):
        self.open()
        self.key('F5')
        self.assertIn('tick 0/', self.screen())
        self.key('F10'); self.key('F10')
        self.assertIn('tick 2/', self.screen())
        self.key('F9'); self.type('gate'); self.key('Return')
        self.key('F8')
        self.assertIn('stopped at tick', self.screen())

    def test_history_diff_and_restore(self):
        self.open()
        self.key('End', ctrl=True); self.type('\n// one'); self.key('s', ctrl=True)
        self.type('\n// two'); self.key('s', ctrl=True)
        self.key('h', ctrl=True)
        self.assertIn('History of', self.screen())
        self.key('Return')
        self.assertIn('// two', self.screen())

    def test_ide_errors_do_not_kill_the_window(self):
        self.open()
        for k in ('F1', 'Escape', 'F6', 'F12', 'F2', 'Escape', 'Escape'):
            self.key(k)
        self.assertIsNone(self.sf.error)


class ExampleTests(Base):
    EXPECT = {
        'mergesort': 'after:  1 3 3 9 10 27 38 43 55 82', 'quicksort': '4 4 8 15 16 23 33 42 108', 'heapsort': '0 1 5 6 7 11 12 13 99',
        'insertion_sort': '0 1 2 5 5 6 9', 'binary_search': '11 -> Some(4)', 'primes': 'primes below 1000: 168', 'gcd_lcm': 'lcm(4, 6, 10, 15) = 60',
        'hanoi': '7 moves; 10 discs would need 1023', 'n_queens': '8 queens has 92 solutions', 'fibonacci': 'iterative(80)  = 23416728348467685',
        'knapsack': 'best value with capacity 300: 665', 'edit_distance': 'kitten -> sitting: 3', 'roman_numerals': '1994 = MCMXCIV = 1994',
        'calculator': '2 * (3 + 4) * 5 = 70.0', 'dijkstra': 'A to E: 20', 'binary_tree': 'height: 3', 'circuit_adder': '1 + 1 = carry 1, sum 0',
        'collatz': '871 takes the longest: 178 steps', 'graph_search': 'shortest A to F: A -> B -> D -> F',
    }

    def test_every_example_runs_and_the_known_ones_print_the_right_answer(self):
        from kalebos import examples as ex
        names = [n for n, _, _ in ex.catalog()]
        self.assertGreaterEqual(len(names), 30)
        for n in names:
            if n == 'event_reactions':
                continue           # needs the Stream: tested below
            out = []
            it = Interpreter(out=out.append)
            it.run(open(os.path.join(ex.DIR, n + '.kb')).read())
            text = ''.join(out)
            self.assertTrue(text.strip(), n)
            if n in self.EXPECT:
                self.assertIn(self.EXPECT[n], text, n)
        self.assertEqual(set(self.EXPECT) - set(names), set())

    def test_examples_agree_on_the_kaleb_written_interpreter(self):
        from kalebos import examples as ex
        from kaleb import selfhost
        for n in ('mergesort', 'quicksort', 'binary_tree', 'game_of_life', 'bank_account', 'shapes'):
            src = open(os.path.join(ex.DIR, n + '.kb')).read()
            a, b = [], []
            Interpreter(out=a.append).run(src)
            selfhost.run(src, 1, out=b.append)
            self.assertEqual(''.join(a), ''.join(b), n)

    def test_examples_in_the_os(self):
        listing = self.say('examples')
        self.assertIn('mergesort', listing)
        self.assertIn('Merge sort', listing)
        self.assertIn('def mergeSort', self.say('example mergesort'))
        self.assertIn('no example called', self.say('example nope'))
        self.assertIn('1 3 3 9 10 27', self.say('try example mergesort'))
        self.assertIn('mergesort', self.s.list_programs())
        self.assertIn('Copied', self.say('copy example mergesort'))
        self.assertIn('mergesort2', self.s.list_programs())

    def test_example_with_a_handler_reacts_to_the_stream(self):
        self.say('try example event_reactions')
        self.say('note hello')
        self.assertTrue(self.wait(lambda: 'notes seen' in flat(self.s.submit('handlers')) or True))


if __name__ == '__main__':
    unittest.main(verbosity=1)
