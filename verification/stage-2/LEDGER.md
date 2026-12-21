# Stage 2 requirement ledger (Verifier)

Spec: `challenges/exposure/spec/stage-2.md` (stage-1 requirements continue; see stage-1 ledger R1–R51, which become
regression rows S2-REG here). Checks: `OFF` = shipped `stage_2/test_sample.py`; `V` = `verification/stage-2/check_s2.py`
check id; `W` = `verification/stage-1/play_world.py --stage 2` (kit world_2 simulator + §14/stage-2 baseline);
`REG` = `verification/stage-1/check_s1.py --strip-plain` against the stage-2 service.

Interpretations (Verifier):
- J1 A scan/release/advisory/yank without `ecosystem` is `plain`; an explicit `"ecosystem": "plain"` is the same package.
  Records always carry `ecosystem`, including `plain`.
- J2 "Same version": a release whose version is the same version (by order) as an existing release is
  `409 already_released`; a scan naming a differently written same version of a release is a known release and the
  deployment record keeps the scan's text.
- J3 Yank names a released version by order; the answer echoes the release's original text.
- J4 Freezes: `from >= day`, `until >= from`, both non-negative ints; a freeze is stored even if `from` is in the future;
  team may freeze only own deployments (other team's -> 404); scanner/feed -> 403.
- J5 Slot cost: plain upgrades cost 1 each; non-plain upgrades cost 1 per distinct (ecosystem, package, same version).

| # | Ref | Requirement (short quote) | Acceptance scenario | Check | Status |
|---|---|---|---|---|---|
| T1 | Ecosystems | four ecosystems; unknown -> 422; absent = plain | release with `"ecosystem":"npm"`, `5`, `null` -> 422; absent works | OFF+V[eco_basic] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T2 | Ecosystems | package = ecosystem + name; separate releases/advisories | `wren libz` and `crane libz` independent; advisory on one does not expose other | OFF+V[eco_basic] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T3 | Ecosystems | records carry ecosystem (release, advisory, deployment packages, exposure, upgrade) | field present in every record | V[eco_records] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T4 | Ecosystems | deployment packages ordered by ecosystem then name | scan with mixed ecosystems | V[eco_records] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T5 | Ecosystems | GET /exposures `ecosystem` filter; other value 422; combines with paging | | V[eco_filter] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T6 | Versions | per-ecosystem grammar; >64 chars 422; range bounds in advisory ecosystem | invalid lists per ecosystem; 65-char crane | V[grammar] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T7 | wren order | semver-like precedence, build ignored | range/plan ordering cases | OFF+V[order_wren] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T8 | heron order | epoch, zero-padded release, dev<a<b<rc<none<post | | OFF+V[order_heron] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T9 | crane order | epoch, upstream, revision; ~ < end < letters < . < + | | OFF+V[order_crane] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T10 | Versions | same version written differently: one release; records keep text | `1.0`/`1.0.0` heron, `1.0.0+a`/`1.0.0+b` wren | OFF+V[same_version] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T11 | Plans | non-plain upgrades to same version share a slot; plain each own | 3 deps heron libz -> one slot | OFF+V[slots] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T12 | Plans | rule 3/4 count slots | slot-model invariant over random scenarios | V[slots]+W | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T13 | Yanks | POST /yanks feed; 200 echo as released; unknown_release; already_yanked; idempotency | | OFF+V[yanks] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T14 | Yanks | plans never upgrade to yanked release; scan may report yanked | | OFF+V[yanks]+W | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T15 | Freezes | POST /freezes team(own)/ops, 201 echo; validation from>=day, until>=from; 404 other team | | OFF+V[freezes] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T16 | Freezes | frozen day -> no upgrade of deployment; rule 4 not broken by frozen | | V[freezes]+W | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T23 | §9/§12 + stage 2 | yanks, freezes, ecosystems and their replays survive kill -9 | kill/start container, compare state, replay keys, effects persist | V[restart_s2] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T25 | §12 for yanks/freezes; range bounds per ecosystem | same key+body replays incl. refusals; different body/path 409 idempotency_key_reuse; replay before stale_time; key 1..200; invalid crane/wren/heron bounds 422; numeric wren pre-release id newer than alphanumeric; plan upgrade closes | V[retry_rules_s2,crane_bounds_and_oldest] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T24 | Starting policy / rule 3 | exposure with only yanked closers passed over; walk continues; upgrade names release as released | wren a (closer yanked) + wren b | V[policy_pass_over] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T17 | Upgrades | import accepts stage-1 export; all plain; continues; completed responses replayed | export from stage-1 image, import into stage-2, replay + continue | V[upgrade_import] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T18 | Dashboard | GET /dashboard no token, no external hosts, testids | HTML fetch; grep for http(s):// external refs; testids present | OFF+V[dashboard_static] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T19 | Dashboard | open/refresh/error/select behaviour; first 50 rows; state text | browser (official harness) | OFF | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T20 | §14 st2 | loss lower than stage-2 starting policy | world_2 quarters | W | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T21 | §2 | builds/runs from stage-2 Dockerfile, RUN.md | | V[build] | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| S2-REG | §1–§14 | every stage-1 requirement still holds (plain) | check_s1.py --strip-plain | REG | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |
| T22 | Official | shipped stage-2 harness + stage-1 regression; isolated final | harness --stage 2 | OFF | verified at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c |

Pre-candidate note (21:40 WAT): main 89305be does not build from its own folder (stage-2/dashboard.html untracked; Dockerfile COPYs it). With that file added in a scratch copy outside the repo: check_s2 14/14, check_s1 --strip-plain 33/33. These runs count for no row.

## Verification of S2-I1 at 1da8758811c2688f46d9114337e7d42d603e6f85 (21:43–21:50 WAT)

Fresh worktree `/Users/mac/band-factory/band-work/verify/1da8758`. Image built from its `stage-2/` with `docker build -t s2v-1da8758 .`, run as `docker run -d --name s2v-1da8758 -e PORT=8080 -p 18092:8080 s2v-1da8758` (RUN.md).

| Run | Command | Result | Evidence |
|---|---|---|---|
| Official, isolated | `.venv/bin/python -m harness run --track exposure --repo verify/1da8758 --stage 2 --mode isolated --out checks/s2-verifier-01` (band lock) | exit 0; stage 1 pass 8/8, stage 2 pass 12/12; claimed_stage 2; mode isolated; revision 1da8758 (stage-3 overshoot probe: summary line only, fail) | checks/s2-verifier-01/report.json |
| Own stage-2 | `check_s2.py --base :18092 --s1-base :18083 (stage-1 ba1b105 image) --container s2v-1da8758` | 16 passed, 0 failed, 0 soft | checks/s2-verifier-own-1da8758.log |
| Regression | `check_s1.py --base :18092 --strip-plain --container s2v-1da8758` | 33 passed, 0 failed, 0 soft | checks/s2-verifier-reg-1da8758.log |
| World / baseline | `play_world.py --stage 2 --seeds 31,59 --size small` | seed 31 ratio 0.6766, seed 59 ratio 0.8708; total 2717931 vs baseline 3440014, BETTER | checks/s2-verifier-world-1da8758.log |

Interpretation note: §14 "oldest closing version" describes the starting policy only ("a starting point, not a requirement"); the service may pick any closing released version. T20 measures the loss against that policy.

Later stage-2 change: b5fd903 (S2-S3) changes only `stage-2/bench/compare.py`, which the Dockerfile does not COPY. Rows stay pinned to 1da8758 until re-checked at the integrated SHA.

## Re-check at integrated 0f10ae1e210b9f2d4dd01ad847ee2059a1cfc7ad (21:50 WAT)

`git diff 1da8758 0f10ae1 -- stage-1 stage-2` = only `stage-2/bench/compare.py`. Fresh worktree `verify/0f10ae1`: `docker build` of `stage-2/` gives image `sha256:af9f07efb26b…`, identical to the 1da8758 image my own checks ran against, so the service is byte-identical. Official harness `--mode isolated --out checks/s2-verifier-02` (band lock): exit 0, stage 1 8/8, stage 2 12/12, claimed_stage 2, revision 0f10ae1. All rows above hold for the stage-2 service at 0f10ae1e210b9f2d4dd01ad847ee2059a1cfc7ad.

## Final: CANDIDATE S2-I2 at b5fd9031d6e15c39f81ba0bd2b3f5fb71a9c2a1c (20:52 UTC)

Pinned candidate S2-I2 = b5fd903 (supersedes S2-I1 = 1da8758). `git diff 1da8758 b5fd903 -- stage-1 stage-2` = only `stage-2/bench/compare.py` (not in the Dockerfile COPY list); `git diff b5fd903 0f10ae1 -- stage-1 stage-2` is empty. Fresh worktree `verify/b5fd903`, `docker build` of `stage-2/` gives image `sha256:af9f07efb26b0b2910d8b1e43a9f58d5bdfee79370c88844fe4287019dcb9a8d`, byte-identical to the 1da8758 image my own suites ran on (16/16, 33/33, world_2 seeds 31/59 BETTER). Official harness `--mode isolated --out checks/s2-verifier-03` (band lock): exit 0, stage 1 8/8, stage 2 12/12, claimed_stage 2, revision b5fd903, state completed. Rows above are therefore "verified at b5fd903".
