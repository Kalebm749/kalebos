# Kaleb in Kaleb

Kaleb's lexer, parser and evaluator are written in Kaleb (`src/kaleb/self/`), and that implementation can run itself.

| File | Job |
|---|---|
| `lex.kb` | source text → tokens (`tokenize`) |
| `parse.kb` | tokens → the tuple AST (`parseSource`) |
| `eval.kb` | the AST → a value (`evalAst`): scopes, closures, curried and default/named arguments, classes, traits, objects, `match` with every pattern form, `for`/`while`, `try`/`catch`/`finally`, `return`, error line numbers |
| `driver.kb` | `kbRun(src)` runs a program; `bootstrap(src)` is the fixed point |

```
kaleb --self  program.kb    # the Kaleb-written implementation, running on the Python host
kaleb --self2 program.kb    # that implementation running a copy of itself, which runs the program
```

## What "self-hosted" means here

- **Written in Kaleb:** everything about the *language*: reading source, newline/continuation rules, string interpolation, precedence, placeholders (`_ + 1`),
  block lambdas, patterns, evaluation order, scoping, mutation, class construction and inheritance, exceptions, non-local `return`, line numbers in errors.
- **Provided by the host (Python), through the small `Meta` module (`src/kaleb/meta.py`):** the runtime. Numbers, strings, lists, maps and tuples are the host's own values, so the
  whole standard library (`map`, `foldLeft`, `split`, `Math`, ...) is shared. `Meta` supplies environments (`Env`), function and object identity for guest functions and classes
  (so `println(obj)`, `==` and `copy` work on them), operators (`Meta.binop`), and the circuit engine.
- **Circuits are delegated.** A `circuit { ... }` block is handed to the host's circuit engine (`Meta.hostEval`); the part wiring `-->` is the host's. Everything around circuits is evaluated by the Kaleb-written evaluator.
- **Python is still the bootstrap.** The host interpreter, the Python parser (used by the rest of KalebOS) and the static checker remain. The Kaleb-written copy does not replace them yet; it is checked against them.

## How it is verified

`tests/test_selfhost.py` (also part of `python3 tests/run_tests.py`):

1. the Kaleb lexer produces **identical tokens** to the Python lexer on every `.kb` file in the repo (intents, IDE, examples, and the implementation itself);
2. the Kaleb parser produces **identical ASTs** on all of them, and identical error messages on malformed input;
3. 15 programs in `tests/selfhost/` (language features, classes, patterns, closures, exceptions, circuits, standard library, five kinds of error with line numbers) give the **same output, result and error** on both interpreters;
4. the **fixed point**: the implementation loads its own source as a program, runs that with itself, and the inner copy runs the program. Results are identical.

`python3 tests/selfhost_diff.py [--stage3] [name]` prints the comparison for each program.

Writing it found real bugs in the Python lexer (a `//` comment containing the word `else` or `match` joined the next statement to the previous one); that is fixed in both.

## Cost and limits

| `fib(18)` | time |
|---|---|
| Python interpreter | 0.09 s |
| `--self` (Kaleb on Python) | 1.3 s (about 14x) |
| `--self2` (Kaleb on Kaleb on Python) | 47 s |

- Each extra level multiplies the cost by roughly 40, so the fixed point is for verification, not daily use. The recursion depth available to a program also shrinks per level (a depth-2000 recursion works at level 1, a depth-300 one at level 2).
- It is a tree-walking interpreter, not a compiler. A compiler (to bytecode, with a VM or to native code) is the next step toward a Kaleb that does not need Python's data types and library; that needs its own runtime.
- Not implemented in the Kaleb evaluator: the static checker (still `kaleb.check`, Python) and `Kaleb.exec`-style session integration. `import` is forwarded to the host hook.
- Errors inside the host's standard library carry the Python message text, as they do on the Python interpreter.
