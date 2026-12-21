# Exposure, Stage 4

From this directory, build and start with Docker.

```sh
docker build -t exposure-s4 . && docker run --name exposure-s4 -e PORT=8080 -p 8080:8080 exposure-s4
```

Check readiness with `curl http://localhost:8080/health`. Initialize the fleet with
`POST /_test/reset` before authenticated calls. The service uses Python 3.12
and SQLite from the standard library. It makes no outbound requests.

The container keeps its journal at `/srv/exposure/exposure.sqlite` by default.
Use `docker restart exposure-s4` to restart with the same disk. To keep the
journal when replacing a container, add `-v exposure-data:/data -e EXPOSURE_DB=/data/exposure.sqlite`
to the run options before the image name.

Each validated write and its first response commit in one SQLite transaction.
After a restart the server rebuilds its indexes before accepting requests.
The test-only export includes credentials and completed requests. Treat the
document as sensitive. Import checks its format, checksum and replayed results
inside a transaction before replacing the live fleet.

Open `http://localhost:8080/dashboard` and enter the operations token to
inspect the fleet. All page assets are served by the same container.

To continue from Stage 1 or 2, submit its unmodified `GET /_test/export` JSON to
`POST /_test/import`. Stage 1 packages are in `plain`. Stage 2 packages keep their
ecosystems. Imported releases have no dependencies. Retrying with the original
body and key returns the original response, including its old shape.
New operations support `plain`, `wren`, `heron` and `crane`. A feed can yank
a release with `POST /yanks`. Teams and operations can schedule inclusive
deployment freezes with `POST /freezes`.

A release can include up to ten same-ecosystem dependencies in `requires`.
Exposure rows include `via`, the top-level packages that reach the affected
package through the scanned releases. Plans check dependencies against the
combined upgrades on each deployment.

Use `?as_of=7` on `GET /deployments/{id}`, `GET /exposures` or `GET /summary`
to read the end of day 7. The day must be between zero and the latest accepted
day, inclusive. After a Stage 2 import, the earliest available day is the
latest accepted day in that export. Restart and Stage 4 export/import preserve
this boundary and the history accumulated since then.

Stage 4 accepts Stage 3 exports too. It preserves dependencies, completed
responses and any earlier Stage 2 history boundary. The highest accepted
day in a Stage 3 export is the lower bound for new scans and for `known`.

Scans may arrive up to 14 days late. A late scan revises the deployment's
timeline without moving the clock back. Use `?as_of=7&known=10` on exposures
or summary to see day 7 using only information available through day 10.
Omit `known` to include subsequent corrections and backdated exploit flags.

The feed can POST to `/advisories/{id}/amendments` or
`/advisories/{id}/withdrawal` and can include `since` in an exploit flag.
Teams and operations can POST to `/acceptances` with `deployment_id`,
`advisory_id`, `day` and `until`. Through that inclusive end day the exposure
remains visible but carries zero risk and is excluded from planning targets.
As with other writes, include an Idempotency-Key. Only a scan changes the
installed packages, even if a planned upgrade fails.
