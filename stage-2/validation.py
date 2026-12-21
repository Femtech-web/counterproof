"""Strict wire schemas. State-dependent checks are deliberately separate."""
import json
import re

from domain import parse_version, valid_range


ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


class Error(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code

    def response(self):
        return self.status, {"error": {"code": self.code, "message": self.code.replace("_", " ")}}


def require(condition):
    if not condition:
        raise Error(422, "validation_failed")


def encode(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def unique_object(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def decode(data):
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=lambda _: require(False))
    except (ValueError, RecursionError):
        raise Error(422, "validation_failed") from None


def fields(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required).union(optional))


def integer(n, low, high=None):
    require(type(n) is int and n >= low and (high is None or n <= high))


def identifier(value):
    require(isinstance(value, str) and ID.fullmatch(value))


def token(value):
    require(isinstance(value, str) and value and not re.search(r"[\ud800-\udfff]", value))


def package(obj):
    name = obj["package"]
    require(isinstance(name, str) and NAME.fullmatch(name))
    if "version" in obj:
        require(parse_version(obj["version"]) is not None)


def settings(obj):
    if "criticality" in obj:
        integer(obj["criticality"], 1, 5)
    if "windows" in obj:
        windows = obj["windows"]
        require(isinstance(windows, list) and 1 <= len(windows) <= 7)
        for n in windows:
            integer(n, 0, 6)
        require(len(set(windows)) == len(windows))


def reset(body):
    roles = ("feed_token", "scanner_token", "ops_token")
    fields(body, ("teams", "deployments", *roles))
    require(isinstance(body["teams"], list) and isinstance(body["deployments"], list))
    held = set()
    for role in roles:
        token(body[role])
        held.add(body[role])
    require(len(held) == len(roles))
    teams = set()
    for team in body["teams"]:
        fields(team, ("team_id", "token"))
        identifier(team["team_id"])
        token(team["token"])
        require(team["team_id"] not in teams and team["token"] not in held)
        teams.add(team["team_id"])
        held.add(team["token"])
    ids = teams.copy()
    for dep in body["deployments"]:
        fields(dep, ("deployment_id", "team_id", "criticality", "windows"))
        identifier(dep["deployment_id"])
        identifier(dep["team_id"])
        require(dep["deployment_id"] not in ids and dep["team_id"] in teams)
        settings(dep)
        ids.add(dep["deployment_id"])


def mutation(action, body):
    require(isinstance(body, dict))
    integer(body.get("day"), 0)
    if action == "tokens":
        fields(body, ("day", "token"), ("role", "team_id"))
        require(("role" in body) != ("team_id" in body))
        token(body["token"])
        if "role" in body:
            require(body["role"] in ("feed", "scanner"))
        else:
            identifier(body["team_id"])
    elif action == "releases":
        fields(body, ("day", "package", "version"))
        package(body)
    elif action == "advisories":
        fields(body, ("day", "advisory_id", "package", "ranges", "severity", "likelihood"))
        identifier(body["advisory_id"])
        package(body)
        integer(body["severity"], 0, 100)
        integer(body["likelihood"], 0, 1000)
        require(isinstance(body["ranges"], list) and 1 <= len(body["ranges"]) <= 10)
        for interval in body["ranges"]:
            fields(interval, ("introduced", "fixed"))
            require(valid_range(interval))
    elif action == "exploited":
        fields(body, ("day",))
    elif action == "scans":
        fields(body, ("day", "packages"))
        require(isinstance(body["packages"], list))
        names = set()
        for entry in body["packages"]:
            fields(entry, ("package", "version"))
            package(entry)
            require(entry["package"] not in names)
            names.add(entry["package"])
    elif action == "changes":
        fields(body, ("day",), ("criticality", "windows"))
        require(len(body) > 1)
        settings(body)
    elif action == "plans":
        fields(body, ("day", "slots"))
        integer(body["slots"], 0, 1000)
    else:
        raise Error(404, "not_found")
