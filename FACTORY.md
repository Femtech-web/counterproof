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
| Builder | `@bossfemzy10/builder` | Codex | `gpt-6.3-astra` | high in room 1, medium in room 2 | the primary implementation scope |
| Specialist | `@bossfemzy10/specialist` | Codex | `gpt-6.3-astra` | high in room 1, medium in room 2 | a second, disjoint scope: measured objectives, performance, UI, persistence |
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

What it caught, all visible in the room files:

- **A scale problem the sample checks never exercise.** The Builder's own probe found that
  importing a state with 180,000 open exposures took 23.8 s. It reworked the import path, and at
  `ba1b105` the same import took 1.08 s.
- **An over-tight internal target.** The Coordinator had asked the Specialist for 200 ms plans,
  then corrected itself against the specification's 1 s limit, so tuning stopped where the
  requirement was already met.
- **Bugs in the checker, not the product.** The Verifier's first run of its own suite showed
  31/33; it traced both failures to its checker, fixed them in `2fec0fd` and reran 33/33 before
  giving any verdict.
- **An uncommitted dependency in stage 2.** In room 1 the Verifier found that
  `stage-2/dashboard.html` was never committed, so the stage-2 Dockerfile could not build at any
  commit, and it issued no stage-2 verdict. In room 2 the Specialist committed the dashboard
  (`1da8758`) and the Verifier verified the built image, not the working tree.
- **Ambiguity resolved before coding.** The Verifier published how it would read five
  easy-to-misread clauses before any candidate existed; the Coordinator made those readings
  binding on every seat.

No REJECT was issued in either room. Every candidate the Coordinator sent to the Verifier passed
at its exact SHA, and the defects above were caught and fixed by their owners before a candidate
was cut. The mandates value that equally: a rejection only counts when it changes the work.

## Result

| Stage | Outcome |
|---|---|
| 1 | **Complete and verified at `ba1b105`.** Official harness, isolated mode: stage 1 passes and is claimed, and the stage-2 overshoot probe fails as it should. Verifier's own checks: 33/33. Ledger: 51/51 rows verified at `ba1b105`. Quarter loss against the specification's starting policy on two test quarters (the Verifier's own run): 2,098,996 vs 3,285,463, 0.64×. |
| 2 | **Complete and verified at `b5fd903`** (`stage-2/` is identical at the final commit). Official harness, isolated mode: stage 1 8/8 and stage 2 12/12, stage 2 claimed, and the stage-3 overshoot probe fails as it should. Verifier's own checks: 16/16 for stage 2 (including a kill -9 restart and importing a real stage-1 export) and 33/33 for stage 1 against the stage-2 image. Ledger: 26/26 rows verified. Quarter loss on two stage-2 test quarters: 2,717,931 vs 3,440,014, 0.79×. |
| 3, 4 | Not started. |

Stage 1 commits: 16 (Builder 5, Specialist 5, Verifier 5, Coordinator 1), from 15:48 to the
VERIFIED commit at 16:13 WAT, all in room 1. Stage 2 commits: 16. In room 1, 8 (Builder 3,
Specialist 2, Verifier 2, Coordinator 1): the API, ecosystems, shared slots, freezes, yanks, the
stage-1 import, and the Verifier's ledger and checks. In room 2, 8 (Specialist 2, Verifier 6): the
dashboard, the planner benchmark, more independent checks and the verdicts. `stage-1/` has not
changed since `ba1b105`.

### Two rooms

The band worked stage 1 and the first part of stage 2 in room 1 (`room-1.json`), which stopped
when the seats reached their provider usage limits. Stage 2 was finished in room 2
(`room-2.json`) from a second dispatch, with the same seats, mandates and repository.

## Costs and time

Measured with `python -m harness usage` over the four judged seats (practice sessions and the
setup assistant's session excluded):

| Model | Seats | Input | Cache write | Cache read | Output | Spend |
|---|---|---|---|---|---|---|
| `claude-opus-5-5` | Coordinator, Verifier | 630 | 1,154,983 | 30,385,793 | 203,353 | $15.92 at the harness price table |
| `gpt-6.3-astra` | Builder, Specialist | 470,553 | 0 | 30,640,690 | 94,061 | not in the harness price table; about $19.78 at `gpt-6.2-astra` list prices |

Both rooms, eight seat sessions. Both providers were used through subscriptions, not
pay-per-token APIs, so the dollar figures are list-price equivalents. Room 2 used about a third
of the total: 65,276 Claude and 20,895 Codex output tokens.

**Delivery time** (first to last seat message, added across the rooms): 51 minutes 41 seconds.

| Room | First → last seat message (WAT) | Duration | Seat messages | Human messages |
|---|---|---|---|---|
| 1 | 15:48:48 → 16:24:13 | 35 min 25 s | 57 (Coordinator 22, Builder 14, Specialist 14, Verifier 6) | 1, the dispatch |
| 2 | 21:36:30 → 21:52:46 | 16 min 16 s | 33 (Coordinator 15, Specialist 7, Verifier 6, Builder 4) | 1, the dispatch |

In room 1 every pair of seats addressed each other by handle in both directions; in room 2,
five of the six pairs did.

**What it cost in limits.** At high effort, the two Opus seats used up a Claude 5-hour usage
window (shared with the setup assistant's own session on the same account) in about 30 minutes,
and the two `gpt-6.3-astra` seats used up the Codex allowance in about 30 minutes. That, not a
technical failure, is why room 1 stopped in stage 2. For room 2 the implementers ran at medium
effort and the stage finished in 16 minutes with limits to spare. The next version of this factory
would give the Coordinator a per-stage token budget alongside the time budget.

## Human input during the judged run

Room 1:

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
- **16:20 WAT, the run stopped.** The Codex seats reached their usage limit mid-stage 2; the room
  went idle at 16:26 without a final report. Nothing was sent to it afterwards.

Between the rooms, with no seat running: the implementers' effort was lowered to medium (their
mandates were updated to say so) and Claude's co-author commit trailer was switched off.

Room 2:

- **21:35 WAT, a second dispatch, in a new room.** It told the Coordinator that the previous room
  had verified stage 1 and stopped mid-stage 2 on provider limits, named `stage-2/` as the band's
  work to finish, gave the stage-2 spec path, the paths, the harness command and a deadline, and
  forbade opening stage 3 or 4. It chose no design and pointed at no defect. Stage 2 was already
  covered by the first dispatch, so this is a second dispatch for that stage; we report it as such.

Nothing else was sent to either room, and no seat was asked or answered anything.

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

For the cheaper setting we used in room 2, run
`band runtime settings --as <owner>/builder --effort medium` (and the same for the Specialist).
Add `--spawn-arg=-c --spawn-arg=mcp_servers.<name>.enabled=false` for each personal MCP server in
your Codex config. Do not put `AskUserQuestion` in `--claude-disallowed-tool`: Band needs it to
start the runtime. Replace the handles in the mandates' roster table with yours, create one room
with all four seats, and send the Coordinator one dispatch naming the kit folder, the
specifications, the result repository, the checks folder, the harness command and a deadline.

Guardrails outside the mandates:

- `<workspace>/.claude/settings.json`, for the Claude Code seats: effort pinned to `high`,
  auto-memory off, the co-author commit trailer off (from room 2), and deny rules that keep file tools out of credential and personal folders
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
