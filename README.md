# Counterproof

**An evidence-gated software factory for Band Desktop.** Four coding agents plan, build and
independently verify a service one stage at a time, and nothing is accepted on its author's word.

**Track:** Exposure · **Event:** Starfield Labs × BAND · Dark Factory Hackathon 2026 ·
**Team:** Adeyemi Femi (`@bossfemzy10`)

[Demo video (4:24)](https://youtu.be/H1eHKu6vpSI) · [Presentation (PDF)](docs/counterproof-presentation.pdf) ·
[Factory design: `FACTORY.md`](FACTORY.md) · [Mandates](mandates/) ·
[Build story: “Nothing ships on its author’s word”](https://stories.femdev.site/stories/counterproof)

---

## Results

| Stage | What it adds | Verified at | Official harness, isolated mode | Verifier's own checks | Ledger | Loss vs starting policy* |
|---|---|---|---|---|---|---|
| **1** | fleet, feed, scans, exposures, daily plan | `ba1b105` | stage 1 claimed | 33/33 | 51/51 | **0.64×** |
| **2** | four version ecosystems, shared slots, freezes, yanks, the dashboard | `b5fd903` | 8/8 · 12/12, stage 2 claimed | 16/16, + 33/33 regression | 26/26 | **0.79×** |
| **3** | release dependencies, reading the past (`as_of`) | `afb8e61` | 8/8 · 12/12 · 6/6, stage 3 claimed | 17/17, + 16/16 and 33/33 regression | 31/32, 1 blocked | **0.51×** |
| **4** | amended and withdrawn advisories, late exploit flags, late scans, reading what was known (`known`), accepted risk, failed upgrades | `8b9a259` | 8/8 · 12/12 · 6/6 · 6/6, stage 4 claimed | 22/22 + 3 probes, + 17/17, 16/16 and 32/32 regression | 41/41 | **0.37×** |

**All four stages are complete.** The one open item is in stage 3: importing a full-volume state
within the 10 s limit could not be confirmed (the Verifier measured 9.50 s at a third of full
volume), so that ledger row is marked blocked, not verified. In stage 4 the Verifier measured an
import of 12,990 events at 7.38 s; full volume was not reproduced there either.

\*Quarter loss against the Verifier's own build of each stage's starting policy, on the kit's own
simulator: two quarters each for stages 1 and 2, six across three profiles for stage 3, eight
across four profiles for stage 4. The judges' held quarters are not in the kit, so these are
directional.

Every folder below stage 4 also fails the next stage's suite, which is what lets it claim its own
stage. All code under `stage-*/` and `verification/` was written and committed by the seats in
the Band rooms, under their own Git identities.

## Why Counterproof

Agent teams fail in a predictable way: the seat that writes the code also reports that it works,
"the tests pass" is read as "the specification is met", and a reviewer checks what the author
says rather than what the specification says. Counterproof is built around three answers:

- **Define "done" before the code exists.** The Verifier turns the specification into a
  requirement ledger while the implementers are still building, so its checks come from the
  spec, not from the implementation.
- **Bind every verdict to one commit.** A verdict names an exact SHA, is reproduced from a fresh
  worktree and a clean container, and goes stale the moment that folder changes.
- **Check with a different mind.** The implementers run on Codex and the reviewers on Claude
  Code, so no model grades its own work. Disagreements are settled with reproducible
  counterexamples, sent straight from the seat that found them to the seat that owns the code.

## How it works

![How Counterproof works](docs/media/how-it-works.png)

1. **Dispatch.** A human sends the Coordinator one message per stage: where the specification
   is, where the code goes, the harness command and a deadline. Nothing else.
2. **Hand over the whole task.** The Coordinator posts the full specification to every seat,
   then gives each one an owned scope, the files it may touch, the interfaces it must honour
   and a time budget.
3. **Build and verify in parallel.** Builder and Specialist implement disjoint scopes and commit
   as they go. Meanwhile the Verifier writes the requirement ledger and its own black-box checks.
4. **Candidate at one SHA.** The Coordinator integrates both scopes and hands the Verifier a
   candidate naming the exact revision.
5. **Reproduce, then decide.** The Verifier checks that revision out in a fresh worktree, builds
   the image, runs the official harness in isolated mode (2 vCPU, 3 GiB, no network) and its own
   checks. A failure goes straight to the owning seat as a counterexample; the repair comes
   straight back.
6. **Freeze and move on.** On VERIFIED the folder is frozen, and only then is the next
   specification opened.

## System design

![Counterproof system design](docs/media/system-design.png)

- **The room is the only channel.** Every handoff is a Band message addressed by `@handle`,
  and the room log is the record of who did what.
- **Code moves only as commits.** Each seat stages its own files by path and commits under its
  own identity. A `pre-commit` hook rejects any commit to a stage folder from any other identity.
- **Verdicts come from clean checkouts.** The Verifier never tests the shared working tree.
- **One harness run at a time.** A lock in the checks folder keeps runs from starving each other,
  and every run writes to a new folder, so failures are kept as evidence.
- **No hidden steering.** The mandates are generic (they name nothing from the challenge), seats
  load no skills and keep no memory, and the only human input in each room is its dispatch.

## The seats

| Seat | Harness · model | Owns |
|---|---|---|
| **Coordinator** | Claude Code · `claude-opus-5-5` | requirements, decomposition, interfaces, integration, timing, stage progression |
| **Builder** | Codex · `gpt-6.3-astra` | the primary implementation scope |
| **Specialist** | Codex · `gpt-6.3-astra` | a second, disjoint scope: planner quality, performance, the dashboard |
| **Verifier** | Claude Code · `claude-opus-5-5` | the requirement ledger, independent checks, verdicts |

Each seat's mandate is in [`mandates/`](mandates/) and starts with the harness, model and
effort it ran at.

## What the factory caught

All of these are visible in the room logs:

- **A scale defect the sample checks never reach.** The Builder's own probe found that importing
  a state with 180,000 open exposures took 23.8 s. It reworked the import path, and the same
  import then took 1.08 s.
- **An over-tight target.** The Coordinator corrected its own 200 ms planning target against the
  specification's 1 s limit, so tuning stopped where the requirement was already met.
- **Bugs in the checker, not the product.** The Verifier's first run of its own suite showed
  31/33; it traced both failures to its checker and fixed them before giving any verdict.
- **A file that was never committed.** The Verifier found that the stage-2 dashboard existed
  only in a working tree, so a clean build failed at every commit. The Specialist committed it
  and the Verifier verified the built image.
- **Ambiguity resolved up front.** Before any code existed, the Verifier published how it would
  read the clauses that are easy to get wrong, and the Coordinator made those readings binding
  on every seat.

- **A concurrency defect the first verdict missed.** In stage 3, while the Verifier was checking
  the first candidate, the Builder's larger load test found 36 of 50 concurrent reads over the 1 s
  limit at that commit. The Verifier then passed the candidate at the smaller volume its own load
  test used. The Coordinator refused to make it final, the Builder sent a REPAIR straight to the
  Verifier, and the Verifier re-verified the new commit from scratch.
- **Blocked, not passed.** When the Verifier could not confirm the full-volume import limit in
  time, it marked that requirement blocked rather than passing it, and the Coordinator recorded it
  as a known limitation.
- **A timeout caught before hand-in.** In stage 4 the Specialist committed a load benchmark
  (300 deployments over 180 days, 300 late scans, then 50 simultaneous reads of past days). Run by
  both implementers, it showed 45 of 50 reads over the 1 s limit, some taking up to 8.8 s. The
  Builder indexed opening days and severity, and at `607882a` no read went over (worst 114 ms in
  the Builder's run, 513 ms in the Verifier's 2-CPU container).
- **Edge cases named before integration.** The Coordinator asked for two cases the specification
  implies but does not spell out: a backdated exploit flag must raise risk on the earlier days it
  covers, and a late scan that moves an exposure's opening day must move its fix-by day too. The
  Builder confirmed both over HTTP and the Specialist confirmed them against an independent oracle.

## Check every claim yourself

From a checkout of the event kit (`starfield-buildathon-2026/`, with its `.venv`):

```sh
# Gates 1, 2 and 4: layout, rooms, mandates, credentials
python -m harness check /path/to/counterproof --track exposure

# Gate 3 and the stage claims: build every folder and run its suites, as judging does
python -m harness run --track exposure --repo /path/to/counterproof --all --mode isolated
```

- **Who wrote what:** `git log --format='%an  %s'` shows every seat's commits. Work item IDs in
  the messages (`S2-B1`, `S4-V1`…) match the handoffs in the room files.
- **What was verified:** `verification/stage-N/LEDGER.md` lists each requirement with its status at
  an exact SHA, next to the Verifier's own checks.
- **What it cost:** `usage.json` holds the token counts per model, from `python -m harness usage`.

## Run it

```sh
cd stage-4
docker build -t exposure . && docker run --name exposure -e PORT=8080 -p 8080:8080 exposure
curl http://localhost:8080/health
```

Then open `http://localhost:8080/dashboard` and enter the operations token. Each stage's
`RUN.md` has the details.

## Repository map

| Path | What it is |
|---|---|
| [`FACTORY.md`](FACTORY.md) | The factory in full: setup, design choices and their costs, failure handling, measured time and spend, every human action |
| [`mandates/`](mandates/) | One generic mandate per seat |
| [`room-1.json`](room-1.json) · [`room-2.json`](room-2.json) · [`room-3.json`](room-3.json) · [`room-4.json`](room-4.json) | The four Band rooms (stage 1 and the start of stage 2; the rest of stage 2; stage 3; stage 4), each downloaded unchanged as a full transcript |
| [`usage.json`](usage.json) | Tokens per model for the judged seats |
| [`stage-1/`](stage-1/) · [`stage-2/`](stage-2/) · [`stage-3/`](stage-3/) · [`stage-4/`](stage-4/) | One complete service per stage, each with its own `Dockerfile`, `RUN.md` and source |
| [`verification/`](verification/) | The Verifier's requirement ledgers and independent checks |
| [`docs/`](docs/) | The presentation and the README diagrams (`docs/diagrams/diagrams.html` is their source) |

## Cost and time

| | Total |
|---|---|
| Delivery time (first to last seat message, summed over the rooms) | 3 h 28 min 37 s |
| Commits by the seats | 60 (Verifier 22, Specialist 19, Builder 15, Coordinator 4) |
| Human messages in the rooms | 4, one dispatch per room |
| `claude-opus-5-5` (Coordinator, Verifier) | 430,567 output tokens · about $31.21 at list price |
| `gpt-6.3-astra` (Builder, Specialist) | 184,315 output tokens · about $42.61 at `gpt-6.2-astra` list price |

Both providers were used through subscriptions; the dollar figures are list-price equivalents.
Per-room figures are in [`FACTORY.md`](FACTORY.md#costs-and-time).

## Notes

- **Four rooms.** The band worked one room per dispatch. The first room stopped mid-stage 2
  when the seats reached their model-provider usage limits; later rooms picked up from the band's
  own commits. Each room's only human message is its dispatch.
- **Human actions outside the rooms** (a runtime restart before any seat had spoken, account
  switches after usage limits, a lower effort setting between rooms, setting aside an
  uncommitted edit before room 4) are all listed in
  [`FACTORY.md`](FACTORY.md#human-input-during-the-judged-run).
- The Claude Code seats added their default `Co-Authored-By: Claude` trailer to their commits,
  which is why GitHub lists Claude as a contributor.

Built with [Band Desktop](https://docs.band.ai/band-desktop), Claude Code, Codex and the
Starfield harness.
