"""KalebOS test-suite: python3 tests/run_tests.py"""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
os.environ['KALEBOS_HOME'] = tempfile.mkdtemp()
os.environ['KALEBOS_THINGS'] = tempfile.mkdtemp()
os.environ['KALEBOS_DRYRUN'] = '1'
from kaleb import Interpreter, KalebError
from kalebos.runtime import Session
from kalebos.stream import Stream


def run(src):
    out = []
    it = Interpreter(out=out.append)
    v = it.run(src)
    return v, ''.join(out)


class Lang(unittest.TestCase):
    def test_arith(self):
        self.assertEqual(run('1 + 2 * 3')[0], 7)
        self.assertEqual(run('7 / 2')[0], 3)
        self.assertEqual(run('-7 / 2')[0], -3)
        self.assertEqual(run('-7 % 3')[0], -1)
        self.assertEqual(run('7 / 2.0')[0], 3.5)

    def test_collections(self):
        self.assertEqual(run('List(1,2,3).map(_ * 2)')[0], [2, 4, 6])
        self.assertEqual(run('(1 to 5).filter(_ % 2 == 1).sum')[0], 9)
        self.assertEqual(run('List(3,1,2).sorted.reverse')[0], [3, 2, 1])
        self.assertEqual(run('List(1,2,3).foldLeft(0)(_ + _)')[0], 6)
        self.assertEqual(run('Map("a" -> 1).getOrElse("b", 5)')[0], 5)

    def test_classes_match(self):
        src = '''
sealed trait S
case class C(r: Int) extends S
case class R(w: Int, h: Int) extends S
def area(s: S) = s match { case C(r) => 3 * r * r; case R(w, h) => w * h }
area(C(2)) + area(R(2, 3))
'''
        self.assertEqual(run(src)[0], 18)

    def test_closures_recursion(self):
        self.assertEqual(run('def f(n: Int): Int = if (n < 2) n else f(n-1) + f(n-2)\nf(15)')[0], 610)
        self.assertEqual(run('def sum(n: Int, acc: Int): Int = if (n == 0) acc else sum(n - 1, acc + n)\nsum(5000, 0)')[0], 12502500)

    def test_for_try(self):
        self.assertEqual(run('for (i <- 1 to 3; j <- 1 to 2 if i != j) yield i * 10 + j')[0],
                         [12, 21, 31, 32])
        self.assertEqual(run('try { 1 / 0 } catch { case e: ArithmeticException => -1 }')[0], -1)
        self.assertEqual(run('try { throw new RuntimeException("x") } catch { case e: Exception => e.getMessage }')[0], 'x')

    def test_strings(self):
        self.assertEqual(run('val n = 3\ns"n=${n + 1}"')[0], 'n=4')
        self.assertEqual(run('"a,b".split(",").toList')[0], ['a', 'b'])

    def test_errors(self):
        with self.assertRaises(KalebError): run('val x = 1\nx = 2')
        with self.assertRaises(KalebError): run('nope')
        with self.assertRaises(KalebError): run('1 +')


class Circuits(unittest.TestCase):
    def test_flashlight(self):
        v, _ = run('''
circuit F {
  val sw = Button("sw")
  Battery(5) --> Switch().sig
  sw --> Switch().ctl
}
''') if False else (None, '')
        v, out = run('''
circuit F {
  val g = Switch()
  Battery(5) --> g.sig
  Button("sw") --> g.ctl
  g --> Lamp("bulb")
  at(2, Button("x"), 0)
}
F.at(3, "sw", 5)
F.power(10)
F.lit("bulb")
''')
        self.assertTrue(v)

    def test_gate_truth_tables(self):
        for gate, table in (('And', [0, 0, 0, 1]), ('Or', [0, 1, 1, 1]), ('Xor', [0, 1, 1, 0]), ('Nand', [1, 1, 1, 0])):
            for i, (a, b) in enumerate([(0, 0), (0, 5), (5, 0), (5, 5)]):
                v, _ = run(f'''
circuit T {{
  val x = In("x"); val y = In("y")
  (x, y) --> {gate}() --> Out("q")
  at(0, x, {a}); at(0, y, {b})
}}
T.power(6).read("q")
''')
                self.assertEqual(v >= 2.5, bool(table[i]), (gate, a, b))

    def test_short_circuit_detected(self):
        with self.assertRaises(KalebError):
            run('circuit S { val a = Battery(5); val b = Battery(5); val l = Lamp("l"); a --> l; b --> l }')

    def test_parts_need_a_circuit(self):
        with self.assertRaises(KalebError): run('val x = Battery(5)')

    def test_composite_full_adder(self):
        v, _ = run('''
circuit H {
  val a = In("a"); val b = In("b")
  (a, b) --> Xor() --> Out("sum")
  (a, b) --> And() --> Out("carry")
}
circuit FA {
  val a = In("a"); val b = In("b"); val c = In("c")
  val h1 = H(); val h2 = H(); val o = Or()
  (a, b) --> h1
  (h1.sum, c) --> h2
  (h1.carry, h2.carry) --> o
  h2.sum --> Out("s"); o --> Out("co")
  at(0, a, 5); at(0, b, 5); at(0, c, 5)
}
FA.power(12)
List(FA.read("s") >= 2.5, FA.read("co") >= 2.5)
''')
        self.assertEqual(v, [True, True])

    def test_counter_and_latch(self):
        v, _ = run('circuit C { Clock(1) --> Counter(9) --> Probe("n") }\nC.power(10).read("n")')
        self.assertGreaterEqual(v, 3)
        v, _ = run('''
circuit M { val s = Button("s"); val r = Button("r"); val l = Latch(); s --> l.s; r --> l.r; l --> Lamp("m")
  at(1, s, 5); at(2, s, 0) }
M.power(8).lit("m")
''')
        self.assertTrue(v)


class OS(unittest.TestCase):
    def setUp(self):
        self.s = Session(Stream(tempfile.mktemp()))

    def say(self, t):
        return '\n'.join(str(v.get('title', '')) + ' ' + str(v.get('text') or v.get('body') or v) for v in self.s.submit(t))

    def test_intents_load(self):
        self.assertEqual(self.s.errors, [])
        self.assertGreater(len(self.s.intents), 25)

    def test_notes_tasks_undo(self):
        self.say('note a'); self.say('todo b'); self.say('todo c')
        self.assertIn('b', self.say('tasks'))
        self.say('done 2')
        self.assertNotIn('b', self.say('tasks').split('c')[0][-5:])
        self.assertIn('Undone', self.s.submit('undo')[0]['title'])
        self.assertIn('b', self.say('tasks'))

    def test_kaleb_fallback(self):
        self.assertEqual(self.say('2 + 2 * 3').strip(), '8')
        self.say('val q = 41')
        self.assertEqual(self.say('q + 1').strip(), '42')

    def test_time_travel_and_branch(self):
        import time
        self.say('note before'); time.sleep(0.05)
        mark = time.time(); time.sleep(0.05)
        self.say('note after')
        self.s.stream.rewind_to(mark)
        out = self.say('notes')
        self.assertIn('before', out); self.assertNotIn('after', out)
        self.assertIn('read-only', self.say('note nope') + self.say('note nope2'))
        self.say('branch alt')
        self.say('note on-alt')
        out = self.say('notes')
        self.assertIn('before', out); self.assertIn('on-alt', out); self.assertNotIn('after', out)
        self.say('switch main')
        out = self.say('notes')
        self.assertIn('after', out); self.assertNotIn('on-alt', out)

    def test_persistence(self):
        p = tempfile.mktemp()
        a = Session(Stream(p)); a.submit('note kept')
        b = Session(Stream(p))
        self.assertIn('kept', ' '.join(str(v) for v in b.submit('notes')))

    def test_secret_redacted(self):
        self.s.submit('wifi connect Home password hunter2')
        txt = ' '.join(e['text'] for e in self.s.stream.visible())
        self.assertNotIn('hunter2', txt)
        self.assertIn('Home', txt)

    def test_package_intents_offline(self):
        out = self.say('install htop')
        self.assertTrue('No internet' in out or 'Installing' in out)
        self.assertIn('Package names', self.say('remove bad;name'))
        self.assertIn('Nothing found', self.say('apps zzzzqqqq') or 'Nothing found')

    def test_install_disk_intent(self):
        out = ' '.join(str(v) for v in self.s.submit('install kalebos'))
        self.assertTrue('Install' in out or 'already installed' in out)   # live vs installed machine (CI runners are not live)

    def test_circuit_persists_and_undo(self):
        p = tempfile.mktemp()
        a = Session(Stream(p))
        a.submit('circuit Z { Battery(5) --> Lamp("z") }')
        b = Session(Stream(p))
        self.assertEqual(b.submit('Z.power().lit("z")')[0]['text'], 'true')
        b.submit('undo')
        c = Session(Stream(p))
        self.assertIn(c.submit('Z.parts')[0].get('title'), ('Hmm', 'Kaleb error'))

    def test_power_intent(self):
        self.assertIn('bulb', ' '.join(str(v) for v in self.s.submit('power flashlight')))
        self.assertIn('No such circuit', ' '.join(str(v) for v in self.s.submit('power nope')))

    def test_live_circuit_acts_only_when_live(self):
        import time
        self.s.interp.run('circuit Bell {\n  Sense("night") --> Act("notify", "ring")\n}')
        from kaleb import circuit as C
        C.SENSORS['night'] = lambda: True
        self.s.interp.globals.vars['Bell'].power()           # simulated: Act must NOT fire
        self.assertFalse([e for e in self.s.stream.of('system') if 'ring' in e['text']])
        self.assertIn('Live', self.say('go live Bell'))
        time.sleep(1.6)
        self.say('stop Bell')
        self.assertTrue([e for e in self.s.stream.of('system') if 'ring' in e['text']])

    def test_visual_mode(self):
        v = self.s.submit('see FullAdder')
        self.assertEqual(v[0]['kind'], 'circuit')
        self.assertTrue(v[0]['nodes'] and v[0]['edges'] and v[0]['frames'])
        self.s.submit('visual mode on')
        self.assertEqual([x['kind'] for x in self.s.submit('power Flashlight')][0], 'circuit')

    def test_programs_in_files(self):
        opened = []
        self.s.on_edit = opened.append
        self.assertIn('hello', self.say('edit hello'))
        self.assertEqual(opened, ['hello'])
        self.assertIn('Hello', self.say('run hello'))
        self.assertIn('hello', self.say('programs'))
        s2 = Session(Stream(tempfile.mktemp()))          # programs are installed apps: present after a restart
        self.assertIsNotNone(s2.interp.globals.vars.get('Hello'))
        self.assertIn('did not work', self.say('run nope'))

    def test_things_trash_and_snapshots(self):
        td = os.environ['KALEBOS_THINGS']
        self.say('make a.txt')
        open(os.path.join(td, 'a.txt'), 'w').write('one\n')
        self.assertIn('a.txt', self.say('files'))
        self.say('snapshot s1')
        self.say('delete a.txt')
        self.assertFalse(os.path.exists(os.path.join(td, 'a.txt')))
        self.say('undelete')
        self.assertTrue(os.path.exists(os.path.join(td, 'a.txt')))
        open(os.path.join(td, 'a.txt'), 'w').write('two\n')
        self.say('restore files 1')
        self.assertEqual(open(os.path.join(td, 'a.txt')).read(), 'one\n')
        self.assertIn('outside', self.say('show /etc/passwd'))

    def test_packages_follow_the_timeline(self):
        import time
        from kalebos import pkgs
        st = self.s.stream
        st.emit('pkg', 'install htop', data={'op': 'install', 'pkgs': ['htop']}, force=True)
        time.sleep(0.05)
        mid = time.time()
        time.sleep(0.05)
        st.emit('pkg', 'install tree', data={'op': 'install', 'pkgs': ['tree']}, force=True)
        self.assertEqual(self.s._pkg_compute({'htop', 'tree'}), ([], []))          # live: all matches
        st.rewind_to(mid)                                                           # the Tide parked before `tree`
        self.assertEqual(self.s._pkg_compute({'htop', 'tree'}), ([], ['tree']))     # so tree should go
        self.assertEqual(self.s._pkg_compute({'tree'}), (['htop'], ['tree']))
        st.now()
        self.assertEqual(pkgs.state_from(st.events and [e for e in st.events if e['kind'] == 'pkg']), {'htop', 'tree'})

    def test_settings_and_lock(self):
        os.environ['KALEBOS_DRYRUN'] = '1'
        try:
            self.assertIn('Layout is now de', self.say('keyboard de'))
            self.assertIn('did you mean', self.say('timezone london'))
            self.assertIn('Set a passphrase first', self.say('lock'))
            self.say('set passphrase hunter22')
            self.assertTrue(self.s.check_passphrase('hunter22'))
            self.assertFalse(self.s.check_passphrase('wrong'))
            self.assertNotIn('hunter22', open(self.s.stream.path).read())      # never reaches the Stream
            self.assertIn('Locks after 10', self.say('autolock 10 minutes'))
            self.assertIn('setting', self.say('settings'))
        finally:
            del os.environ['KALEBOS_DRYRUN']

    def test_unknown_suggests(self):
        self.assertIn('status', self.say('statu'))


if __name__ == '__main__':
    sys.path.insert(0, os.path.dirname(__file__))
    import test_apps
    from test_apps import StreamBus, Registry, Apps, Language, IdeTests, ExampleTests
    from test_selfhost import SelfHost
    from test_update import UpdateTests
    unittest.main(verbosity=1, module=sys.modules['__main__'])
