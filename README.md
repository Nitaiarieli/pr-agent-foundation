# PR agent foundation

Offline, local-first prototype of a software engineering agent workflow. It is preparation for a later transfer into Eragon's environment. This repository does not connect to Eragon, Slack, Linear, git hosts, model providers, or any other live service.

This is not production software.

## What this prototype is for

The intended future flow is:

1. A user selects a Slack message or Linear ticket.
2. The agent understands the task.
3. It inspects an authorized repository.
4. It plans and implements a change.
5. It tests the change.
6. It prepares a pull request.
7. It handles review through completion.

This prototype simulates that flow with Python's standard library only.

## What actually works offline

These parts are implemented in this repository and are designed to run locally:

- Durable workflow state machine stored in SQLite
- Append-only audit trail
- Idempotent run keys and per-step result replay
- Adapter interfaces for ticket sources, repository operations, a model, and pull requests
- Deterministic fake adapters and fixture tickets
- Quality gates before pull-request creation and merge
- Explicit approval gates for external writes, merges, and dependency use
- Secret redaction for logs, audit payloads, CLI output, and CLI error text
- Storage-boundary checks that keep approval scope and label aligned with run mode
- CLI commands for a simulated happy path, a failure/retry path, demo replay, and non-demo runs
- Unit tests written with `unittest`, including demo replay, crash recovery, and the safety cases above
- A read-only Tkinter process-and-agent map for recorded runs in a user-selected prototype store, plus a built-in illustrative in-memory example

The fake repository is a tiny `demo/hello` tree. The fake model is rule-based. The fake test runner checks greeting text and, after review, a docstring. No real tests are executed against a real project.

## Approval isolation

Approval records have two scopes:

| Scope | Label | Who may create it | Who may consume it |
| --- | --- | --- | --- |
| `user` | `EXPLICIT_USER_APPROVAL` | Non-demo `run`, `resume`, and `approve` | Non-demo offline flows only |
| `simulated` | `SIMULATED_APPROVAL_NOT_USER_AUTHORIZATION` | `demo`, `demo-retry`, and `demo-replay` | Demo and demo-replay flows only |

Rules enforced by the prototype:

- Non-demo flows pause until an explicit user approval is recorded.
- Demo and demo-replay approvals are labeled simulated and stored in isolated demo data directories.
- Simulated approvals never create, reuse, or substitute for user authorization.
- User approvals are never consumed by demo flows.
- Replay of a demo run reuses only that demo run's simulated records.
- Replay of a non-demo run does not invent approvals. It continues only with explicit approvals already recorded for that run, or waits again.
- Every prototype approval, including explicit local ones, is marked `live_authorization: false`.
- `Store.record_approval()` rejects a scope or label that does not match the run mode.
- `Store.has_approval()` returns false when the requested scope does not match the run mode.
- `require_user_authorization_for_live()` always fails. Live authorization is unwired and fail-closed.

A future live integration must collect fresh real user authorization for writes, merges, and dependency use. It must ignore demo databases, simulated labels, and this prototype's local approval rows.

## What is a stub

These seams exist as interfaces or fake behavior only:

- Slack message ingestion
- Linear ticket ingestion
- Real repository clone, branch, commit, and push
- Real test execution
- Real model / LLM calls
- Real pull-request create, comment, review sync, and merge
- Eragon runtime, identity, and transport
- Credential loading
- Network clients of any kind

The fake pull-request URLs use `https://git.example/...` and are never contacted.

## Quality gates

Before a simulated pull request is created, the workflow checks:

- The ticket repository is authorized (`demo/hello` only)
- A plan with steps and file changes exists
- Planned file changes are present in the fake working tree
- Simulated tests passed
- No secret-like values appear in planned or current files
- The plan names a test command

Before a simulated merge, the workflow checks:

- Simulated retests passed
- Review comments are resolved
- The fake pull request is open or updated

Dependency use is a separate gate. Ticket `LIN-202` requests the `requests` dependency. The prototype records that request in a fake `requirements.txt` only after explicit dependency approval. It never installs packages.

## How to run later

The authoring session that created this repository did not execute the code or tests. When you choose to run it, use only the standard library from the repository root:

```text
python -m pr_agent tickets
python -m pr_agent demo
python -m pr_agent demo-retry
python -m pr_agent demo-replay
python -m pr_agent run --source linear --ticket-id LIN-101
python -m pr_agent approve --run-id <id> --kind writes
python -m pr_agent resume --run-id <id>
python -m pr_agent approve --run-id <id> --kind merge
python -m pr_agent resume --run-id <id>
python -m pr_agent status --run-id <id>
python -m pr_agent audit --run-id <id>
python -m pr_agent.ui
python -m pr_agent.ui --data-dir var/pr-agent
# In the status window, Demo shows the illustrative in-memory example.
python -m unittest discover -s tests -v
```

Non-demo `run` stops at the write-approval gate and exits with code 2 until you record explicit approval. Demo commands print a simulated-approval banner and create a fresh session directory under the chosen `--data-dir`, such as `var/pr-agent/demo-*` or `var/pr-agent/demo-retry-*`. They never delete the operator-supplied `--data-dir` or any existing session. `demo-replay` reuses the newest matching demo session, or `--demo-dir` if you pass one.

## Operator status view

The status view is a local, read-only Tkinter window. It shows a high-level node-and-link map of workflow processes, last recorded actors, and unwired integrations. It does not start runs, record approvals, or merge. It does not start in the background and does not change OS settings. It is not a live monitor.

Manual open, example, and refresh:

1. From the repository root, run `python -m pr_agent.ui`. With no `--data-dir`, the window opens on the built-in illustrative offline example.
2. Click **Demo** at any time to show that same in-memory example again.
3. Click **Open store...** and choose an existing prototype data directory, or an existing `workflow.sqlite` file.
4. Click **Refresh** after the prototype writes new state. The window does not poll on its own. If a store path is selected, Refresh reads that store. If no store is selected, Refresh reloads the illustrative example.
5. Optionally start with a path: `python -m pr_agent.ui --data-dir <existing-path>`. That launch reads the selected store and does not open the example first.

The map is Obsidian-inspired only in the sense of a dark node-and-link overview with selection and details. It is an original local view, not a copy of another product's assets or branding, and it has no Eragon logo.

The window starts from the reported screen size with margins for a typical taskbar, then reflows when resized. The header stays compact: illustrative or recorded-store status, **unknown/not connected** liveness, **not connected** integrations, and a one-line WAL/TOCTOU limit. Click **Limits** for the full WAL refusal and race text. The map is the main pane. The details pane scrolls, so selected-node information is not clipped.

Click a node on the canvas, or choose it in the node list, to inspect details. Process nodes show recorded workflow stages. Agent nodes show the last recorded actor only. Integration nodes for Slack, Linear, the model, Git, and the pull-request host stay **not connected**. Node faces grow to keep wrapped titles and status lines inside the node. Canvas link labels are drawn only when they do not overlap a node. The selected node's links are also listed in Details. The mouse wheel scrolls the pane under the pointer: map, node list, or details. Shift-wheel scrolls the map horizontally. Scrollbars remain available if the map is larger than the canvas.

The header labels the current view. The illustrative example shows the illustrative banner. A store view shows **Recorded store view. This is not the illustrative example.** A partial read keeps a partial outline and **PARTIAL FAILURE**. A failed read with no rows uses a failed outline and **STORE READ FAILED**.

The illustrative example is built-in sample data in memory. It walks the ticket-to-PR workflow stages for sample ticket `LIN-101` and sample run `illustrative-run-lin-101`. Every example node is labeled as an illustrative offline example. The sample actor is labeled as not a real active agent. The example does not start a run, record approval, or merge, and the window has no approval, start, or merge controls.

Store reading stays separate. A missing, incompatible, busy, WAL-refused, or otherwise failed store read shows that failure. The view does not silently substitute the illustrative example for a failed read.

The view reads `workflow.sqlite` in the selected directory and in its immediate child directories, so a parent such as `var/pr-agent` can include offline state and `demo-*` session stores. It does not create a missing store.

Store details come only from recorded data: store path, run id, source, ticket, mode, stage/status, pending approval, approval/resume status, last audit event, last event timestamp, and last recorded actor. Demo runs are labeled **simulated demo**. Offline runs are labeled **offline**. Illustrative example nodes are labeled **illustrative offline example**. Row details are keyed by store path plus run id, so two stores can share a run id without mixing their details.

Pending approval is shown only when the persisted state is a waiting state and the matching approval row is absent. If the matching approval is already recorded and the run is still in that waiting state, the view labels it as approval recorded and the run not resumed. After the run leaves the waiting state, the view labels it as not waiting for approval. Process-node faces keep the recorded-stage text even when a pending approval is also present.

Liveness is always **unknown**. Actual activity is shown as **unknown/not connected**. A persisted stage or last recorded actor is not treated as proof that a process or agent is working at that moment. The last recorded actor is a historical audit field, not a live worker identity.

The window states that live Slack, Linear, model, Git, and pull-request integrations are NOT wired.

SQLite WAL readers can update WAL/SHM sidecar lock state. This view therefore refuses WAL-mode stores and any store that currently has `-wal` or `-shm` sidecar files. It does not use SQLite immutable mode, because that can ignore current WAL frames and present older checkpointed content as current. The prototype `Store` enables WAL, so stores created by the current CLI are refused until a later non-mutating read method exists. The view reports that refusal instead of opening those files. Use the illustrative example to inspect the high-level stage layout without opening those stores.

The WAL/sidecar precheck and the later SQLite open are separate steps. If another process changes the selected store between those steps, this reader cannot guarantee a non-mutating open or that any displayed rows are current. That race is unverified here. This view does not claim safe live monitoring.

If the selected path is missing, incompatible, busy, refused for WAL, or hits an unexpected reader error, the view shows that error and stays usable. If some discovered stores can be read and others cannot, the window labels the result as a **partial failure** and keeps the successful rows. Open and Refresh run the read on a background thread so the window can keep responding. A later Open or Refresh, or closing the window, discards an in-flight result so a previous path cannot overwrite the current view.

Useful fixture tickets:

- `linear` / `LIN-101`: greeting fix
- `slack` / `SLACK-42`: same greeting fix from a selected message
- `linear` / `LIN-202`: greeting fix plus dependency approval
- `linear` / `LIN-303`: greeting fix used by the retry demo
- `linear` / `LIN-404`: unauthorized repository, expected to fail

## How to integrate later

Keep the workflow, store, gates, approval scopes, and redaction. Replace fakes behind the existing protocols:

- `TicketSource` for Slack and Linear
- `RepositoryOps` for authorized repository inspect, local edit, and test
- `ModelAdapter` for understand / plan / implement / review handling
- `PullRequestAdapter` for create, review, update, and merge

Wire live adapters only after:

1. The operator selects a ticket.
2. The repository is on an allow-list.
3. Fresh real user authorization is recorded for the specific write, merge, or dependency action.
4. Simulated demo records are excluded by scope and label checks.

Local fake `apply_changes` is a working-tree edit. A future `push_branch`, pull-request write, or merge is an external write and must stay behind explicit live approval.

## Transfer to another computer

Copy the repository files. Copy a prototype data directory only if you want to inspect its recorded history on the other machine. On the destination computer, use a Python 3.10+ install that includes Tkinter, then open the status view with `python -m pr_agent.ui`. The window opens on the illustrative in-memory example. Use **Demo** to return to that example, or **Open store...** and **Refresh** for a selected store. The view does not migrate, rewrite, or repair a store. Current prototype stores use SQLite WAL, so this view will refuse them rather than risk mutating WAL/SHM sidecars or showing stale checkpointed data. A failed store read is shown as a failure and is not replaced by the example. Do not treat copied demo approvals as live authorization.

## How to transfer into Eragon later

Treat this package as a portable core:

1. Copy `pr_agent/` into the Eragon workspace without bringing `var/` state.
2. Keep SQLite or replace `Store` with Eragon's durable store, preserving run, audit, step-result, and approval tables.
3. Implement Eragon-backed adapters for the four protocols.
4. Map Eragon's user confirmation UI to `SCOPE_USER` / `EXPLICIT_USER_APPROVAL` only.
5. Leave demo commands and `SCOPE_SIMULATED` out of the live path.
6. Re-validate authorization at the live boundary even if a local prototype approval exists.
7. Keep secret redaction on every log and audit sink Eragon uses.

Do not import this prototype's demo approvals, fixture tokens, or local SQLite files into a live Eragon environment.

## Security notes

- No credentials are included.
- Logs, audit details, stored approval notes, and CLI error text pass through redaction.
- Demo commands create a new session directory and leave existing operator files in place.
- Approval writes are checked again at the storage boundary.
- Authorized sources are `slack` and `linear`.
- The only authorized repository is `demo/hello`.
- The prototype never opens a network connection.

## Remaining limitations

- Redaction is regex-based and can miss secret formats that those patterns do not cover.
- Demo session directories accumulate under `--data-dir`. The prototype does not delete them.
- `demo-replay` selects the newest `demo-*` session that contains `LIN-101`. Older sessions stay on disk.
- Crash recovery is implemented and covered by a written regression test, and that test has not been executed in this authoring session.
- SQLite WAL files and Windows file locking remain unverified here.
- Fake adapters still persist local JSON only. They are not a live authorization boundary.
- The status view is read-only. A previous local run opened the earlier layout; this compacted layout has not been launched in this authoring session.
- The status view does not measure OS processes, so it cannot say which agent is working at a given moment. Actual activity is shown as unknown/not connected.
- The node-and-link map is a high-level recorded-status display. It is not safe live monitoring.
- Compact layout, wheel scrolling, and Windows work-area fitting are written here and remain unverified in this authoring session. Startup geometry uses Tk screen width and height, not a separate Windows work-area query.
- The status view refuses WAL-mode stores and stores with WAL/SHM sidecars. It does not create a missing database. Current prototype `Store` files use WAL, so the view cannot display them without a later non-mutating read method. The built-in illustrative example is the demonstrable high-level view for that case.
- The WAL/sidecar precheck and SQLite open are not atomic. Concurrent changes to a selected store can race that check. This view does not claim a non-mutating guarantee under concurrent changes.
- A rollback-journal store with a leftover hot journal was not given a separate fail-closed check. Opening such a file could still trigger SQLite recovery.
- The illustrative example is sample data only. It is not recorded history, not a live agent, and not a fallback for a failed store read.
- Tkinter must be present in the local Python install. Some minimal Python builds omit it.
- Status-view tests use temporary fixtures and have not been executed here.

## Untested and unwired

Nothing in this repository was executed while these changes were written. The new tests, compacted status map window, and Windows runtime behavior remain unverified here.

Still unwired:

- Live Slack, Linear, git, model, and pull-request adapters
- Eragon transfer and runtime
- Real user identity for approval
- Live authorization checks beyond the always-failing stub
- Installation or use of any third-party dependency

Do not treat this prototype as production-ready.
