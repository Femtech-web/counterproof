# Stage 1 requirement ledger (Verifier)

Spec: `challenges/exposure/spec/stage-1.md` (as relayed by the Coordinator in S1 [1/4]..[4/4]).
Checks: `OFF` = a supplied official sample check touches it (`stage_1/test_sample.py`);
`V` = Verifier-authored check in `verification/stage-1/check_s1.py` (check id in brackets).
Status values: `verified at <sha>`, `failed at <sha>`, `unverified`, `blocked (<reason>)`.

Interpretations recorded by the Verifier:
- I1 §5 POST /tokens: body is `day`, `token`, and exactly one of `role` (value `"feed"` or `"scanner"`) or `team_id`. Both / neither / other role value / extra key -> 422.
- I2 §9: a scan that changes the version of a package while staying inside the same advisory's range keeps the exposure open with the same `opened_day`/`fix_by`; `version` shows the new version.
- I3 §9: an exposure that opens because an advisory is published over a running version has `opened_day` = the publication request's `day`.
- I4 §3: stale check applies to `/_test/` endpoints? No: they carry no `day`; reset sets highest day to 0.
- I5 §4 order: auth(401) -> role(403) -> path ids(404) -> body(422) -> idempotency reuse(409) -> stale_time(409) -> state (409/404 for body-referenced unknown team, etc).

| # | Ref | Requirement (short quote) | Acceptance scenario | Check | Status |
|---|---|---|---|---|---|
| R1 | §2 | builds from own Dockerfile, RUN.md command, no manual setup | `docker build` of `stage-1/` from clean worktree; run with `-e PORT` + `-p`; `/health` 200 within 60 s | V[build] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R2 | §2 | no outbound network at runtime | run container with `--network none`-equivalent (harness); service starts | OFF(harness) | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R3 | §2 | state survives kill (no graceful shutdown); every sent response stays true | write state, `docker kill -s KILL`, `docker start`, all reads equal, idempotent replays equal | V[restart] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R4 | §2 | 50 concurrent in flight, 1 s per request | 50 parallel POST scans/releases + GETs, all < 1 s, no 5xx, no lost/duplicated effect | V[concurrency] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R5 | §2 | data volume 300 deps/600 adv/3000 rel, plan < 1 s | load max volume, POST /plans, GET /exposures pages, /summary each < 1 s | V[volume] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R6 | §3 | `day` integer >= 0 on every state change; bool/float/neg/missing -> 422 | send `day: -1`, `1.5`, `true`, `"3"`, missing | V[day_validation] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R7 | §3 | lower `day` than highest accepted -> 409 stale_time, changes nothing | accept day 5, send day 4 release -> 409; release absent | V[stale] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R8 | §3 | highest day rises only on 200/201 | refused request with day 9 (e.g. 409 already_released) does not raise day; /summary.day unchanged; day 8 then accepted | V[stale_refusal] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R9 | §3 | windows: `d mod 7` in windows | plan on day 7 includes d1 (windows [0]); day 8 excludes | V[plan_windows] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R10 | §3 | version grammar: 3 ints, <=9 digits, no leading zero, nothing else | `01.0.0`, `1.0`, `1.0.0.0`, `1.0.0-rc`, ` 1.0.0`, `1234567890.0.0`, `+1.0.0`, `1.0.0\n`, non-string -> 422; `0.0.0`, `999999999.0.0` ok | V[versions] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R11 | §3 | numeric compare `1.10.0` > `1.9.0` | range fixed 1.10.0 contains 1.9.0; plan picks 1.10.0 over 1.9.0 when only that closes | V[numeric_compare] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R12 | §3 | range bounds inclusive/exclusive; null bounds; introduced < fixed else 422 | introduced==fixed -> 422; introduced>fixed -> 422; v==introduced inside; v==fixed outside; nulls | V[ranges] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R13 | §3 | names/ids regex | package `Libz`, `-a`, 65 chars -> 422; id with `/` or 65 chars -> 422 | V[names] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R14 | §4 | /health 200 | GET /health | OFF | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R15 | §4 | error envelope `{"error":{"code","message"}}` | every refusal in checks has this shape | V[all] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R16 | §4 | malformed JSON / wrong type / unknown field (top level & nested) -> 422 | non-JSON body, array body, extra key in body, extra key in range / package entry | V[unknown_fields] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R17 | §4 | unknown path id -> 404 | scan for `dX`, GET /advisories/AX, exploited AX | V[not_found] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R18 | §4 | check order | 401 before 404; 403 before 404; 404 before 422; 422 before stale; idempotency replay before stale | V[order] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R19 | §4 | reset replaces all state, 204; invalid -> 422 changes nothing | reset with dup ids, bad criticality 0/6, windows [] / dup / 7, unknown team, dup tokens, extra key -> 422 and old state still served | V[reset] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R20 | §4 | after reset day 0, nothing else | reset after day 10 -> day 0 request accepted; /exposures empty | V[reset] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R21 | §5 | bearer auth; missing/unknown -> 401; wrong caller -> 403 | each endpoint with no token, bad token, each wrong role | V[authz] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R22 | §5 | team sees only own; other team's deployment 404 | t2 GET /deployments/d1 -> 404; GET /exposures?deployment_id=d1 by t2 -> 404; t2 /exposures excludes d1 | OFF+V[team_scope] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R23 | §5 | POST /tokens: rotate feed/scanner/team; 200 `{"token":{...}}` without token; old token unknown(401) | rotate team t1 -> old 401, new acts as t1; response has no token value | OFF+V[tokens] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R24 | §5 | token held or ever held -> 409 token_taken; unknown team -> 404 | reuse ops token, a team's token, an old rotated token -> 409 | V[tokens] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R25 | §6 | release 201; duplicate -> 409 already_released | | OFF+V[releases] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R26 | §7 | advisory validation: 1..10 ranges, severity 0..100, likelihood 0..1000; dup id 409 already_exists | 0 / 11 ranges, sev 101, lik 1001, bool -> 422 | V[advisories] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R27 | §7 | advisory response shape incl published_day, exploited_day null | | V[advisories] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R28 | §7 | exploited 200; again -> 409 already_exploited; GET advisory ops-only | | OFF+V[exploited] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R29 | §8 | scan replaces packages; empty list runs nothing; dup pkg 422; unreleased 409 unknown_release | | V[scans] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R30 | §8 | deployment record; packages sorted; last_scan_day null before scan | | V[deployment_record] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R31 | §8 | change: day + at least one of criticality/windows; validated as §4; applies to record/weights/later plans; fix_by unchanged | change with only day -> 422; criticality 5 -> summary risk scales; windows change -> plan eligibility | OFF+V[changes] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R32 | §1.1 | what deployment runs = latest scan only; plans change nothing | after plan, GET deployment unchanged | OFF+V[plan_no_effect] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R33 | §1.2/§9 | exposure opens via scan or advisory publication; closes when stops holding; reopen is new exposure | scan out then back in -> new opened_day/fix_by | V[exposure_lifecycle] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R34 | §9 | fix_by thresholds 90/70/40 | severities 100,90,89,70,69,40,39,0 -> +7,+7,+30,+30,+90,+90,+180,+180 | V[fix_by] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R35 | §1.5 | fix_by never changes (incl. criticality change, version move within range, exploited) | | V[fix_by_stable] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R36 | §9 | exploited flag; overdue when highest day > fix_by | day fix_by -> false; fix_by+1 -> true | V[overdue] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R37 | §9 | GET /exposures order, has_more, limit 1..500 default 100, after cursor, deployment_id filter; 422 for bad limit/after | 150 exposures paging; limit 0/501/abc; after `x` -> 422 | V[exposures_paging] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R38 | §10 | plan validation slots 0..1000; one plan per day 409 already_planned | | V[plan_validation] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R39 | §1.3 | plan upgrades only in-window deps, packages run, to released newer version; <= slots; <= 1 per dep+pkg | random-fleet invariant check on many plans | V[plan_rules] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R40 | §1.4 | fewer than slots only when no further allowed upgrade would close an open exposure | random-fleet invariant check | V[plan_rules] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R41 | §11 | weight formula (exploited_day <= d x10, d > fix_by x5, criticality on day d) | summary.risk equals independent recomputation | OFF+V[summary] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R42 | §11 | summary fields day/open_exposures/overdue/exploited_open/risk | | OFF+V[summary] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R43 | §11/§14 | quarter loss lower than starting policy (objective) | world_1 quarter; compare loss against own implementation of §14 policy | V[loss] | unverified (dry run at 6a581dc: loss 2,378,418 vs baseline 3,563,398, seeds 11-13; rerun at 2fec0fd in progress) |
| R44 | §12 | Idempotency-Key required (1..200 chars) on 7 POSTs; missing/empty/201 chars -> 422 | | V[idem_key] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R45 | §12 | replay same key+body returns first response (incl. refusals), no second effect; scoped per caller across token rotation | replay release -> same 201, one release; replay a 409; replay after rotate | V[idempotency] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R46 | §12 | same key, different body or path -> 409 idempotency_key_reuse; replay recognised before stale_time | | V[idempotency] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R47 | §12 | replay recognised after kill/restart | | V[restart] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R48 | §13 | export/import round-trip; behaves as exporter incl. replays & highest day; foreign doc -> 422 changes nothing | export, reset, import, compare reads + replay | V[transfer] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R49 | §1 | invariants under concurrency and retries | concurrent same-key retries produce one effect | V[concurrency] | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R50 | rule 4 | build to spec: no hard-coded answers / check detection | code read of diff | review | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef |
| R51 | §2 | official harness stage 1 passes; isolated mode for final | `python -m harness run --track exposure --stage 1` | OFF | verified at 2fec0fd2836ff80c95ab2ae992ee1a57f5d2ecef (shipped mode: stage 1 pass, 8 passed, checks/s1-verifier-02); isolated mode pending final |

## Runs

- 2fec0fd (pre-candidate; main HEAD, stage-1 tree identical to ba1b105): official harness
  `python -m harness run --track exposure --repo verify/2fec0fd --stage 1 --out checks/s1-verifier-02`
  exit 0, stage 1 pass (8 passed); stage-2 overshoot probe fail (summary line only).
  `check_s1.py --base http://127.0.0.1:18082 --container s1v-2fec0fd` -> passed=33 failed=0 soft=0
  (checks/s1-verifier-own-2fec0fd.log). Container built from stage-1/Dockerfile, --cpus 2 --memory 3g,
  healthy in under 1 s. R50 code read: no references to checks, fixtures, seeds or harness; SQLite WAL with
  synchronous=FULL; one lock serializes every state transition.
- 6a581dc (pre-candidate dry run): check_s1.py 31/33. Both failures were checker bugs, fixed in 2fec0fd.
  play_world.py seeds 11,12,13 (small): service 2,378,418 vs §14 baseline 3,563,398 (ratio 0.67).
