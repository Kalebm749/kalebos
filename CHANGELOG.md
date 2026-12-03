# Changelog

## Imperial Expansion (unreleased, after 0.1)

### Platform
- **Application framework** (`src/kalebos/apps/`): `NativeApp` (metadata, permissions, state, Stream publish/subscribe), a registry with capability search,
  pins, `about`, user apps written in Kaleb (`app(...)`, `new app`), shareable `.kbapp` bundles, discovery without menus (`apps`, `find app wifi`).
- **Stream as connective tissue**: `publish`/`subscribe` event bus, documented schema ([docs/EVENTS.md](docs/EVENTS.md)), secret scrubbing in `emit`,
  TF-IDF index and project projections that never write to the log, branch-aware `visible()`.
- **Authorization**: `Session.require`, `GUARDS` over privileged host calls, background code runs as its program; every decision is audited.

### The Kaleb IDE (`ide`)
- An IDE written in Kaleb (`src/kalebos/ide/*.kb`, about 1,500 lines): projects, tabs, editor with highlighting, undo, auto-indent, brackets, find, completion, go to definition, references, project-wide rename,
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
67 tests (`python3 tests/run_tests.py`): language, Stream/bus/scrubbing, registry, every app, language services, permissions, sandbox reality.

### Known limitations
- Installer, Wi-Fi hardware, VirtualBox and the "KALEBOS" voice have not been verified on real hardware.
- CHOAM, Guild scans and Spice budgets are tested here without network or a desktop; behaviour on a real machine may differ.
- The sandbox needs unprivileged user namespaces (Debian default: on).
- Prescience forecasts are linear fits with stated confidence, not machine learning.

## 0.1
First bootable ISO: Lens, Stream, Tide, Kaleb (circuits), Aero/liquid-glass GUI, packages, networking, live circuits, visual mode, live editor, files, settings, lock screen.
