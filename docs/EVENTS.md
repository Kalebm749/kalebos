# The Stream and its events

The Stream is KalebOS's single source of truth: an append-only JSON-lines file (`~/.kaleb/stream.jsonl`). Every note, task, circuit, package
change, permission check and application message is an event on it. Anything else you see (notes, projects, search indexes, charts, the sidebar)
is a **projection**: computed from the log, never written back into it. Nothing in the log is ever rewritten; "deleting" appends a `void` event.

## An event

```json
{"id": 12, "ts": 1796328425.7, "kind": "note", "text": "buy oat milk", "ref": null, "data": null, "branch": "main"}
```

| field | meaning |
|---|---|
| `id` | positive for things you made (notes, tasks, circuits), negative for machinery (said/result/event/audit) |
| `ts` | seconds since the epoch; the Tide cursor selects events with `ts <=` the cursor |
| `kind` | `said result system note task done void circuit branch switch pkg event audit project` |
| `text` | human-readable summary |
| `ref` | id of the event this one refers to (`done` -> task, `void` -> anything) |
| `data` | structured payload (object) or null |
| `branch` | the timeline it belongs to; a branch sees its parent's events up to the fork point |

## Application events (`kind: "event"`)

Applications publish with `stream.publish(source, type, text, **data)`; from Kaleb: `Stream.emit("event", text)` is a plain event, apps use the
Python API. The payload is `data = {"source": "<app>", "type": "<what>", ...fields}`. Subscribe with a pattern: a kind (`"note"`) or `"source.type"`
with `*` wildcards (`"choam.*"`, `"guild.connected"`):

```scala
on("choam.installed") { e => Stream.emit("note", "installed " + e("text")) }
```

The handler receives a map: `id ts kind text source type data`. Handlers run one at a time on a worker thread, as the program that registered them
(so its House permissions apply), and are disabled automatically if they fire more than 20 times in 10 seconds (event loops). Errors are published as
`lang.error`.

Events published by the system, by source:

<!-- events -->
| source | types |
|---|---|
| `archives` | `mapped`, `reconstructed` |
| `choam` | `install-started`, `remove-started`, `repo-added`, `verified` |
| `codex` | `backup`, `restore`, `service` |
| `guild` | `connected`, `devices-seen`, `diagnosed`, `disconnected`, `probe`, `remote-added`, `remote-run` |
| `houses` | `granted`, `policy`, `quota`, `revoked`, `sandboxed`, `trust` |
| `lang` | `error` |
| `mentat` | `computed`, `experiment-run` |
| `observatory` | `dashboard` |
| `oracle` | `compared`, `discarded`, `experiment`, `promoted`, `simulated` |
| `planner` | `plan-run`, `planned` |
| `prescience` | `analyzed` |
| `sietch` | `collected`, `linked`, `project-add`, `project-created`, `reminder-fired`, `reminder-set` |
| `spice` | `budget-exceeded`, `budget-set`, `priority-set` |
| `tide` | `diff`, `restored` |
| `workshop` | `component-saved`, `design`, `saved`, `workspace` |
<!-- /events -->

## `audit` events

Every permission check made on behalf of an application: `{"app": "mine", "perm": "exec", "ok": false}`. Houses shows them (`houses audit`).

## Secrets never enter the Stream

`Stream.emit`/`publish` scrub every event before it is written: values under keys matching `pass|secret|token|api key|credential|private key|auth|psk|cookie`
become `••••`, and text such as `password: x`, `api_key=x`, bearer tokens, `ghp_…`, `sk-…` and PEM private keys is masked. Intents with a `{secret}`
placeholder are redacted before they are recorded as "said". This is a safety net, not permission to put secrets in events.

## Branches and the past

`branch <name>` forks the timeline at the cursor (or now). Writes while the cursor is in the past are refused (`The past is read-only`) except for
system kinds. `tide restore <time> as <name>` rebuilds the workspace of an earlier moment as a branch.
