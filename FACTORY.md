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
| Builder | `@bossfemzy10/builder` | Codex | `gpt-6.3-astra` | high in room 1, medium in rooms 2 to 4 | the primary implementation scope |
| Specialist | `@bossfemzy10/specialist` | Codex | `gpt-6.3-astra` | high in room 1, medium in rooms 2 to 4 | a second, disjoint scope: measured objectives, performance, UI, persistence |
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
  binding on every seat. In stage 4 it did the same with eleven readings (K2–K12): the
  Coordinator checked them against the specification text, gave the implementers ten minutes to
  dispute any of them with a quotation, and then made them the band's.
- **A timeout caught before hand-in (stage 4).** The Specialist committed a load benchmark
  (`stage-4/bench/late_volume.py`: 300 deployments over 180 days, 300 late scans, then 50
  simultaneous reads of past days). The Builder ran it at `5f06ab8` and the Specialist at
  `79700bd`; both found 45 of 50 reads over the 1 s limit, some taking up to 8.8 s. The Builder
  indexed opening days and severity in `607882a`: no read went over in either seat's rerun, and
  the Verifier later measured a worst of 513 ms in a 2-CPU, 3 GiB container.
- **Edge cases named before integration (stage 4).** The Coordinator asked for two cases the
  specification implies but does not spell out: an exploit flag dated back with `since` must raise
  risk on the earlier days it covers, and a late scan that moves an exposure's opening day must
  move its fix-by and overdue days too. The Builder confirmed both over HTTP and the Specialist
  against its independent oracle (14/14, then 286/286 across all four version ecosystems).

No message used the REJECT header in any room. In stages 1 and 2 the defects above were caught and
fixed by their owners before a candidate was cut. In stage 3 it went the other way: the Verifier
passed the first candidate (`45328fa`) at the volume its own load test used, but the Builder's
larger load test found 36 of 50 concurrent reads over the 1 s limit at that same commit. The
Coordinator refused to make `45328fa` final, the Builder sent a REPAIR (`afb8e61`) straight to the
Verifier, and the Verifier re-verified the new commit from scratch. In stage 4 the timeout was
caught and fixed before any candidate, and the Verifier found no defect in the candidate it was
given. The mandates count a defect caught by any seat the same way: what matters is that it
changed the work.

## Result

| Stage | Outcome |
|---|---|
| 1 | **Complete and verified at `ba1b105`.** Official harness, isolated mode: stage 1 passes and is claimed, and the stage-2 overshoot probe fails as it should. Verifier's own checks: 33/33. Ledger: 51/51 rows verified at `ba1b105`. Quarter loss against the specification's starting policy on two test quarters (the Verifier's own run): 2,098,996 vs 3,285,463, 0.64×. |
| 2 | **Complete and verified at `b5fd903`** (`stage-2/` is identical at the final commit). Official harness, isolated mode: stage 1 8/8 and stage 2 12/12, stage 2 claimed, and the stage-3 overshoot probe fails as it should. Verifier's own checks: 16/16 for stage 2 (including a kill -9 restart and importing a real stage-1 export) and 33/33 for stage 1 against the stage-2 image. Ledger: 26/26 rows verified. Quarter loss on two stage-2 test quarters: 2,717,931 vs 3,440,014, 0.79×. |
| 3 | **Complete and verified at `afb8e61`.** Official harness, isolated mode: stages 1, 2 and 3 pass (8/8, 12/12, 6/6), stage 3 claimed, and the stage-4 overshoot probe fails as it should. Verifier's own checks: 17/17 for stage 3, plus 16/16 and 33/33 regression checks for stages 2 and 1, and a 50-request concurrency test with every read under 1 s. Ledger: 31 of 32 rows verified at `afb8e61`; one row, importing a full-volume state within 10 s, is **blocked**, not verified (below). Quarter loss on six stage-3 test quarters across all three profiles (measured at `45328fa`; `afb8e61` changed only how reads are served): 13,934,478 vs 27,151,247, 0.51×. |
| 4 | **Complete and verified at `8b9a259`.** Official harness, isolated mode: stages 1, 2, 3 and 4 pass (8/8, 12/12, 6/6, 6/6), stage 4 claimed. Verifier's own checks: 22/22 for stage 4 (including kill -9 and export/import across every combination of `as_of` and `known`), 3/3 probes, and 17/17, 16/16 and 32/32 regression checks for stages 3, 2 and 1. Load: 8 routes × 50 concurrent reads of past days in a 2-CPU, 3 GiB container, all answered, worst 513 ms; a 180-day quarter with no request over 1 s. Ledger: 41/41 rows verified at `8b9a259`, none blocked. Quarter loss on eight stage-4 test quarters (two seeds × four profiles, against the Verifier's own build of the starting policy): 25,534,743 vs 69,790,538, 0.37×. |

**Known limitation (stage 3).** The specification allows 10 s for an import. The Verifier's own
import at about a third of full volume took 9.50 s, and the Builder measured 41.3 s at its largest
volume, so the Verifier marked that ledger row blocked rather than verified, and the Coordinator
recorded it as a known limitation. The Builder was out of model credit before it could attempt
the repair. `stage-3/` stays as verified; stage 4 builds on it in its own folder.

**Limits of the stage-4 evidence.** The Verifier timed an import of 12,990 events at 7.38 s
against the 10 s limit; the full 54,000-scan volume was not reproduced. Its starting-policy
baseline is its own implementation, and latency was measured on this machine. For scans, the
14-day late window replaces stage 1's stale-time rule (reading K12), as the stage-4 specification
says.

Stage 1 commits: 16 (Builder 5, Specialist 5, Verifier 5, Coordinator 1), from 15:48 to the
VERIFIED commit at 16:13 WAT, all in room 1. Stage 2 commits: 16. In room 1, 8 (Builder 3,
Specialist 2, Verifier 2, Coordinator 1): the API, ecosystems, shared slots, freezes, yanks, the
stage-1 import, and the Verifier's ledger and checks. In room 2, 8 (Specialist 2, Verifier 6): the
dashboard, the planner benchmark, more independent checks and the verdicts. Stage 3 commits: 15
(Builder 4, Specialist 5, Verifier 5, Coordinator 1), all in room 3. Stage 4 commits: 13
(Specialist 5, Verifier 4, Builder 3, Coordinator 1), all in room 4. In total the four seats made
60 commits: Verifier 22, Specialist 19, Builder 15, Coordinator 4. No folder changed after the next
stage opened: `stage-1/` is unchanged since `ba1b105`, `stage-2/` since `b5fd903`, `stage-3/` since
`afb8e61` and `stage-4/` since `8b9a259`.

### Four rooms

The band worked stage 1 and the first part of stage 2 in room 1 (`room-1.json`), which stopped
when the seats reached their provider usage limits. Stage 2 was finished in room 2
(`room-2.json`), stage 3 built in room 3 (`room-3.json`) and stage 4 in room 4 (`room-4.json`),
each from its own dispatch, with the same seats, mandates and repository.

Room 4 ran start to finish in one sitting: the specification posted in two parts, three
assignments in parallel, the Verifier's ledger before any candidate, the timeout found and fixed,
one integrated candidate at `8b9a259`, VERIFIED at 01:44, then STAGE_COMPLETE and a final report
to the human at 01:45 WAT.

In room 3 the factory ran a full repair cycle: the Builder's own load test found that 36 of 50
concurrent reads at the first candidate (`45328fa`) took longer than the 1 s limit, the
Coordinator made it a must-fix, the Builder sent a REPAIR (`afb8e61`) straight to the Verifier,
and the Verifier re-verified the new commit from a fresh worktree.

## Costs and time

Measured with `python -m harness usage` over the four judged seats in all four rooms (practice
sessions and the setup assistant's session excluded):

| Model | Seats | Input | Cache write | Cache read | Output | Spend |
|---|---|---|---|---|---|---|
| `claude-opus-5-5` | Coordinator, Verifier | 1,268 | 1,850,344 | 66,711,229 | 430,567 | $31.21 at the harness price table |
| `gpt-6.3-astra` | Builder, Specialist | 1,098,909 | 0 | 66,117,216 | 184,315 | not in the harness price table; about $42.61 at `gpt-6.2-astra` list prices |

Sixteen seat sessions, about $73.82 in all. Both providers were used through subscriptions, not
pay-per-token APIs, so the dollar figures are list-price equivalents. Output tokens per room:
room 1, 138,077 Claude and 73,166 Codex; room 2, 65,276 and 20,895; room 3, 103,133 and 49,164;
room 4, 124,081 and 41,090. Stage 4 alone cost about $19.44 ($8.29 Claude, $11.15 Codex).

**Delivery time** (first to last seat message, added across the rooms): 3 hours 28 minutes 37 seconds.

| Room | First → last seat message (WAT) | Duration | Seat messages | Human messages |
|---|---|---|---|---|
| 1 | 15:48:48 → 16:24:13 | 35 min 25 s | 57 (Coordinator 22, Builder 14, Specialist 14, Verifier 6) | 1, the dispatch |
| 2 | 21:36:30 → 21:52:46 | 16 min 16 s | 33 (Coordinator 15, Specialist 7, Verifier 6, Builder 4) | 1, the dispatch |
| 3 | 22:07:54 → 23:31:00 | 1 h 23 min 6 s | 30 (Coordinator 14, Builder 7, Specialist 7, Verifier 2) | 1, the dispatch |
| 4 | 00:31:16 → 01:45:06 | 1 h 13 min 50 s | 33 (Coordinator 14, Builder 9, Specialist 6, Verifier 4) | 1, the dispatch |

In rooms 1, 3 and 4 every pair of seats addressed each other by handle in both directions; in
room 2, five of the six pairs did. Most of room 3's time went to the Verifier's two full
verifications, and most of room 4's to its one (each with the isolated harness, its own suite,
regression suites, simulator runs and, in room 4, a 180-day quarter in a 2-CPU container).

**What it cost in limits.** At high effort, the two Opus seats used up a Claude 5-hour usage
window (shared with the setup assistant's own session on the same account) in about 30 minutes,
and the two `gpt-6.3-astra` seats used up the Codex allowance in about 30 minutes. That, not a
technical failure, is why room 1 stopped in stage 2. For rooms 2 to 4 the implementers ran at
medium effort. In room 3 the Codex seats reached their limit again at 22:33, after the repair; the
Claude seats finished the verification. Room 4 started after the Codex allowance had reset and
reached its final report without hitting a limit. The next version of this factory would give the
Coordinator a per-stage token budget alongside the time budget.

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

Between rooms 1 and 2, with no seat running: the implementers' effort was lowered to medium (their
mandates were updated to say so) and Claude's co-author commit trailer was switched off.

Room 2:

- **21:35 WAT, a second dispatch, in a new room.** It told the Coordinator that the previous room
  had verified stage 1 and stopped mid-stage 2 on provider limits, named `stage-2/` as the band's
  work to finish, gave the stage-2 spec path, the paths, the harness command and a deadline, and
  forbade opening stage 3 or 4. It chose no design and pointed at no defect. Stage 2 was already
  covered by the first dispatch, so this is a second dispatch for that stage; we report it as such.

Between rooms 2 and 3, with no seat running: the machine's Claude login was switched to an
account with unused capacity.

Room 3:

- **22:06 WAT, a third dispatch, in a new room.** It gave the stage-3 spec path, said that stages 1
  and 2 were verified and final, asked for `stage-2/` to be copied to `stage-3/` and widened,
  forbade opening stage 4, and set a deadline. It chose no design.
- **22:33 WAT, the Codex seats reached their usage limit** after the Builder's repair. Nothing was
  done about it; the Claude seats finished verifying and the room went idle at 23:31. The
  Coordinator had said it would post STAGE_COMPLETE once a repair window closed; with no seat left
  to wake it, that message was never sent. The VERIFIED verdict and its acceptance are in the room.

Between rooms 3 and 4, with no seat running:

- After stage 3 was frozen, the Builder had left an uncommitted change to `stage-3/fleet.py` in
  the shared working tree. We set it aside with `git stash` (not committed, not applied), so the
  working tree matched the verified `afb8e61` when room 4 copied `stage-3/` forward.
- The implementers' mandates were updated to say their medium effort also applies to room 4
  (`42270b3`).
- We waited for the Codex allowance to reset (at 00:24 WAT).

Room 4:

- **00:30 WAT, a fourth dispatch, in a new room.** It said stages 1 to 3 were verified and final
  at `ba1b105`, `b5fd903` and `afb8e61`, asked for the committed `stage-3/` to be copied to
  `stage-4/` and widened, gave the stage-4 spec path, the paths, the harness command and a
  deadline (final report by 03:30 WAT). It chose no design. The room reached STAGE_COMPLETE at
  01:44 and the Coordinator's final report at 01:45 WAT, with nothing else sent to it.

Nothing else was sent to any room, and no seat was asked or answered anything.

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

For the cheaper setting we used in rooms 2 to 4, run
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
