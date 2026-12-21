# Counterproof: the factory

Counterproof is an evidence-gated software factory. Four coding-agent seats work as peers in
one Band Desktop room. They take a written assignment, split it into owned scopes, build it in
parallel, and accept nothing until a seat that did not write the code has reproduced the
result at one exact commit. The mandates in [`mandates/`](mandates/) are generic: they name no
endpoint, field, error or test, and they work for any service you can specify in writing.

## Seats

| Seat | Handle | Harness | Model | Effort | Owns |
|---|---|---|---|---|---|
| Coordinator | `@bossfemzy10/coordinator` | Claude Code | `claude-opus-5-5` | high | requirements, decomposition, file ownership, interfaces, integration, timing, stage progression |
| Builder | `@bossfemzy10/builder` | Codex | `gpt-6.3-astra` | high | the primary implementation scope |
| Specialist | `@bossfemzy10/specialist` | Codex | `gpt-6.3-astra` | high | a second, disjoint scope: measured objectives, performance, UI, persistence |
| Verifier | `@bossfemzy10/verifier` | Claude Code | `claude-opus-5-5` | high | independent requirement ledger, independent checks, verdicts |

Both implementers run on one model family and both reviewing seats on another, so the product
code is judged by a model that did not write it. Every seat commits under its own Git identity
(`<Seat> (Counterproof)`).

## How the work flows

1. **Open a stage.** The Coordinator reads only the current stage's specification, copies the
   finalized previous folder forward and commits the copy unchanged before anyone edits it.
2. **Hand over the whole task.** The Coordinator posts the full specification verbatim, in
   numbered parts of at most 5,000 characters (Band's message limit), addressed to every seat.
   Then each seat gets an assignment: owned files, interfaces, acceptance criteria, time budget.
3. **Verify before seeing the code.** While the implementers build, the Verifier writes
   `verification/stage-N/LEDGER.md` from the specification alone (one row per requirement, the
   scenario that would show it holds, and whether a supplied check covers it) and then writes its
   own black-box checks.
4. **Build in parallel.** Builder and Specialist work on disjoint files at once, agree
   interfaces directly in the room, and commit increments.
5. **Verify at an exact revision.** The Verifier checks out the integrated SHA in a fresh
   `git worktree`, runs the official harness and its own checks against a container built from
   that worktree, and updates the ledger.
6. **Resolve counterexamples directly.** A REJECT (requirement text, SHA, reproduction, expected,
   observed) goes straight to the owning seat and the REPAIR comes straight back. The
   Coordinator is copied and steps in only for disputes, cross-scope fixes or after three rounds.
7. **Finalize.** A stage is complete when the Verifier's isolated-mode harness run on the exact
   SHA claims the stage and the ledger has no open must-fix row. The folder is then frozen and
   only then is the next specification opened.

Messages are conversational except handoffs and verdicts, which start with one header line
(`TYPE WORK-ID stage=N from=@… to=@…`) and carry fixed fields: requirements, revision, files,
coverage, commands, results, evidence, risks, next action.

## How it catches bad work

- **The ledger comes before the code**, so "done" is defined by the specification, not by what
  the implementation happens to do. Each row is `verified at <sha>`, `failed at <sha>`,
  `unverified` or `blocked`, and any later commit to the folder makes a row stale.
- **Verdicts are bound to a SHA.** The Coordinator rejects evidence about any other revision.
- **Reproduction, not reports.** The Verifier reruns everything itself from a clean worktree and a
  clean container, with the judged limits (2 CPUs, 3 GiB, no network).
- **Beyond the shipped checks.** The ledger marks which requirements the sample checks cover;
  the rest get independently authored checks (restart durability, concurrency, volume, state
  transfer, interpretation of ambiguous clauses).

What it caught in the judged run, all visible in `room.json`:

- **A scale problem the sample checks never exercise.** The Builder's own probe found that
  importing a state with 180,000 open exposures took 23.8 s. It reworked the import path, and at
  `ba1b105` the same import took 1.08 s.
- **An over-tight internal target.** The Coordinator had asked the Specialist for 200 ms plans,
  then corrected itself against the specification's 1 s limit, so tuning stopped where the
  requirement was already met.
- **Bugs in the checker, not the product.** The Verifier's first run of its own suite showed
  31/33; it traced both failures to its checker, fixed them in `2fec0fd` and reran 33/33 before
  giving any verdict.
- **An uncommitted dependency in stage 2.** The Verifier found that `stage-2/dashboard.html` was
  never committed, so the stage-2 Dockerfile could not build at any commit. No stage-2 verdict was
  issued.
- **Ambiguity resolved before coding.** The Verifier published how it would read five
  easy-to-misread clauses before any candidate existed; the Coordinator made those readings
  binding on every seat.

No REJECT was issued in this run. Every candidate the Coordinator sent to the Verifier passed
at its exact SHA, and the defects above were caught and fixed by their owners before a candidate
was cut. The mandates value that equally: a rejection only counts when it changes the work.

## Result

| Stage | Outcome |
|---|---|
| 1 | **Complete and verified at `ba1b105`.** Official harness, isolated mode: stage 1 passes and is claimed, and the stage-2 overshoot probe fails as it should. Verifier's own checks: 33/33. Ledger: 51/51 rows verified at `ba1b105`. Quarter loss against the specification's starting policy on two test quarters (the Verifier's own run): 2,098,996 vs 3,285,463, 0.64×. |
| 2 | **Not completed.** API, ecosystems, shared slots, freezes, yanks and the stage-1 import were committed; the Verifier's stage-2 ledger and checks were committed. The dashboard file was never committed, and the implementer seats then reached their provider usage limits, so no stage-2 candidate was verified. `stage-2/` is left exactly as the band committed it. |
| 3, 4 | Not started. |

Stage 1 commits: 16 (Builder 5, Specialist 5, Verifier 5, Coordinator 1), from 15:48 to the
VERIFIED commit at 16:13 WAT. Stage 2 commits: 8 (Builder 3, Specialist 2, Verifier 2,
Coordinator 1).

## Costs and time

Measured with `python -m harness usage` over the four judged seats (practice sessions and the
setup assistant's session excluded):

| Model | Seats | Input | Cache write | Cache read | Output | Spend |
|---|---|---|---|---|---|---|
| `claude-opus-5-5` | Coordinator, Verifier | 366 | 850,680 | 19,654,340 | 138,077 | $10.95 at the harness price table |
| `gpt-6.3-astra` | Builder, Specialist | 300,605 | 0 | 23,091,642 | 73,166 | not in the harness price table; about $14.57 at `gpt-6.2-astra` list prices |

Both providers were used through subscriptions, not pay-per-token APIs, so the dollar figures
are list-price equivalents.

**Delivery time** (first to last seat message in `room.json`): 15:48:48 → 16:24:13 WAT,
35 minutes 25 seconds. The room holds 57 seat messages (Coordinator 22, Builder 14,
Specialist 14, Verifier 6) and one human message, the dispatch. Every pair of seats addressed
each other by handle in both directions.

**What it cost in limits.** At high effort, the two Opus seats used up a Claude 5-hour usage
window (shared with the setup assistant's own session on the same account) in about 30 minutes
of the run, and the two `gpt-6.3-astra` seats used up the Codex allowance in about 30 minutes. That, not a technical failure, is why the run stopped in stage 2.
The next version of this factory would run the implementers at medium effort and give the
Coordinator a per-stage token budget alongside the time budget.

## Human input during the judged run

- **15:40 WAT, the dispatch.** One message to the Coordinator naming the specs, paths, harness
  command and a deadline. It chose no design and carried nothing from a later stage.
- **15:47 WAT, a runtime fix, no message.** After the practice run we had added
  `AskUserQuestion` to the Claude seats' disallowed tools, to make the no-questions rule
  mechanical. Band cannot start a Claude Code runtime that denies that tool, so the Coordinator
  never woke. We replaced the disallowed list with `NotebookEdit` and used Band's
  apply-and-restart. The Coordinator then picked up the queued dispatch; no seat had sent
  anything before this.
- **About 16:19 WAT, a second Claude account.** The Claude seats hit the 5-hour limit at
  16:15. We connected another Claude account to the same machine; the seats resumed on their
  own with their history intact. No room message was sent.

Nothing else was sent to the room, and no seat was asked or answered anything.

## Setup (reproduce this factory)

Prerequisites: Band Desktop 0.6.3 signed in, Claude Code and Codex installed and signed in,
Python 3.12+, Docker, and the event harness installed in the kit's `.venv`.

```sh
WS=/absolute/path/to/workspace        # holds the kit checkout and band-work/
M=$WS/mandates
for h in coordinator verifier; do
  band agent create --session $h --name "${(C)h}" --handle $h --cwd $WS \
    --transport claude-code-cli --runtime-model claude-opus-5-5 --runtime-effort high \
    --claude-permission-mode bypassPermissions --claude-context-mode local_config \
    --claude-strict-mcp-config --instructions-file $M/$h.md
done
for h in builder specialist; do
  band agent create --session $h --name "${(C)h}" --handle $h --cwd $WS \
    --transport codex-app-server --runtime-model gpt-6.3-astra --runtime-effort high \
    --runtime-approval never --runtime-sandbox danger-full-access \
    --spawn-arg=-c --spawn-arg=features.apps=false --spawn-arg=-c --spawn-arg=features.plugins=false \
    --instructions-file $M/$h.md
done
for h in coordinator builder specialist verifier; do band agent skills none --as <owner>/$h; done
```

Add `--spawn-arg=-c --spawn-arg=mcp_servers.<name>.enabled=false` for each personal MCP server in
your Codex config. Do not put `AskUserQuestion` in `--claude-disallowed-tool`: Band needs it to
start the runtime. Replace the handles in the mandates' roster table with yours, create one room
with all four seats, and send the Coordinator one dispatch naming the kit folder, the
specifications, the result repository, the checks folder, the harness command and a deadline.

Guardrails outside the mandates:

- `<workspace>/.claude/settings.json`, for the Claude Code seats: effort pinned to `high`,
  auto-memory off, and deny rules that keep file tools out of credential and personal folders
  and block `sudo`, `git push`, `ssh`, `scp` and `security`.
- A `pre-commit` hook in the result repository that rejects any commit touching `stage-*/` or
  `verification/` unless its author is one of the four seat identities, so a seat that forgets
  its identity cannot commit as the human.

## Standing instructions and isolation

- No global `CLAUDE.md` or `AGENTS.md` exists on the host. Band's skill selection is set to none
  for every seat, and the mandates forbid loading skills or writing memory. The session logs show
  no skill was loaded.
- Claude Code seats use the host's Claude setup (`local_config`; `bare` mode needs an API key we
  did not use) with `--strict-mcp-config`, so no personal MCP server loads.
- Codex seats run with `features.apps=false`, `features.plugins=false` and the host's personal MCP
  servers disabled. Codex memories are off on the host; Claude auto-memory is off for the
  workspace.
- The practice run (toy track, about five minutes) used a different room, result repository and
  checks folder. Each new room starts fresh runtime sessions, and the practice sessions are
  excluded from `usage.json`.

## What did not work

- **Codex in a workspace-write sandbox.** Writes were confined to the workspace and Docker worked,
  but Codex makes `.git` read-only in that mode, so the seats could not commit. Band refuses
  runtime arguments that change Codex's sandbox settings, so the Codex seats ran with full access
  and never ask; the dedicated workspace, the commit hook and the mandates were the guardrails.
- **Per-seat MCP inheritance off.** Band 0.6.3 reports that neither runtime supports it, so
  isolation is done with launch flags.
- **Denying `AskUserQuestion`.** See the 15:47 entry above.
- **High effort on every seat.** It produced careful work and burned through provider limits
  before stage 2 could finish.
