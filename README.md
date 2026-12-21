# Counterproof

**Track:** Exposure · **Event:** Starfield Labs × BAND · Dark Factory Hackathon 2026
**Team:** Adeyemi Femi (`@bossfemzy10`)

Counterproof is an evidence-gated software factory: four coding-agent seats in one Band
Desktop room that split a written assignment, build it in parallel, and accept nothing until a
seat that did not write the code has reproduced it at the exact commit.

- **Demo video:** YouTube link to be added
- **Presentation:** [`docs/counterproof-presentation.pdf`](docs/counterproof-presentation.pdf)

## Result

**Stage 1 is complete and verified at `ba1b105`.** The official harness in isolated mode passes
stage 1 and claims it, and the stage-2 overshoot probe fails as it should. The Verifier's own
33 black-box checks pass, and all 51 rows of its requirement ledger are verified at that commit.
On two test quarters the service's loss was 0.64× the specification's starting policy (the
Verifier's own run; the judges' held quarters are not in the kit).

Stage 2 was mid-build when the seats reached their model-provider usage limits. `stage-2/` is
left exactly as the band committed it and is not claimed. [`FACTORY.md`](FACTORY.md) has the full
account, including every human action during the run.

## How to read this repository

| Path | What it is |
|---|---|
| [`FACTORY.md`](FACTORY.md) | The factory: seats, setup, design choices, what it caught, measured time and spend |
| [`mandates/`](mandates/) | One generic mandate per seat, each naming its harness, model and effort |
| [`room.json`](room.json) | The judged run's Band room, downloaded unchanged (full transcript) |
| [`usage.json`](usage.json) | Tokens per model for the four judged seats, from `python -m harness usage` |
| [`stage-1/`](stage-1/) | The verified service: source, `Dockerfile`, `RUN.md` |
| [`verification/`](verification/) | The Verifier's requirement ledgers and independently written checks |
| `stage-2/` | Partial work, not claimed |

Every file under `stage-*/` and `verification/` was committed by a seat in the room under its own
Git identity (`Coordinator`, `Builder`, `Specialist` or `Verifier (Counterproof)`). The human wrote
this README, `FACTORY.md` and the mandates, and committed `room.json`, `usage.json` and the
presentation.

## Run stage 1

```sh
cd stage-1
docker build -t exposure-s1 . && docker run --name exposure-s1 -e PORT=8080 -p 8080:8080 exposure-s1
curl http://localhost:8080/health
```

See [`stage-1/RUN.md`](stage-1/RUN.md) for storage and restart details.
