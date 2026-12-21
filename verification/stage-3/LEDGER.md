# Stage 3 requirement ledger (Verifier)

Spec: `challenges/exposure/spec/stage-3.md`. Stage-1 (§1–§14) and stage-2 requirements continue unless changed; they are
regression rows here. Checks: `OFF` = shipped `stage_3/test_sample.py` (official harness, which also reruns stages 1–2);
`V[x]` = `verification/stage-3/check_s3.py` check `x`; `W3` = `verification/stage-1/play_world.py --stage 3` (kit world_3
simulator: rules 3/4 as replaced, `via`, `audit` incl. reads of the past, plus a stage-3 starting-policy baseline);
`REG2` = `verification/stage-2/check_s2.py`; `REG1` = `verification/stage-1/check_s1.py --strip-plain`.

Interpretations (Verifier), written before any candidate:
- K1 `requires` absent = `[]`; must be a list of 0..10 objects with exactly `package` and `range`; `range` as §3 (both
  keys, bounds in the release's ecosystem grammar, introduced older than fixed); naming the release's own package or the
  same package twice -> `422 validation_failed`. Order of the echoed list is not compared (spec gives none).
- K2 An edge "A requires B" on a deployment exists when the release of the version A runs (matched by same version) lists
  B and B is run by the deployment in the same ecosystem; whether the requirement *holds* does not matter for `via`.
- K3 `via` is computed on what the deployment runs (per its latest scan as of the read); a package in a cycle with no
  top-level reaching it has `via: []`.
- K4 Rule 3: for a deployment, with all of that deployment's upgrades on the plan applied at once, every requirement of an
  upgraded package must hold, and every requirement (of any running package) naming an upgraded package must hold. A
  requirement on a package the deployment does not run never holds. Requirements between two non-upgraded packages are
  not checked. Slot cost as stage 2 (non-plain upgrades to the same version share a slot).
- K5 `as_of` must be a decimal integer string 0..highest accepted day (and >= highest day of an imported stage-2
  document); otherwise `422 validation_failed`, checked after `limit` and `after` (error code is identical either way).
  For `/deployments/{id}`, token, permission and path id are checked first (§4), so unknown id stays 404.
- K6 "End of day d" = after every accepted request with `day <= d` (several scans on one day: the last one wins).

| # | Ref | Requirement (short quote) | Acceptance scenario | Check | Status |
|---|---|---|---|---|---|
| U1 | Requirements | release may carry `requires`, record always shows it, `[]` when none | release with/without requires; GET via plan/echo | OFF+V[requires_record] | unverified |
| U2 | Requirements | up to 10; other package of same ecosystem; at most once; range as §3 in ecosystem order | 11 -> 422; own pkg 422; dup 422; bad bound per ecosystem 422; introduced>=fixed 422; extra fields 422; non-list 422; unreleased target 201 | V[requires_validation] | unverified |
| U3 | Requirements/§12 | release with requires is idempotent; same key different requires -> 409 | replay equal; reuse 409; same version twice -> already_released | V[requires_retry] | unverified |
| U4 | Requirements | requirement looked up by the release of the version run (same version, written differently) | heron `1.0` release requires; scan `1.0.0` | V[via_same_version] | unverified |
| U5 | Top-level | top-level = no other running package requires it; `via` = top-levels reaching it, incl. itself; name order; no repeats; `[]` when none | chain, diamond, self top-level, cycle, edge to non-running package, unheld requirement still an edge | OFF+V[via_graph] | unverified |
| U6 | Top-level | edges only within ecosystem | wren app requires wren libz; deployment runs heron libz -> heron libz exposure via [libz] | V[via_ecosystem] | unverified |
| U7 | Top-level | `via` changes with the scan | rescan dropping the requirer -> via changes | V[via_graph] | unverified |
| U8 | Plans rule 3 | upgraded package's requirements hold after upgrades together | app upgrade whose release needs newer libz: alone not allowed; with libz allowed | V[rule3_of] + W3 | unverified |
| U9 | Plans rule 3 | requirements on an upgraded package hold | sample (api pins libz<2.0.0: libz goes to 1.1.0, not 2.0.0) | OFF+V[rule3_on] + W3 | unverified |
| U10 | Plans rule 4 | fewer than slots only when no rule-3 set of one deployment would close an open exposure | spec example: 3 slots -> api/worker 2.0.0 + libz 1.1.0; 2 slots -> may stay open (no partial broken set) | V[rule4_bundle] + W3 | unverified |
| U11 | Plans | upgrades of a deployment on one day carried out at the same time | world audit | W3 | unverified |
| U12 | Plans | stage-2 slot sharing still applies with sets | two deployments same bundle share slots | V[rule4_bundle] | unverified |
| U13 | Reading the past | `as_of` on /exposures, /summary: integer 0..highest day; else 422 after limit/after | -1, high+1, `x`, `1.5`, `` -> 422; 0 and high -> 200 | OFF+V[as_of_validation] | unverified |
| U14 | Reading the past | exposures open at end of day with version and via then | version change, close, reopen (new opened_day), advisory published later | OFF+V[as_of_exposures] + W3 | unverified |
| U15 | Reading the past | `exploited` iff exploited_day <= as_of; `overdue` iff as_of > fix_by | flag later, read earlier; overdue boundary | V[as_of_flags] + W3 | unverified |
| U16 | Reading the past | summary day = as_of; counts/risk with weights that day (criticality then) | change criticality later; risk as_of earlier uses old | OFF+V[as_of_summary] + W3 | unverified |
| U17 | Reading the past | other /exposures params apply with as_of (deployment_id, ecosystem, limit, after, team scope) | paging with as_of; team scope | V[as_of_params] | unverified |
| U18 | Reading the past | /deployments/{id}?as_of: criticality, windows, packages of latest scan, last_scan_day (null none) | | OFF+V[as_of_deployment] + W3 | unverified |
| U19 | Upgrades | import of stage-2 export: releases require nothing; ecosystems kept; continues; completed responses repeated exactly | stage-2 image (b5fd903) export -> stage-3 import | V[upgrade_import_s2] | unverified |
| U20 | Upgrades | after stage-2 import, as_of below highest recorded day -> 422 | | V[upgrade_import_s2] | unverified |
| U21 | §13 | stage-3 export/import keeps requires, via and history (as_of reads equal) | export, reset, import, compare reads for every day | V[transfer_s3] | unverified |
| U22 | §2/§12 | history, requires, replays survive kill -9 | kill/start, compare as_of reads for every day | V[restart_s3] | unverified |
| U23 | §2 | 1 s per request incl. as_of reads at full data volume | world large quarter, timed reads | W3 + V (call limit 1 s) | unverified |
| U24 | Starting policy | stage-3 policy; a better service has lower loss | world_3 standard/shared/staggered quarters vs baseline | W3 | unverified |
| U25 | Dashboard (st2) | still served, still works | official stage-2 rerun + REG2[dashboard_static] | OFF+REG2 | unverified |
| U26 | §2 | builds/runs from stage-3 Dockerfile and RUN.md | clean build, start, health | V[build] | unverified |
| S3-REG2 | stage-2 | every stage-2 requirement still holds | check_s2.py against stage-3 | REG2 | unverified |
| S3-REG1 | stage-1 | every stage-1 requirement still holds | check_s1.py --strip-plain | REG1 | unverified |
| U27 | Official | shipped stage-3 harness + stage 1–2 reruns; isolated final | harness --stage 3 | OFF | unverified |
