"""A durable ordered log of the reset and each first, validated POST.

Each record contains the request and its exact completed response. SQLite
commits a record before HTTP can see the result. Replaying only successful
commands reconstructs the live indexes without running the planner again.
"""
import base64
import binascii
import hashlib
import json
import sqlite3
import zlib

import domain
from fleet import Fleet
import validation as v


WRITERS = {
    "releases": "feed", "advisories": "feed", "exploited": "feed",
    "scans": "scanner", "changes": "ops", "plans": "ops", "tokens": "ops",
    "yanks": "feed", "freezes": "ops"
}
LEGACY_FORMAT = "exposure-journal-1"
FORMAT = "exposure-journal-2"


def can_write(action, caller):
    return caller == WRITERS[action] or (action == "freezes" and caller.startswith("team:"))


def write_route(path):
    parts = path.split("/")
    if len(parts) == 2 and parts[1] in ("releases", "advisories", "plans", "tokens", "yanks", "freezes"):
        return parts[1], None
    if len(parts) == 4:
        if parts[1] == "deployments" and parts[3] in ("changes", "scans"):
            return parts[3], parts[2]
        if parts[1] == "advisories" and parts[3] == "exploited":
            return "exploited", parts[2]
    raise v.Error(404, "not_found")


def check_target(fleet, action, target):
    if action in ("scans", "changes"):
        fleet.check_deployment(target, WRITERS[action])
    elif action == "exploited":
        fleet.check_advisory(target)


def legacy_view(record):
    """Preserve the wire representation of replies made before migration."""
    if isinstance(record, list):
        return [legacy_view(item) for item in record]
    if isinstance(record, dict):
        return {key: legacy_view(value) for key, value in record.items() if key != "ecosystem"}
    return record


def execute(fleet, action, target, body, *, legacy=False):
    try:
        status, result = fleet.apply(action, target, body)
    except v.Error as exc:
        status, result = exc.response()
    return status, v.encode(legacy_view(result) if legacy else result)


def restore_plan(fleet, body, result, *, legacy):
    """Validate a historical decision by the plan rules, independently of policy."""
    day, slots = body["day"], body["slots"]
    v.require(day >= fleet.day and day not in fleet.planned)
    v.fields(result, ("plan",))
    plan = result["plan"]
    v.fields(plan, ("day", "slots", "upgrades"))
    v.require(type(plan["day"]) is int and type(plan["slots"]) is int)
    v.require(plan["day"] == day and plan["slots"] == slots)
    upgrades = plan["upgrades"]
    v.require(isinstance(upgrades, list))
    chosen, used = set(), set()
    fields = ("deployment_id", "package", "version")
    if not legacy:
        fields += ("ecosystem",)
    for entry in upgrades:
        v.fields(entry, fields)
        did, pkg, version = entry["deployment_id"], v.package_id(entry), entry["version"]
        dep = fleet.deployments.get(did)
        v.require(dep and day % 7 in dep["windows"] and pkg in dep["packages"])
        v.require(not fleet.frozen(did, day) and (did, pkg) not in chosen)
        key = domain.version_key(pkg[0], version)
        v.require(key is not None and fleet.releases[pkg].get(key) == version)
        v.require((pkg, key) not in fleet.yanked)
        v.require(key > domain.version_key(pkg[0], dep["packages"][pkg]))
        chosen.add((did, pkg))
        used.add((pkg, key, did if pkg[0] == "plain" else None))
    v.require(len(used) <= slots)
    if len(used) < slots:
        # A spare slot is legal only if no other eligible upgrade could fix
        # an open advisory. Deployments often share a package and version.
        checked = set()
        for did, entries in fleet.open.items():
            if day % 7 not in fleet.deployments[did]["windows"] or fleet.frozen(did, day):
                continue
            for aid, entry in entries.items():
                pkg, current = v.package_id(entry), entry["version"]
                if (did, pkg) in chosen or (aid, current) in checked:
                    continue
                checked.add((aid, current))
                ranges = fleet.advisories[aid]["ranges"]
                running = domain.version_key(pkg[0], current)
                for key, version in fleet.releases[pkg].items():
                    if key > running and (pkg, key) not in fleet.yanked:
                        v.require(domain.in_ranges(pkg[0], version, ranges))
    fleet.planned.add(day)
    fleet.day = day
    fleet.cached_summary = None


class Store:
    def __init__(self, filename):
        # The server holds one lock across authorization, execution and commit.
        self.db = sqlite3.connect(filename, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS events (
            seq INTEGER PRIMARY KEY, caller TEXT, request_key TEXT,
            request BLOB NOT NULL, status INTEGER NOT NULL, response BLOB NOT NULL,
            legacy INTEGER NOT NULL, UNIQUE(caller, request_key))""")
        # A disk retained from the original service has only Stage 1 replies.
        if "legacy" not in {row[1] for row in self.db.execute("PRAGMA table_info(events)")}:
            self.db.execute("ALTER TABLE events ADD COLUMN legacy INTEGER NOT NULL DEFAULT 1")
        self.recover()

    def recover(self):
        self.fleet = Fleet()
        for caller, request, status in self.db.execute(
                "SELECT caller, request, status FROM events WHERE status < 300 ORDER BY seq"):
            if caller is None:
                self.fleet = Fleet(json.loads(request))
                continue
            path, body = json.loads(request)
            action, target = write_route(path)
            if action == "plans":
                self.fleet.planned.add(body["day"])
                self.fleet.day = body["day"]
            else:
                self.fleet.apply(action, caller if action == "freezes" else target, body)

    def replace(self, initial, events=(), *, legacy_document=False):
        """Build and validate in isolation. Roll back even a late import error."""
        if initial is not None:
            v.reset(initial)
        candidate = Fleet(initial)
        with self.db:
            self.db.execute("DELETE FROM events")
            if initial is not None:
                self.insert(None, None, v.encode(initial), 204, b"")
            modern_seen = False
            for row in events:
                v.require(isinstance(row, list) and len(row) in (5, 6))
                legacy = len(row) == 5
                # Legacy requests form a prefix, followed by Stage 2 writes
                # whose caller is explicit because teams can also freeze.
                v.require(not (legacy and modern_seen) and not (legacy_document and not legacy))
                modern_seen |= not legacy
                key, path, body, status, result = row[-5:]
                v.require(initial is not None and isinstance(path, str) and path.startswith("/"))
                v.require(isinstance(key, str) and 1 <= len(key) <= 200)
                action, target = write_route(path)
                caller = WRITERS[action] if legacy else row[0]
                v.require(caller in candidate.tokens and can_write(action, caller))
                check_target(candidate, action, target)
                if action == "freezes":
                    target = caller
                v.mutation(action, body, legacy=legacy)
                v.require(type(status) is int)
                response = v.encode(result)
                if action == "plans" and status == 201:
                    restore_plan(candidate, body, result, legacy=legacy)
                else:
                    v.require((status, response) == execute(candidate, action, target, body, legacy=legacy))
                self.insert(caller, key, v.encode([path, body]), status, response, legacy)
        self.fleet = candidate

    def insert(self, caller, key, request, status, response, legacy=False):
        self.db.execute("""INSERT INTO events (caller, request_key, request, status, response, legacy)
                           VALUES (?,?,?,?,?,?)""", (caller, key, request, status, response, legacy))

    def post(self, path, action, target, key, body, caller):
        v.mutation(action, body)
        v.require(isinstance(key, str) and 1 <= len(key) <= 200)
        if action == "freezes":
            target = caller
        request = v.encode([path, body])
        previous = self.db.execute("""SELECT request, status, response FROM events
                                      WHERE caller = ? AND request_key = ?""", (caller, key)).fetchone()
        if previous is not None:
            if request != previous[0]:
                raise v.Error(409, "idempotency_key_reuse")
            return previous[1], previous[2]
        try:
            status, response = execute(self.fleet, action, target, body)
            with self.db:
                self.insert(caller, key, request, status, response)
        except Exception:
            # A failed commit cannot leave a partially applied mutation visible.
            self.recover()
            raise
        return status, response

    def export(self):
        # The embedded rows are JSON, never executable/database input.
        lines = [b"[2,null]"]
        for caller, key, request, status, response, legacy in self.db.execute(
                "SELECT caller, request_key, request, status, response, legacy FROM events ORDER BY seq"):
            if key is None:
                lines[0] = b"[2," + request + b"]"
            else:
                prefix = b"" if legacy else v.encode(caller) + b","
                lines.append(b"[" + prefix + v.encode(key) + b"," + request[1:-1] + b"," +
                             str(status).encode() + b"," + response + b"]")
        packed = zlib.compress(b"\n".join(lines), 1)
        return {"format": FORMAT, "data": base64.b64encode(packed).decode("ascii"),
                "sha256": hashlib.sha256(packed).hexdigest()}

    def restore(self, document):
        v.fields(document, ("format", "data", "sha256"))
        v.require(document["format"] in (LEGACY_FORMAT, FORMAT) and isinstance(document["data"], str))
        try:
            packed = base64.b64decode(document["data"], validate=True)
            v.require(hashlib.sha256(packed).hexdigest() == document["sha256"])
            stream = zlib.decompressobj()
            # Bound memory use when reading untrusted compressed input.
            raw = stream.decompress(packed, 512 * 1024 * 1024)
            v.require(stream.eof and not stream.unused_data)
            lines = iter(raw.split(b"\n"))
            initial = v.decode(next(lines))
            legacy = document["format"] == LEGACY_FORMAT
            if not legacy:
                v.require(isinstance(initial, list) and len(initial) == 2)
                version, initial = initial
                v.require(type(version) is int and version == 2)
            self.replace(initial, (v.decode(row) for row in lines), legacy_document=legacy)
        except (v.Error, ValueError, TypeError, KeyError, RecursionError, binascii.Error,
                sqlite3.IntegrityError, zlib.error):
            raise v.Error(422, "validation_failed") from None
