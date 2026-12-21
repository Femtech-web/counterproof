# Stage 4 requirement ledger (Verifier)

Spec: `challenges/exposure/spec/stage-4.md`. Stage 1 (§1–§14), stage 2 and stage 3 requirements continue unless
stage 4 changes them; they are regression rows here. Check sources:
`OFF` = shipped `stage_4/test_sample.py` via the official harness (which also reruns stages 1–3);
`V[x]` = `verification/stage-4/check_s4.py` check `x`;
`W4` = `verification/stage-4/play_world4.py` (kit `world_4` simulator incl. interrupted profile, `world_4.audit`
with `known` reads, plus my stage-4 starting-policy baseline);
`REG3` / `REG2` / `REG1` = `verification/stage-4/reg_s4.py s3|s2|s1` (the stage-3/2/1 verifier checks run against the
stage-4 service, with only the normalisation stated in K12).

Interpretations (Verifier), written before any candidate exists:
- K1 Amendment body: `day` plus at least one of `ranges`, `severity`, nothing else. `ranges` as §7 (1..10 ranges, bounds
  in the advisory's ecosystem, introduced older than fixed); `severity` integer 0..100. Missing both, extra field, bad
  type -> `422`. Unknown advisory id -> `404`. Feed only (others `403`). Order of §4: token, permission, path id, body,
  key reuse, `stale_time`, then state (`409 withdrawn`).
- K2 Withdrawal body is exactly `{"day"}`. A second withdrawal is `409 withdrawn`. `GET /advisories/{id}` still returns
  a withdrawn advisory with `withdrawn_day` set. A flag on an advisory that is withdrawn (whether flagged or not) is
  `409 withdrawn` (I check the not-yet-flagged case hard; the already-flagged-and-withdrawn case is soft).
- K3 Exposure continuity: an amendment that keeps the running version covered does not reopen the exposure
  (`opened_day` unchanged). One that uncovers it closes it on that day; a later re-cover is a new exposure with the
  new `opened_day`. Withdrawal closes every exposure of the advisory at the withdrawal moment; `as_of` before it still
  shows them.
- K4 Rule 5 (stage 4): `fix_by = opened_day + band(severity in force at the end of the day read)`, where the day read
  is the highest accepted day, or `as_of`. So an `as_of` read before a severity amendment shows the old `fix_by`,
  and `overdue` follows that `fix_by`. Weights (§11) use the severity of the day read too.
- K5 `since`: integer 0..flag `day` (bool, float, string, negative, above `day` -> `422`, before stale). Earlier than
  `published_day` -> `409 before_publication` (state check, after `stale_time`). `exploited_day = since`; reads of
  the past with `as_of >= since` show `exploited: true` and weight x10 (as known now).
- K6 Late scans: a scan may have `day >= highest - 14`; below -> `409 stale_time`. Every other request keeps §3.
  A late scan changes the deployment only from its day until the next scan by day (same day: the later-accepted
  wins). `last_scan_day` = max scan day. Current `packages` come from the scan with the highest day (ties: later
  accepted), not the most recently accepted one. A late scan can extend an exposure back (earlier `opened_day`,
  earlier `fix_by`, possibly overdue now) or split it (current exposure gets the later `opened_day`).
- K7 `known`: on `/exposures` and `/summary` only, together with `as_of`; integer from `as_of` to the highest accepted
  day; else, or without `as_of`, `422`, checked after `as_of`. The view is the state built from exactly the requests
  accepted (200/201) before the first accepted request with `day > known`; replays and refusals count for nothing.
  If none has `day > known` yet, the view is the full state. Within the view, rule 5 / overdue / weights use day
  `as_of`. Acceptances, amendments, flags and late scans accepted after that point are invisible.
- K8 Acceptance: body exactly `deployment_id`, `advisory_id`, `until`, `day`; ids as §3; `until` integer `>= day`
  else `422`. Team (own deployments) or ops; feed/scanner `403`. Unknown deployment / another team's to a team ->
  `404`. No exposure of that deployment to that advisory open now (incl. unknown advisory, withdrawn advisory, closed
  exposure) -> `409 not_exposed`. `201 {"acceptance": {deployment_id, advisory_id, from: day, until}}`. Idempotent per
  §12 (key required, replay identical, reuse 409).
- K9 "Accepted on a day" is per (deployment, advisory) pair, not per exposure instance: a reopened exposure of the same
  pair on a covered day is accepted (matches the kit simulator). `accepted_until` is on every exposure record (current
  and `as_of`/`known` reads), `null` when not covered on the day read. Accepted: `overdue` false (and not counted in
  summary `overdue`), weight 0 (risk and loss); still counted in `open_exposures` and, if exploited, `exploited_open`.
- K10 Failed upgrades: nothing in the API changes; the service must not assume a planned upgrade happened. Without a
  scan the deployment keeps running the old version and the exposure stays open (rule 1).
- K11 Stage-3 import: advisories get `amended_day`/`withdrawn_day` null; no acceptances; every completed response is
  replayed byte-identically (advisory responses do not gain the new fields); history `as_of` reads of earlier days
  stay readable and equal to the stage-3 reads (plus `accepted_until: null`); a scan dated before the highest day the
  document records is `409 stale_time` (no late window into imported history); `known` below that day -> `422`.
- K12 Regression normalisation: before older checks compare shapes, drop `amended_day: null` / `withdrawn_day: null`
  from advisory records, `accepted_until: null` from exposure records, and `requires: []` from releases (as stage 3).
  Stage-1 check `stale` asserts a scan 2 days back is `stale_time`, which stage 4 explicitly replaces ("A scan's
  `day` may be up to 14 lower"); it is excluded from REG1 and replaced by V[late_window] (which re-asserts every
  other request kind of that check).

| # | Ref | Requirement (short quote) | Acceptance scenario | Check | Status |
|---|---|---|---|---|---|
| A1 | Amendments | "From then on, the advisory has the new values" | amend ranges day 3 -> d1 on 1.1.0 opens day 3; record shows new ranges/severity, amended_day 3 | OFF+V[amend_record] | unverified |
| A2 | Amendments | amendment carries `day` and at least one of `ranges`, `severity`, each as §7 | neither 422; extra field 422; 0 / 11 ranges 422; bad version in ecosystem 422; introduced>=fixed 422; severity -1/101/1.5/"5" 422; missing day 422 | V[amend_validation] | unverified |
| A3 | Amendments | withdrawal carries `day` only; from then on exposes nothing | withdraw -> current list empty, as_of before shows; extra field 422; record withdrawn_day | OFF+V[withdraw] | unverified |
| A4 | Amendments | amending, withdrawing or flagging a withdrawn advisory is `409 withdrawn` | each of 3 after withdrawal -> 409 withdrawn, nothing changes | OFF+V[withdraw] | unverified |
| A5 | Amendments | record always carries `amended_day` (last amendment or null) and `withdrawn_day` (or null) | publish -> both null; two amendments -> last day; GET /advisories/{id}; flag response too | V[amend_record] | unverified |
| A6 | Amendments/§12 | both take an Idempotency-Key | missing key 422; replay identical (no 2nd amendment: amended_day unchanged); reuse 409; replay after withdrawal returns first response | V[amend_idem] | unverified |
| A7 | Amendments/§4 | auth and order: token, permission, path id, body, key, stale, state | no token 401, ops/scanner 403, unknown id 404, stale day 409 stale_time | V[amend_validation] | unverified |
| A8 | Exposures over time | exposure runs from moment rule 2 starts until it stops; opened_day = first moment | amendment keeps covered -> opened_day unchanged; narrows -> closed; widens again -> new opened_day | V[amend_continuity] | unverified |
| A9 | Exposures over time | covers nothing before publication or after withdrawal | late scan before publication day: opened_day = published_day; as_of before publication empty | V[late_before_publication] | unverified |
| A10 | Rule 5 | fix_by = opened_day + days for severity on the day read | severity 50->95 on day 12: current fix_by opened+7, as_of 11 fix_by opened+90; overdue flips by read | V[fix_by_moves] + W4 | unverified |
| A11 | Rule 5/§11 | weight uses severity on the day read | summary risk as_of before/after severity amendment | V[fix_by_moves] + W4 | unverified |
| A12 | Exploits found late | `since` integer 0..day else 422; < published_day -> 409 before_publication; exploited_day = since; without, = day | since -1, day+1, 1.5, true, "2" -> 422; since < published 409; since ok -> exploited_day; as_of between since and flag shows exploited, x10 risk | OFF+V[since] | unverified |
| A13 | Late scans | scan day may be up to 14 lower; lower -> 409 stale_time; others keep §3 | highest 20: scan 6 ok, scan 5 409; release/advisory/change/plan/token/yank/freeze/acceptance/amendment at 19 -> 409 | OFF+V[late_window] | unverified |
| A14 | Late scans | earlier scan changes what deployment runs only until the later scan; last_scan_day = max | scans day 10 then late day 4: current packages from day 10, last_scan_day 10; as_of 4..9 from late scan; /deployments as_of | V[late_between] | unverified |
| A15 | Late scans/Reading the past | as_of shows each day as known now incl. late scan | sample: late d1 day 6 -> opened 6, fix_by 96; as_of 6 vs 5 | OFF+V[late_extends] | unverified |
| A16 | Exposures over time | late scan extending an exposure back moves opened_day and fix_by (may become overdue) | d1 scanned day 20 exposed; late scan day 6 same version -> opened 6; with sev 95 overdue now | V[late_extends] | unverified |
| A17 | Exposures over time | late scan in the middle splitting an exposure | exposed from 2; late scan day 8 without pkg, scan day 12 again -> current opened 12; as_of 9 none | V[late_split] | unverified |
| A18 | Exposures over time | same-day ordering by acceptance order | two scans same late day: later accepted wins; amendment and scan on same day | V[late_same_day] | unverified |
| A19 | Reading what was known | `known` with as_of: from as_of to highest; else / without as_of 422, after as_of | known<as_of, >highest, "x", without as_of, with bad as_of -> 422; both routes | V[known_validation] | unverified |
| A20 | Reading what was known | view = requests accepted before first accepted request with day > known | late scan received after day moved past known is invisible to known, visible to current; amendment/flag/acceptance after invisible; refusals and replays ignored | V[known_view] + W4 | unverified |
| A21 | Reading what was known | summary with known | risk/counts of the known view | V[known_view] + W4 | unverified |
| A22 | Accepted risk | POST /acceptances team own / ops; 201 with from=day, until | team own 201, ops 201, feed/scanner 403, other team's 404, unknown dep 404 | OFF+V[accept_api] | unverified |
| A23 | Accepted risk | until >= day; body validation | until < day 422, extra field 422, bad id 422, missing 422 | V[accept_api] | unverified |
| A24 | Accepted risk | no open exposure (incl. unknown advisory) -> 409 not_exposed | unknown advisory, advisory on other package, closed exposure, withdrawn advisory -> 409 | V[accept_api] | unverified |
| A25 | Accepted risk/§12 | acceptance idempotent | key missing 422, replay identical, reuse 409, replay after stale | V[accept_api] | unverified |
| A26 | Accepted risk | accepted_until = highest until covering day read, or null; on every record | two acceptances overlapping; read days in/out of each; as_of before from -> null; after until -> null | OFF+V[accept_effect] | unverified |
| A27 | Accepted risk | accepted -> not overdue, weight 0 | overdue exposure accepted: overdue false, summary overdue excludes, risk 0, as_of before -> weight back | OFF+V[accept_effect] + W4 | unverified |
| A28 | Accepted risk | per pair: reopened exposure in covered days is accepted | close and reopen within [from, until] -> accepted_until set | V[accept_effect] (K9) | unverified |
| A29 | Accepted risk | rule 4 does not count exposure accepted on plan's day | only exposure accepted, slots 5 -> plan may be empty; unaccepted one still closed by plan | V[accept_plan] + W4 | unverified |
| A30 | Starting policy | stage-3 policy with accepted exposures left off | world_4 quarters, service loss vs baseline | W4 | unverified |
| A31 | Upgrades that fail | deployment keeps old version; scanner reports only changes | plan upgrade, no scan: exposure still open, next plan re-proposes; world interrupted profile | V[failed_upgrade] + W4 | unverified |
| A32 | Upgrades | import of stage-3 export: never amended/withdrawn, no acceptances, continues, exact replays | stage-3 image (afb8e61) export -> stage-4 import; replays; as_of equal; amend after import works | V[upgrade_import_s3] | unverified |
| A33 | Upgrades | after stage-3 import: scan before highest recorded day -> 409 stale_time; known < that day -> 422 | late scan 1 day back -> 409; known below -> 422, known = H ok | V[upgrade_import_s3] | unverified |
| A34 | §13 | stage-4 export/import keeps revisions, withdrawals, acceptances, late scans, known views | export, reset, import: every as_of x known read equal, replays equal | V[transfer_s4] | unverified |
| A35 | §2/§12 | all of it survives kill -9 | kill/start, compare every as_of x known read, replays | V[restart_s4] | unverified |
| A36 | §2 | 1 s per request at full data volume incl. late scans, amendments and known reads; 50 in flight | world_4 large quarter (kit Http 1 s limit); concurrent known reads | W4 (+ conc probe) | unverified |
| A37 | §2 | clean build and start from stage-4 Dockerfile and RUN.md, no runtime network | docker build, run -e PORT, health | V[build] | unverified |
| A38 | Official | shipped stage-4 sample + stage 1–3 reruns; final isolated | harness --stage 4 | OFF | unverified |
| S4-REG3 | stage-3 | every stage-3 requirement still holds | check_s3.py via reg_s4 s3 (needs --s2-base) | REG3 | unverified |
| S4-REG2 | stage-2 | every stage-2 requirement still holds (dashboard incl.) | check_s2.py via reg_s4 s2 | REG2 | unverified |
| S4-REG1 | stage-1 | every stage-1 requirement still holds (except replaced scan stale rule, K12) | check_s1.py via reg_s4 s1 --strip-plain, `stale` excluded | REG1 | unverified |

Pre-candidate tooling run (23:58–00:05 UTC) at S4-C0 7e7d5fdb158fd12e6f7fda0069270857ee9dc00e (unchanged stage-3 copy), image
`s4v-7e7d5fd` built from its `stage-4/` per RUN.md, on :18101. These runs count for no row.
- `check_s4.py --base :18101 --s3-base :18098 (stage-3 afb8e61 image)`: 2 passed (failed_upgrade, restart_s4), 20 failed, as
  expected (no amendments/withdrawals/acceptances/`since`/`known`; scans 2+ days back refused). The stage-3 export ->
  import path ran through to the new-field assertions.
- `reg_s4.py s3 --s2-base :18099 (stage-2 b5fd903)` 17/17; `reg_s4.py s2 --s1-base :18083` 16/16; `reg_s4.py s1
  --strip-plain` 32/32 (`stale` excluded, K12).
