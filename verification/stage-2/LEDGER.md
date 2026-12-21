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
| T1 | Ecosystems | four ecosystems; unknown -> 422; absent = plain | release with `"ecosystem":"npm"`, `5`, `null` -> 422; absent works | OFF+V[eco_basic] | unverified |
| T2 | Ecosystems | package = ecosystem + name; separate releases/advisories | `wren libz` and `crane libz` independent; advisory on one does not expose other | OFF+V[eco_basic] | unverified |
| T3 | Ecosystems | records carry ecosystem (release, advisory, deployment packages, exposure, upgrade) | field present in every record | V[eco_records] | unverified |
| T4 | Ecosystems | deployment packages ordered by ecosystem then name | scan with mixed ecosystems | V[eco_records] | unverified |
| T5 | Ecosystems | GET /exposures `ecosystem` filter; other value 422; combines with paging | | V[eco_filter] | unverified |
| T6 | Versions | per-ecosystem grammar; >64 chars 422; range bounds in advisory ecosystem | invalid lists per ecosystem; 65-char crane | V[grammar] | unverified |
| T7 | wren order | semver-like precedence, build ignored | range/plan ordering cases | OFF+V[order_wren] | unverified |
| T8 | heron order | epoch, zero-padded release, dev<a<b<rc<none<post | | OFF+V[order_heron] | unverified |
| T9 | crane order | epoch, upstream, revision; ~ < end < letters < . < + | | OFF+V[order_crane] | unverified |
| T10 | Versions | same version written differently: one release; records keep text | `1.0`/`1.0.0` heron, `1.0.0+a`/`1.0.0+b` wren | OFF+V[same_version] | unverified |
| T11 | Plans | non-plain upgrades to same version share a slot; plain each own | 3 deps heron libz -> one slot | OFF+V[slots] | unverified |
| T12 | Plans | rule 3/4 count slots | slot-model invariant over random scenarios | V[slots]+W | unverified |
| T13 | Yanks | POST /yanks feed; 200 echo as released; unknown_release; already_yanked; idempotency | | OFF+V[yanks] | unverified |
| T14 | Yanks | plans never upgrade to yanked release; scan may report yanked | | OFF+V[yanks]+W | unverified |
| T15 | Freezes | POST /freezes team(own)/ops, 201 echo; validation from>=day, until>=from; 404 other team | | OFF+V[freezes] | unverified |
| T16 | Freezes | frozen day -> no upgrade of deployment; rule 4 not broken by frozen | | V[freezes]+W | unverified |
| T23 | §9/§12 + stage 2 | yanks, freezes, ecosystems and their replays survive kill -9 | kill/start container, compare state, replay keys, effects persist | V[restart_s2] | unverified |
| T24 | Starting policy / rule 3 | exposure with only yanked closers passed over; walk continues; upgrade names release as released | wren a (closer yanked) + wren b | V[policy_pass_over] | unverified |
| T17 | Upgrades | import accepts stage-1 export; all plain; continues; completed responses replayed | export from stage-1 image, import into stage-2, replay + continue | V[upgrade_import] | unverified |
| T18 | Dashboard | GET /dashboard no token, no external hosts, testids | HTML fetch; grep for http(s):// external refs; testids present | OFF+V[dashboard_static] | unverified |
| T19 | Dashboard | open/refresh/error/select behaviour; first 50 rows; state text | browser (official harness) | OFF | unverified |
| T20 | §14 st2 | loss lower than stage-2 starting policy | world_2 quarters | W | unverified |
| T21 | §2 | builds/runs from stage-2 Dockerfile, RUN.md | | V[build] | unverified |
| S2-REG | §1–§14 | every stage-1 requirement still holds (plain) | check_s1.py --strip-plain | REG | unverified |
| T22 | Official | shipped stage-2 harness + stage-1 regression; isolated final | harness --stage 2 | OFF | unverified |

Pre-candidate note (21:40 WAT): main 89305be does not build from its own folder (stage-2/dashboard.html untracked; Dockerfile COPYs it). With that file added in a scratch copy outside the repo: check_s2 14/14, check_s1 --strip-plain 33/33. These runs count for no row.
