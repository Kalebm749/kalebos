import sys, time
import os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'src'))
from kaleb.interp import Interpreter
B = {
'fib': "def fib(n: Int): Int = if (n < 2) n else fib(n-1) + fib(n-2)\nfib(23)",
'loop': "var s = 0\nvar i = 0\nwhile (i < 300000) { s = s + i * 2 % 7; i = i + 1 }\ns",
'sort': "def qs(l: List[Int]): List[Int] = l match { case Nil => Nil; case h :: t => qs(t.filter(x => x < h)) ++ List(h) ++ qs(t.filter(x => x >= h)) }\nqs((1 to 4000).map(x => (x * 7919) % 10007).toList).length",
'ret': "def f(n: Int): Int = { var a = 0; var i = 0; while (i < n) { if (i % 3 == 0) { a = a + 1 }; i = i + 1 }; return a }\nf(200000)",
'objs': "case class P(x: Int, y: Int)\nvar t = 0\nfor (i <- 1 to 30000) { val p = P(i, i+1); t = t + p.x + p.y }\nt",
}
for k,src in B.items():
    it = Interpreter(out=lambda s: None)
    t=time.time(); r=it.run(src); print(f"{k:6} {time.time()-t:6.2f}s  -> {str(r)[:20]}")
