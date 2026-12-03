# KalebOS

A Debian-based operating system with a different idea of how to use a computer.

* **No files, folders, windows or menus.** You *say what you want* in one bar (the **Lens**).
* **One Stream.** Everything you do or make is an immutable event on a single timeline.
  Notes, tasks and history are not stored objects, they are *derived* from the Stream.
* **Time travel is built in.** Drag the **Tide** scrubber (or say `rewind 10 minutes`) and the
  entire system shows itself as it was then. Say `branch idea` to fork the timeline from that moment.
* **Programmable in its own language.** The OS is driven by **Kaleb**, a Scala-flavoured language whose
  programs are **electrical circuits**: you declare parts (batteries, switches, gates, latches, capacitors)
  and write the *paths* between them with `-->`. Running a program = powering the circuit.
  Every command ("intent") is a Kaleb function you can read in `src/kalebos/intents/*.kb` and extend
  in `~/.kaleb/intents/*.kb`. Anything you type that isn't an intent is evaluated as Kaleb code.
  See [docs/LANGUAGE.md](docs/LANGUAGE.md).

```scala
circuit Flashlight {
  val sw = Button("switch")
  val gate = Switch()
  Battery(5) --> gate.sig
  sw --> gate.ctl
  gate --> Resistor(0.8) --> Lamp("bulb") --> Ground()
  at(3, sw, 5)
}                                   // then say:  power flashlight
```

```
› note buy milk                      › rewind 5 minutes
› todo call mom                      › branch what-if
› done 2                             › find milk
› status                             › (1 to 5).map(i => i * i).sum
› wifi scan                          › wifi connect Home password hunter2
› install htop                       › apps editor          (search the Debian archive)
› theme copper                       › intent("hi {n}", "greet") { n => s"Hello, $n!" }
```

**Look:** Frutiger Aero, in copper, forest green and deep muddy red: glossy copper chrome,
forest-green glass, a dusk sky fading to red. Themes: `aero` (default), `copper`, `forest`, `sky`.

**Internet:** NetworkManager. Cables connect by themselves (DHCP). Wi-Fi is `wifi scan` then
`wifi connect <network> password <pw>` (the password is never written to the Stream). `network` and `online` tell you where you stand.

**Software:** `install <pkg>`, `remove <pkg>`, `apps <word>` (search), `update`, `upgrade`, `software`.
Installs run in the background and the Stream tells you when they finish. Packages come from the Debian archive (apt).

## Examples

Say `examples`: sorting, data structures, graph search, dynamic programming, parsing, classes and circuits, each a short Kaleb program you can read, run and open in the IDE. See [docs/EXAMPLES.md](docs/EXAMPLES.md).

## Kaleb in Kaleb

Kaleb's lexer, parser and evaluator are written in Kaleb and can run themselves: `kaleb --self prog.kb`, `kaleb --self2 prog.kb`. Python remains the bootstrap and runtime. See [docs/SELFHOST.md](docs/SELFHOST.md).

## The IDE

Say `ide`. A full development environment written in Kaleb itself: projects, editor, completion, rename, diagnostics, run, tests, a circuit debugger and Stream-backed history. See [docs/IDE.md](docs/IDE.md).

## Applications and interaction

There is no menu. Say `apps`, or ask for what you want: `find app wifi`. Fourteen native applications share the Stream (see [docs/APPS.md](docs/APPS.md)):

| | |
|---|---|
| **Mentat** maths, data, diagnostics | **Oracle** branches, what-if, promote/discard |
| **Archives** search, relations, `map` | **Spice** resource ledger, budgets, priorities |
| **CHOAM** software over APT, rollback | **Prescience** forecasts and anomalies, with evidence |
| **Guild** network, diagnose, Wi-Fi, SSH | **Houses** permissions, audit, real sandboxes |
| **Codex** hardware, services, backups | **Observatory** charts, dashboards, `watch` |
| **Workshop** circuit designer, debug, docs | **Sietch** notes, tasks, projects |
| **Tide** zoom, select, compare, restore | **Planner** `plan a, then b` |

Kaleb programs can react (`on("pkg.*") {...}`, `every(60) {...}`) and call every app (`Spice.resources`, `Guild.connections`, `Tide.branch`, ...);
background code needs permissions from Houses. See [docs/LANGUAGE.md](docs/LANGUAGE.md), [docs/EVENTS.md](docs/EVENTS.md), [CHANGELOG.md](CHANGELOG.md).

## Layout

| path | what |
|------|------|
| `src/kaleb/` | the Kaleb language (lexer, parser, interpreter, stdlib, `kaleb` CLI). Pure Python 3.11+ |
| `src/kalebos/stream.py` | the event Stream: append-only JSONL, time-travel, branches |
| `src/kalebos/runtime.py` | session: intent matching, Kaleb fallback, suggestions |
| `src/kalebos/host.py` | OS bindings exposed to Kaleb (`Stream`, `Sys`, `Time`, `UI`, `Card`, `Table`, `Bars`) |
| `src/kalebos/intents/*.kb` | the built-in commands, written in Kaleb |
| `src/kalebos/gui.py`, `themes.py` | the graphical shell (Tk, runs directly on a bare X server), Aero themes |
| `build/` | live-build config + `build.sh` that produces the bootable ISO |
| `src/kalebos/apps/` | the fourteen applications and their framework |
| `tests/` | `run_tests.py` (language + OS) and `test_apps.py` (applications, bus, permissions) |

## Build the ISO

On a Debian/Ubuntu host as root (needs Debian's `live-build` >= 20230502, `debootstrap`, `xorriso`,
`squashfs-tools`, `mtools`, `grub-pc-bin`, `grub-efi-amd64-bin`):

```
sudo ./build/build.sh          # -> build/work/live-image-amd64.hybrid.iso
```

## Run it

**VirtualBox:** New VM -> Linux / Debian (64-bit), 2 GB RAM, *Graphics controller: VMSVGA*, attach the ISO, boot.
**VMware:** New VM -> Debian 12 x64, 2 GB RAM, attach the ISO, boot (open-vm-tools gives auto-resize).
Both BIOS and UEFI boot work (hybrid ISO). It auto-logs-in and starts the KalebOS shell.

## Try it without an ISO

```
PYTHONPATH=src python3 -m kaleb                     # Kaleb REPL
PYTHONPATH=src python3 -m kaleb examples/hello.kb   # run a program
PYTHONPATH=src python3 -m kaleb examples/circuits.kb # power a circuit
PYTHONPATH=src python3 -m kalebos.gui               # the shell, in a window (needs python3-tk)
python3 tests/run_tests.py
```

## Kaleb in one screen

```scala
case class Task(id: Int, text: String, done: Boolean = false)

sealed trait Shape
case class Circle(r: Double) extends Shape
case class Rect(w: Double, h: Double) extends Shape

def area(s: Shape): Double = s match {
  case Circle(r)  => 3.14159 * r * r
  case Rect(w, h) => w * h
}

val shapes = List(Circle(1.0), Rect(2.0, 3.0))
println(shapes.map(area).sum)
for (i <- 1 to 3 if i != 2) yield s"item $i"
Some(3).map(_ + 1).getOrElse(0)
```

Alongside circuits, ordinary Scala-style code is supported: `val/var/def`, lambdas, placeholders (`_ + 1`), `case class`, `class`, `object`, `trait`,
pattern matching (constructors, tuples, lists, `::`, guards, alternatives, typed patterns),
`for` comprehensions, `try/catch/finally`, `Option`, `List`, `Map`, tuples, string interpolation `s"..."`.
Types are parsed and ignored (Kaleb is dynamically typed for now).

## Status / roadmap

- [x] Kaleb language v0.1 (interpreter) with circuits: parts, `-->` paths, discrete-time simulation, oscilloscope view
- [x] Stream, intents, time travel, branches, themes
- [x] Graphical shell, bootable live ISO (BIOS + UEFI)
- [x] Networking (NetworkManager, Wi-Fi) and package management (apt) from the Lens
- [x] Frutiger Aero theme
- [ ] Disk installer: included (Debian installer, see `docs/INSTALL.md`), end-to-end install not yet verified
- [ ] Static types + compiler for Kaleb, persistent Stream across live boots, networking intents (wifi), sound
