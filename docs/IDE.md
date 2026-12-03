# The KalebOS IDE

Say `ide`. The IDE is written entirely in Kaleb: the editor, highlighter, code intelligence, project model, test runner,
circuit debugger and version history are `.kb` files in `src/kalebos/ide/`. The only non-Kaleb part is a small generic
window API (`Win`) that draws whatever scene a Kaleb handler returns.

| File | Job |
|---|---|
| `ide_lib.kb` | helpers, syntax highlighting (memoized per line), line diff, scene helpers |
| `ide_ed.kb` | the text buffer: cursor, selection, undo/redo, auto-indent, auto-close brackets, word moves, comment toggle, move/duplicate line |
| `ide_intel.kb` | symbol index, completion, references, rename |
| `ide_state.kb` | projects, files, saving, history, diagnostics, run, tests, circuit stepping and breakpoints |
| `ide_app.kb` | layout, keyboard and mouse input, overlays, rendering |

## Keys

| | |
|---|---|
| Files | Ctrl+P go to file, Ctrl+N new, Ctrl+S save, Ctrl+Shift+S save all, Ctrl+Shift+O projects, Ctrl+W close tab, Ctrl+B sidebar |
| Edit | Ctrl+Z / Ctrl+Y, Ctrl+C/X/V, Ctrl+A, Ctrl+D duplicate, Ctrl+/ comment, Alt+Up/Down move line, Tab / Shift+Tab indent |
| Navigate | Ctrl+F find (F3 next), Ctrl+G line, Ctrl+O outline, F12 definition, Shift+F12 references, F2 rename across the project |
| Complete | Ctrl+Space, or a dot after a module name (`Files.`) |
| Run | F5 run, F7 tests, F6 next panel |
| Circuits | F10 / Shift+F10 step a tick, F9 breakpoint on a part (or click it in the list), F8 run to the next breakpoint |
| History | Ctrl+H |
| Everything | Ctrl+K command palette, F1 help |

## What each part does

- **Projects** live in `<things>/projects/<name>`. A new project gets a working circuit.
- **Diagnostics** run when you pause typing: the static checker plus a trial run in a throwaway interpreter with no host access. Errors get a red squiggle, a gutter dot, an entry in *problems*, and a count in the status bar.
- **Run (F5)** runs the file in your session; output and errors go to *output*. A file that builds a circuit also fills the *circuit* panel.
- **Tests (F7)**: a file named `*_test.kb`, or the current file, is run with `test("name") { u => assertEq(a, b) }`, `assertEq` and `assertTrue` available. Results are listed as pass or fail.
- **Circuit panel**: the live diagram of the last circuit, with a tick scrubber, per-part voltages, breakpoints that stop at the first tick a part is HIGH, and a scope trace of the first breakpoint.
- **History**: every save is a Stream event (`ide.saved`) and keeps a snapshot by content hash under the data directory. Ctrl+H lists versions of the file; Enter diffs one against the current text in the *diff* panel.
- **Rename (F2)** rewrites whole-word matches in every project file and saves them; it is a text rename, not a semantic one, so a local variable with the same name in another function is renamed too.

## Limitations

- Immediate-mode drawing: the whole scene is rebuilt on every event. It is fine for files of a few thousand lines.
- One editor pane (tabs, no split view). No mouse drag-and-drop of circuit parts; the circuit panel is read-only.
- Completion, definitions and references are regex based, not a full semantic analysis.
- Breakpoints are on circuit parts and ticks, not on lines of imperative code; there is no line stepper.
- Needs the GUI. Headless, the same handler can be driven through `Surface.send` (the tests do).
