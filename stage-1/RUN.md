# Exposure, Stage 1

From this directory, build and start with Docker.

```sh
docker build -t exposure-s1 . && docker run --name exposure-s1 -e PORT=8080 -p 8080:8080 exposure-s1
```

Check readiness with `curl http://localhost:8080/health`. Initialize the fleet with
`POST /_test/reset` before authenticated calls. The service uses Python 3.12
and SQLite from the standard library. It makes no outbound requests.

The container keeps its journal at `/srv/exposure/exposure.sqlite` by default.
Use `docker restart exposure-s1` to restart with the same disk. To keep the
journal when replacing a container, add `-v exposure-data:/data -e EXPOSURE_DB=/data/exposure.sqlite`
to the run options before the image name.

Each validated write and its first response commit in one SQLite transaction.
After a restart the server rebuilds its indexes before accepting requests.
The test-only export includes credentials and completed requests. Treat the
document as sensitive. Import checks its format, checksum and replayed results
inside a transaction before replacing the live fleet.
