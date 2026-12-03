# Changelog

## 0.3.0

**Faster interpreter.** `src/kaleb/compiler.py` compiles the AST to cached Python closures (no per-node dispatch, numeric fast paths, exception-free tail `return`, inlined calls). Measured with `tests/bench.py`: recursive fib 2.8x, while loops 3x, loops with `return` 3x; the full test suite went from 55 s to 43 s. Semantics are unchanged: uncommon nodes fall back to the original `e_*` methods, and the self-hosting differential tests still pass.

IDE in Kaleb, self-hosted Kaleb, 33 examples, VERSION file, boot self-test, CI/release workflows, `.deb`, `update`.

### Imperial Expansion (after 0.1)

### Platform
- **Application framework** (`src/kalebos/apps/`): `NativeApp` (metadata, permissions, state, Stream publish/subscribe), a registry with capability search,
  pins, `about`, user apps written in Kaleb (`app(...)`, `new app`), shareable `.kbapp` bundles, discovery without menus (`apps`, `find app wifi`).
- **Stream as connective tissue**: `publish`/`subscribe` event bus, documented schema ([docs/EVENTS.md](docs/EVENTS.md)), secret scrubbing in `emit`,
  TF-IDF index and project projections that never write to the log, branch-aware `visible()`.
- **Authorization**: `Session.require`, `GUARDS` over privileged host calls, background code runs as its program; every decision is audited.

### Examples
- 33 example programs ship in the OS (`src/kalebos/examples/`): merge/quick/insertion/heap sort, binary search, stack, queue, linked list, binary tree, priority queue, graphs (BFS/DFS, Dijkstra), dynamic programming (knapsack, edit distance, LCS), N queens, Hanoi, permutations, a parsing calculator, Game of Life, classes and traits, circuits. Lens: `examples`, `example <name>`, `try example <name>`, `copy example <name>`, `ide example <name>`. See [docs/EXAMPLES.md](docs/EXAMPLES.md).

### Kaleb in Kaleb
- The lexer, parser and evaluator are written in Kaleb (`src/kaleb/self/*.kb`, about 1,500 lines) on a small host primitive module (`Meta`). `kaleb --self prog.kb` runs a program on it; `--self2` runs it inside a copy of itself (the fixed point).
- Verified against the Python implementation: identical tokens and ASTs on every `.kb` file in the repo, identical results and errors on a 15-program corpus, and a working fixed point. See [docs/SELFHOST.md](docs/SELFHOST.md).
- Fixed a Python lexer bug found by the port: a `//` comment containing `else`, `match`, `yield`, `catch` or `finally` joined the following statement to the previous one.
- Limits: circuits are evaluated by the host engine, the standard library is the host's, about 14x slower than Python (`--self`), a compiler is not done.

### The Kaleb IDE (`ide`)
- An IDE written in Kaleb (`src/kalebos/ide/*.kb`, about 1,400 lines): projects, tabs, editor with highlighting, undo, auto-indent, brackets, find, completion, go to definition, references, project-wide rename,
  live diagnostics, run, tests, a circuit debugger (tick stepping, breakpoints, scope), and per-file history stored as Stream events. See [docs/IDE.md](docs/IDE.md).
- New generic host API for such programs: `Win` (windows drawn from Kaleb scenes, clipboard), `Files`, `Text`, `Kaleb.exec/scratch/load/jobs/modules`, `Stream.publish`; map `+`/`-`, more list/string methods.
- Limitations: one editor pane, no drag-and-drop circuit canvas, regex-based (not semantic) code intelligence, no line stepper.

### Fourteen applications (twelve requested, plus Tide and Planner)
Mentat, Oracle, Archives, Spice Ledger (`spice`), CHOAM, Prescience, Guild, Houses, Codex, Observatory, Workshop, Sietch, Tide, Planner. See [docs/APPS.md](docs/APPS.md).
Highlights: Houses runs programs in real Linux namespaces (`unshare` + `setpriv`, no capabilities, own pid/net/mount/ipc/uts, rlimits) and `houses prove` shows it from inside;
Guild reads `ip`, `ss`, `/proc/net`, NetworkManager and does SSH key-only remote commands; Spice enforces budgets with `renice`; CHOAM wraps APT with progress, history and rollback;
Prescience refuses to predict without evidence.

### Interaction paradigms (six of A–G)
- **A graph**: `map` draws a force-laid-out graph of notes/tasks/projects; click a node to explore it.
- **B Tide**: `tide`, `tide zoom`, `tide select`, `tide compare`, `tide diff` (branches or moments). Operates through the Lens and charts; the scrubber itself is still single-cursor.
- **C circuits as visual programming**: Workshop designer, text⇄diagram on one model, `source`, `debug <circuit> at N / until part high`, `scope`.
  No drag-and-drop canvas yet.
- **E conversation**: `plan a, then b` → an inspectable list of operations with effect labels, `plan preview` on a throwaway branch, `plan run`. Rule-based, no AI.
- **F live surfaces**: `watch cpu` charts refresh every 2 s; circuits animate; the GUI has real chart and graph views.
- **G temporal workspaces**: `tide workspace <time>`, `tide restore <time> as <branch>`.
- Not done: **D** (gestures such as dragging events into projects).

### Kaleb
`on(pattern)`, `every`, `daily`, `after`, `import`, runtime error line numbers, static checker (`check`), subsystem modules, `Kaleb.check`, authorization.

### Quality
77 tests (`python3 tests/run_tests.py`): language, Stream/bus/scrubbing, registry, every app, language services, permissions, sandbox reality.

### Known limitations
- Installer, Wi-Fi hardware, VirtualBox and the "KALEBOS" voice have not been verified on real hardware.
- CHOAM, Guild scans and Spice budgets are tested here without network or a desktop; behaviour on a real machine may differ.
- The sandbox needs unprivileged user namespaces (Debian default: on).
- Prescience forecasts are linear fits with stated confidence, not machine learning.

## 0.1
First bootable ISO: Lens, Stream, Tide, Kaleb (circuits), Aero/liquid-glass GUI, packages, networking, live circuits, visual mode, live editor, files, settings, lock screen.
