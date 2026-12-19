"""User annotations have a separate namespace from identity and provider data."""

import re

from refshell.core.models import RefError

_TAG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_RESERVED = {
    "id",
    "uuid",
    "resourceid",
    "kind",
    "type",
    "status",
    "name",
    "identity",
    "identitykey",
    "path",
    "line",
    "column",
    "url",
    "host",
    "size",
    "modifiedat",
    "createdat",
    "updatedat",
    "observedat",
    "device",
    "inode",
    "birthns",
    "count",
    "members",
    "memberids",
    "aliases",
    "alias",
    "capabilities",
    "properties",
    "metadata",
    "note",
    "tags",
    "enrichments",
    "relations",
    "enrichmentfields",
    "change",
    "previouspath",
    "repository",
    "project",
    "dockerstatus",
    "dockerimage",
    "dockerports",
    "provider",
    "locator",
    "canonical",
    "hash",
    "pid",
    "imageid",
    "publishedports",
    "branch",
    "port",
    "gitstatus",
    "gitlastcommit",
    "providerdata",
    "providermetadata",
    "endpoint",
    "gitbranch",
    "source",
    "protocol",
    "executable",
    "cwd",
    "startedat",
    "createdtime",
    "schema",
    "schemaversion",
    "stdout",
    "stderr",
    "exitcode",
    "durationms",
    "truncated",
    "timedout",
    "endedat",
    "operation",
    "executionid",
    "merge",
    "planid",
    "startms",
    "endms",
    "outputsaved",
    "mode",
    "label",
    "image",
    "imagetags",
    "context",
    "scope",
    "fingerprint",
    "repo",
    "commondir",
    "subject",
    "timestamp",
    "createtime",
    "endpoints",
    "changes",
    "coverage",
    "unavailable",
}
_SENSITIVE = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "apikey",
    "accesskey",
    "privatekey",
    "signingkey",
    "encryptionkey",
    "credential",
    "authorization",
    "cookie",
    "connectionstring",
    "databaseurl",
    "bearer",
    "sshkey",
    "webhookurl",
    "authkey",
    "authheader",
    "clientkey",
    "passcode",
    "sessionid",
    "sessionkey",
    "dburl",
    "securitykey",
)


def tag_name(raw: str) -> str:
    name = raw.removeprefix("#")
    if not _TAG.fullmatch(name):
        raise RefError(
            "invalid_tag",
            "Use 1 to 64 letters, digits, underscores or hyphens, starting with a letter or digit.",
        )
    return name


def metadata_key(raw: str) -> str:
    if not _KEY.fullmatch(raw):
        raise RefError("invalid_key", "Use a letter followed by up to 63 letters, digits, - or _.")
    key = raw.lower()
    compact = key.replace("_", "").replace("-", "")
    if compact in _RESERVED:
        raise RefError("reserved_key", "Resource and provider fields are read-only.")
    if compact in {"auth", "key", "pwd", "dsn", "jwt", "pass", "pin"} or any(
        word in compact for word in _SENSITIVE
    ):
        raise RefError("sensitive_key", "Do not store credentials in RefShell.", 5)
    return key


def checked_text(value: str, *, note: bool = False) -> str:
    limit = 4096 if note else 1024
    if not value.strip() or len(value.encode("utf-8")) > limit:
        raise RefError("invalid_value", f"Use a nonempty value of at most {limit} UTF-8 bytes.")
    if any(not char.isprintable() and char not in "\n\t" for char in value):
        raise RefError("invalid_value", "Control characters are not allowed.")
    return value
