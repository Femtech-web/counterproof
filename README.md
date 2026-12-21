# Counterproof

**Track:** Exposure · **Event:** Starfield Labs × BAND · Dark Factory Hackathon 2026
**Team:** Adeyemi Femi (`@bossfemzy10`)

Counterproof is an evidence-gated software factory: four coding-agent seats in one Band
Desktop room that split a written assignment, build it in parallel, and accept nothing until a
seat that did not write the code has reproduced it at the exact commit.

- **Demo video:** YouTube link to be added
- **Presentation:** [`docs/counterproof-presentation.pdf`](docs/counterproof-presentation.pdf)

## Result

**Stages 1 and 2 are complete and verified.**

| Stage | Verified at | Official harness, isolated mode | Verifier's own checks | Ledger | Quarter loss vs starting policy* |
|---|---|---|---|---|---|
| 1 | `ba1b105` | stage 1 passes and is claimed | 33/33 | 51/51 | 0.64× |
| 2 | `b5fd903` | stages 1 and 2 pass (8/8, 12/12), stage 2 claimed | 16/16, plus 33/33 for stage 1 | 26/26 | 0.79× |

\*Two test quarters per stage, the Verifier's own run; the judges' held quarters are not in the kit.

Each stage folder also fails the next stage's suite, as a folder must to claim its own stage. The
band worked in two rooms: room 1 stopped mid-stage 2 when the seats reached their
model-provider usage limits, and stage 2 was finished in room 2. [`FACTORY.md`](FACTORY.md) has
the full account, including every human action.

## How to read this repository

| Path | What it is |
|---|---|
| [`FACTORY.md`](FACTORY.md) | The factory: seats, setup, design choices, what it caught, measured time and spend |
| [`mandates/`](mandates/) | One generic mandate per seat, each naming its harness, model and effort |
| [`room-1.json`](room-1.json) | Room 1 (stage 1 and the start of stage 2), downloaded unchanged (full transcript) |
| [`room-2.json`](room-2.json) | Room 2 (the rest of stage 2), downloaded unchanged (full transcript) |
| [`usage.json`](usage.json) | Tokens per model for the four judged seats in both rooms, from `python -m harness usage` |
| [`stage-1/`](stage-1/) | The stage-1 service: source, `Dockerfile`, `RUN.md` |
| [`stage-2/`](stage-2/) | The stage-2 service, including the operations dashboard |
| [`verification/`](verification/) | The Verifier's requirement ledgers and independently written checks |

Every file under `stage-*/` and `verification/` was committed by a seat in the rooms under its own
Git identity (`Coordinator`, `Builder`, `Specialist` or `Verifier (Counterproof)`). The human wrote
this README, `FACTORY.md` and the mandates, and committed the room files, `usage.json` and the
presentation.

## Run the latest stage

```sh
cd stage-2
docker build -t exposure-s2 . && docker run --name exposure-s2 -e PORT=8080 -p 8080:8080 exposure-s2
curl http://localhost:8080/health
```

Then open `http://localhost:8080/dashboard` and enter the operations token. Each stage's
`RUN.md` has the details; `stage-1/` runs the same way.
