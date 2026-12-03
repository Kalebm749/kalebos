# Kaleb: programs are circuits

Kaleb keeps Scala's syntax (`val`, `def`, `case class`, pattern matching, `for` ...) but a Kaleb
*program* is an **electrical circuit**: you declare parts and write the wiring paths between them.
Running a program means **powering the circuit** and letting voltage propagate.

```scala
circuit Flashlight {
  val cell = Battery(5)            // a 5 V source
  val sw   = Button("switch")      // an input you can press
  val gate = Switch()              // passes `sig` only while `ctl` is high
  cell --> gate.sig                // a wire:  source --> destination
  sw   --> gate.ctl
  gate --> Resistor(0.8) --> Lamp("bulb") --> Ground()   // a path of several parts
  at(3, sw, 5)                     // test bench: press the switch at tick 3 ...
  at(9, sw, 0)                     // ... and release it at tick 9
}
Flashlight.power(15)
```

```
switch ▁▁▁██████▁▁▁▁▁▁            <- oscilloscope view of every Lamp / Out / Probe / Clock / Button
bulb   ▁▁▁▁▁▁▆▆▆▆▆▆▁▁▁
t=6   bulb ON
t=12  bulb OFF
```

## Rules of the physics

* A **wire** carries a number of volts. **5 V is HIGH**; anything `>= 2.5` reads as logic 1.
* `a --> b` wires the output of `a` into the next free input of `b` and returns `b`, so paths chain:
  `a --> b --> c`. Name an input explicitly with `b.ctl`, `latch.s`, `gate.in1`.
* `(a, b) --> g` feeds several sources into one part, in order. `a --> (x, y)` fans one out.
* Time is **discrete**: each tick every part computes its output from its inputs' outputs on the previous
  tick (one tick of propagation delay per part). So feedback loops, latches, clocks and counters behave
  like real sequential hardware.
* Two outputs can not drive one input: that is a **short circuit** (error). Combine them with `Or` / `Sum`.
* Parts must live in a `circuit { }` block. A circuit can contain other circuits (a *composite*): its
  `In("x")` parts become its inputs, its `Out("y")` parts its outputs: `(a, b) --> halfAdder`, `halfAdder.sum`.
* Circuits take parameters (`circuit Chain(n: Int) { ... }`) and ordinary Kaleb code runs while the circuit is
  built, so `for` loops can generate hardware.

## Parts

| group | parts |
|---|---|
| sources | `Battery(v=5)` `Const(v)` `Clock(half_period)` `Button("n")` `In("n")` |
| sinks / meters | `Lamp("n")` `Out("n")` `Probe("n")` `Ground()` |
| analog | `Resistor(k)` (passes the fraction k) `Divider(r1, r2)` `Amp(gain)` `Diode()` `Capacitor(c)` `Delay(n)` `Sum()` |
| control | `Switch()` / `Relay()` (`.sig`, `.ctl`) `Mux()` (`.sel .a .b`) `Comparator()` (`.a .b`) |
| logic | `And Or Not Nand Nor Xor Xnor` |
| memory | `Latch()` (`.s .r`) `FlipFlop()` (`.d .clk`) `Toggle()` `Counter(max)` (`.clk .reset`) |
| your own code | `Fn(x => x * 2)`: a part whose behaviour is an ordinary Kaleb function |

## Driving and reading a circuit

`c.power()` reset + run until settled (or a fixed `c.power(30)`), `c.run(n)`, `c.tick()`, `c.press("n")`,
`c.release("n")`, `c.set("n", v)`, `c.at(tick, "n", v)`, `c.read("n")` (volts), `c.lit("n")` (bool),
`c.scope` (oscilloscope text), `c.schematic` (the wiring paths), `c.parts`, `c.events`.

## In KalebOS

Say `circuits`, `power flashlight`, `power blinker for 30 ticks`, `schematic alarm`, `learn circuits`.
Type `circuit Mine { ... }` on one line (separate statements with `;`) and it is saved on the Stream:
rewindable, branchable, and part of your timeline. `undo` removes it.
From a terminal: `kaleb examples/circuits.kb` powers the file's `Main` circuit (or its last one).

## Circuits that touch the machine

Two extra parts connect a circuit to the real computer:

| part | meaning |
|------|---------|
| `Sense("online")` | a source that reads the machine: `online`, `cpu`, `memory`, `battery`, `hour`, `minute`, `night` (0-5 V; booleans are 0 or 5) |
| `Act("notify", "text")` | a sink that acts on a rising/falling edge: `notify` (posts to the Stream), `wifi` (radio on/off), `run` (shell command on rising edge) |

Simulating a circuit (`power X`) is always safe: `Sense` is driven with `at(t, part, v)` and `Act` only records what it would do.
Only `go live X` wires it to the real machine (one tick per second); `stop X` cuts it off; `live` lists running circuits.
See `examples/live.kb`.

## Visual mode

Every Kaleb program is a circuit, so every program can be watched working:

- `see <circuit>` (or `view`, `open`) draws the schematic and animates the recorded run: wires glow copper while they carry
  5 V, lamps light up, and each part shows its live voltage. Click it to pause.
- A circuit that is `go live` shows the machine's real signals, updating continuously.
- `visual mode on` makes `power <circuit>` show the animated schematic automatically; `visual mode off` goes back to text.

## Writing programs in files

Programs are `.kb` files in `~/.kaleb/programs/`. They load at boot, so your circuits and intents are always there.

- `edit <name>` creates (from a template) or opens `<name>.kb` in the built-in editor. Ctrl+S saves, Ctrl+R saves and runs, Esc closes.
- `run <name>` runs the file; if it defines circuits it switches on `Main` (or the last one). `see <circuit>` animates it.
- `programs` lists them; `delete program <name>` removes one.

From a terminal (`kaleb` on the installed system) `kaleb file.kb` also runs a file.

### The editor is live

`edit <name>` opens a split editor: code on the left, the circuit it builds on the right.

- Every change re-runs the program in a sandbox (no access to the machine) and the schematic updates as you type; wires glow as the circuit runs.
- A syntax error highlights its line and keeps the last working schematic on screen, marked "showing the last good version".
- Click a part in the diagram to jump to the line that defines it. Put the cursor on a line and the parts it mentions light up.
