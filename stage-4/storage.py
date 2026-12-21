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
    "yanks": "feed", "freezes": "ops", "acceptances": "ops",
    "amendments": "feed", "withdrawal": "feed"
}
LEGACY_FORMAT = "exposure-journal-1"
PREVIOUS_FORMAT = "exposure-journal-2"
STAGE_THREE = "exposure-journal-3"
FORMAT = "exposure-journal-4"
TEAM_WRITES = ("freezes", "acceptances")
ADVISORY_WRITES = ("exploited", "amendments", "withdrawal")


def can_write(action, caller):
    return caller == WRITERS[action] or (action in TEAM_WRITES and caller.startswith("team:"))


def write_route(path):
    parts = path.split("/")
    if len(parts) == 2 and parts[1] in ("releases", "advisories", "plans", "tokens", "yanks", *TEAM_WRITES):
        return parts[1], None
    if len(parts) == 4:
        if parts[1] == "deployments" and parts[3] in ("changes", "scans"):
            return parts[3], parts[2]
        if parts[1] == "advisories" and parts[3] in ADVISORY_WRITES:
            return parts[3], parts[2]
    raise v.Error(404, "not_found")


def check_target(fleet, action, target):
    if action in ("scans", "changes"):
        fleet.check_deployment(target, WRITERS[action])
    elif action in ADVISORY_WRITES:
        fleet.check_advisory(target)


def validate_body(fleet, action, target, body, *, legacy=False):
    eco = fleet.advisories[target]["ecosystem"] if action == "amendments" else None
    v.mutation(action, body, legacy=legacy, ecosystem=eco)


def legacy_view(record):
    """Preserve the wire representation of replies made before migration."""
    if isinstance(record, list):
        return [legacy_view(item) for item in record]
    if isinstance(record, dict):
        return {key: legacy_view(value) for key, value in record.items() if key != "ecosystem"}
    return record


def execute(fleet, action, target, body, *, legacy=False, previous=False, before_four=False):
    try:
        status, result = fleet.apply(action, target, body, strict_time=before_four)
    except v.Error as exc:
        status, result = exc.response()
    if before_four and "advisory" in result:
        del result["advisory"]["amended_day"], result["advisory"]["withdrawn_day"]
    if (legacy or previous) and "release" in result:
        del result["release"]["requires"]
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
    fields = ("deployment_id", "package", "version")
    if not legacy:
        fields += ("ecosystem",)
    for entry in upgrades:
        v.fields(entry, fields)
    v.require(domain.plan_valid(day, slots, *fleet.plan_inputs(day), upgrades,
                                requires=fleet.requires))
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
        # Mark the Stage 2 prefix separately from Stage 1's response shape.
        # The prefix includes refusals, but only accepted days set the floor.
        self.db.execute("CREATE TABLE IF NOT EXISTS migration (prefix INTEGER NOT NULL)")
        with self.db:
            if not self.db.execute("SELECT 1 FROM migration").fetchone():
                self.db.execute("INSERT INTO migration SELECT count(*) FROM events WHERE caller IS NOT NULL")
            if "pre_four" not in {row[1] for row in self.db.execute("PRAGMA table_info(migration)")}:
                self.db.execute("ALTER TABLE migration ADD COLUMN pre_four INTEGER NOT NULL DEFAULT 0")
                self.db.execute("UPDATE migration SET pre_four = (SELECT count(*) FROM events WHERE caller IS NOT NULL)")
        self.recover()

    def recover(self):
        self.fleet = Fleet()
        self.prefix, self.pre_four = self.db.execute("SELECT prefix, pre_four FROM migration").fetchone()
        for index, (caller, request, status) in enumerate(self.db.execute(
                "SELECT caller, request, status FROM events ORDER BY seq")):
            if status >= 300:
                continue
            if caller is None:
                self.fleet = Fleet(json.loads(request))
                continue
            path, body = json.loads(request)
            action, target = write_route(path)
            if action == "plans":
                self.fleet.planned.add(body["day"])
                self.fleet.day = body["day"]
            else:
                self.fleet.apply(action, caller if action in TEAM_WRITES else target, body)

            if index <= self.prefix:
                self.fleet.history_floor = self.fleet.day
            if index <= self.pre_four:
                self.fleet.import_floor = self.fleet.day

    def replace(self, initial, events=(), *, legacy_document=False, prefix=0, pre_four=0):
        """Build and validate in isolation. Roll back even a late import error."""
        if initial is not None:
            v.reset(initial)
        candidate = Fleet(initial)
        with self.db:
            self.db.execute("DELETE FROM events")
            self.db.execute("UPDATE migration SET prefix = ?, pre_four = ?", (prefix, pre_four))
            if initial is not None:
                self.insert(None, None, v.encode(initial), 204, b"")
            modern_seen = False
            for index, row in enumerate(events, 1):
                previous = index <= prefix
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
                if action in TEAM_WRITES:
                    target = caller
                before_four = index <= pre_four
                v.require(not legacy or before_four)
                if before_four:
                    v.require(action not in ("withdrawal", "amendments", "acceptances"))
                    v.require(isinstance(body, dict) and "since" not in body)
                validate_body(candidate, action, target, body, legacy=legacy)
                v.require(not previous or "requires" not in body)
                v.require(type(status) is int)
                response = v.encode(result)
                if action == "plans" and status == 201:
                    restore_plan(candidate, body, result, legacy=legacy)
                else:
                    expected = execute(candidate, action, target, body, legacy=legacy,
                                       previous=previous, before_four=before_four)
                    v.require((status, response) == expected)
                if before_four:
                    candidate.import_floor = candidate.day
                if previous:
                    candidate.history_floor = candidate.day
                self.insert(caller, key, v.encode([path, body]), status, response, legacy)
        self.prefix, self.pre_four = prefix, pre_four
        self.fleet = candidate

    def insert(self, caller, key, request, status, response, legacy=False):
        self.db.execute("""INSERT INTO events (caller, request_key, request, status, response, legacy)
                           VALUES (?,?,?,?,?,?)""", (caller, key, request, status, response, legacy))

    def post(self, path, action, target, key, body, caller):
        validate_body(self.fleet, action, target, body)
        v.require(isinstance(key, str) and 1 <= len(key) <= 200)
        if action in TEAM_WRITES:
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
        header = v.encode([4, self.prefix, self.pre_four])[:-1] + b","
        lines = [header + b"null]"]
        for caller, key, request, status, response, legacy in self.db.execute(
                "SELECT caller, request_key, request, status, response, legacy FROM events ORDER BY seq"):
            if key is None:
                lines[0] = header + request + b"]"
            else:
                prefix = b"" if legacy else v.encode(caller) + b","
                lines.append(b"[" + prefix + v.encode(key) + b"," + request[1:-1] + b"," +
                             str(status).encode() + b"," + response + b"]")
        packed = zlib.compress(b"\n".join(lines), 1)
        return {"format": FORMAT, "data": base64.b64encode(packed).decode("ascii"),
                "sha256": hashlib.sha256(packed).hexdigest()}

    def restore(self, document):
        v.fields(document, ("format", "data", "sha256"))
        v.require(document["format"] in (LEGACY_FORMAT, PREVIOUS_FORMAT, STAGE_THREE, FORMAT) and isinstance(document["data"], str))
        try:
            packed = base64.b64decode(document["data"], validate=True)
            v.require(hashlib.sha256(packed).hexdigest() == document["sha256"])
            stream = zlib.decompressobj()
            # Bound memory use when reading untrusted compressed input.
            raw = stream.decompress(packed, 512 * 1024 * 1024)
            v.require(stream.eof and not stream.unused_data)
            lines = raw.split(b"\n")
            count = len(lines) - 1
            rows = iter(lines)
            initial = v.decode(next(rows))
            legacy = document["format"] == LEGACY_FORMAT
            prefix = 0
            pre_four = count
            if not legacy:
                previous = document["format"] == PREVIOUS_FORMAT
                version = 2 if previous else (3 if document["format"] == STAGE_THREE else 4)
                v.require(isinstance(initial, list) and len(initial) == version)
                v.require(type(initial[0]) is int and initial[0] == version)
                prefix = count if previous else initial[1]
                v.integer(prefix, 0, count)
                if version == 4:
                    pre_four = initial[2]
                    v.integer(pre_four, prefix, count)
                initial = initial[-1]
            self.replace(initial, (v.decode(row) for row in rows), legacy_document=legacy,
                         prefix=prefix, pre_four=pre_four)
        except (v.Error, ValueError, TypeError, KeyError, RecursionError, binascii.Error,
                sqlite3.IntegrityError, zlib.error):
            raise v.Error(422, "validation_failed") from None
