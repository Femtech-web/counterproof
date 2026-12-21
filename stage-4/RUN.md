# Exposure, Stage 3

From this directory, build and start with Docker.

```sh
docker build -t exposure-s3 . && docker run --name exposure-s3 -e PORT=8080 -p 8080:8080 exposure-s3
```

Check readiness with `curl http://localhost:8080/health`. Initialize the fleet with
`POST /_test/reset` before authenticated calls. The service uses Python 3.12
and SQLite from the standard library. It makes no outbound requests.

The container keeps its journal at `/srv/exposure/exposure.sqlite` by default.
Use `docker restart exposure-s3` to restart with the same disk. To keep the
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
latest accepted day in that export. Restart and Stage 3 export/import preserve
this boundary and the history accumulated since then.
