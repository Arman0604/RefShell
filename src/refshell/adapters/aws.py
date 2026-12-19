"""Regional, read-only AWS metadata. Load the optional SDK only on explicit access."""

import hashlib
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from pydantic import TypeAdapter, ValidationError

from refshell.core.models import AWSRegion, AWSResource, RefError

KINDS = ("ec2", "rds", "s3")
_IDS = {
    "ec2": re.compile(r"i-(?:[0-9a-f]{8}|[0-9a-f]{17})"),
    "rds": re.compile(r"[a-z][a-z0-9-]{0,62}"),
    "s3": re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]"),
}
_NETWORK = r"(?:[a-f0-9]{8}|[a-f0-9]{17})"
_LIMIT = 500
type Details = dict[str, object]


def _digest(*fields: str) -> str:
    return hashlib.sha256("\0".join(fields).encode()).hexdigest()


def _invalid() -> RefError:
    return RefError("aws_response", "Cannot verify the AWS response.", 4)


def _valid(kind: str, value: str) -> bool:
    if kind not in KINDS or not _IDS[kind].fullmatch(value):
        return False
    if kind == "rds":
        return not value.endswith("-") and "--" not in value
    return ".." not in value


def _sdk(region: str | None) -> Any:
    import boto3

    return boto3.Session(region_name=region)


@contextmanager
def _guard() -> Iterator[None]:
    try:
        from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
    except ImportError:
        raise RefError(
            "missing_aws", "Install the RefShell aws extra to read AWS resources.", 4
        ) from None
    try:
        yield
    except ImportError:
        raise RefError(
            "missing_aws", "Install the RefShell aws extra to read AWS resources.", 4
        ) from None
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in {"InvalidInstanceID.NotFound", "DBInstanceNotFound", "NoSuchBucket"}:
            raise RefError("aws_missing", "AWS resource not found in this region.", 3) from None
        if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation", "Forbidden"}:
            raise RefError("aws_denied", "AWS denied this metadata request.", 4) from None
        raise RefError(
            "aws_unavailable", "Check AWS authentication, region and access.", 4
        ) from None
    except NoCredentialsError:
        raise RefError("aws_credentials", "Sign in with your AWS profile first.", 4) from None
    except (BotoCoreError, OSError):
        raise RefError("aws_unavailable", "Check the AWS profile and connection.", 4) from None
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise _invalid() from None


def stored(item: AWSResource) -> Details:
    return {"id": item.id, "region": item.region, "status": "stored"}


@dataclass(frozen=True)
class Observation:
    item: AWSResource
    status: str
    engine: str | None = None
    vpc: str | None = None
    subnet: str | None = None
    created: str | None = None

    def details(self) -> Details:
        data = {**stored(self.item), "status": self.status}
        for key in ("engine", "vpc", "subnet", "created"):
            value = getattr(self, key)
            if value is not None:
                data[key] = value
        return data


def _field(value: object, pattern: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise _invalid()
    return value


def _account(sts: Any) -> str:
    return _field(sts.get_caller_identity()["Account"], r"[0-9]{12}")


def _rows(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = data[key]
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise _invalid()
    return rows


@dataclass(frozen=True)
class _Reader:
    region: str
    account: str
    client: Any
    kind: str

    @property
    def scope(self) -> str:
        return _digest(self.account, self.region)

    def _item(self, key: str, *identity: str) -> AWSResource:
        if not _valid(self.kind, key):
            raise _invalid()
        return AWSResource(
            kind=cast(Literal["ec2", "rds", "s3"], self.kind),
            region=self.region,
            scope=self.scope,
            id=key,
            fingerprint=_digest(key, *identity),
        )

    def _ec2(self, data: dict[str, Any]) -> Iterator[Observation]:
        for reservation in _rows(data, "Reservations"):
            if reservation["OwnerId"] != self.account:
                raise _invalid()
            for row in _rows(reservation, "Instances"):
                item = self._item(row["InstanceId"])
                status = _field(row["State"]["Name"], r"[a-z-]{1,32}")
                vpc = _field(row["VpcId"], "vpc-" + _NETWORK) if "VpcId" in row else None
                subnet = (
                    _field(row["SubnetId"], "subnet-" + _NETWORK) if "SubnetId" in row else None
                )
                if subnet and not vpc:
                    raise _invalid()
                yield Observation(item, status, vpc=vpc, subnet=subnet)

    def _rds(self, data: dict[str, Any]) -> Iterator[Observation]:
        for row in _rows(data, "DBInstances"):
            key = row["DBInstanceIdentifier"]
            item = self._item(key, _field(row["DbiResourceId"], r"db-[A-Za-z0-9]{1,64}"))
            arn = row["DBInstanceArn"].split(":", 5)
            if len(arn) != 6 or arn[2:] != ["rds", self.region, self.account, "db:" + key]:
                raise _invalid()
            status = _field(row["DBInstanceStatus"], r"[a-z0-9-]{1,64}")
            engine = _field(row["Engine"], r"[A-Za-z0-9._-]{1,64}")
            group = row.get("DBSubnetGroup")
            vpc = _field(group["VpcId"], "vpc-" + _NETWORK) if group else None
            yield Observation(item, status, engine=engine, vpc=vpc)

    def _s3(self, data: dict[str, Any]) -> Iterator[Observation]:
        for row in _rows(data, "Buckets"):
            date = row["CreationDate"]
            if (
                not isinstance(date, datetime)
                or date.tzinfo is None
                or row["BucketRegion"] != self.region
            ):
                raise _invalid()
            created = date.astimezone(UTC).isoformat()
            owner = _field(data["Owner"]["ID"], r"[A-Za-z0-9]{1,128}")
            yield Observation(self._item(row["Name"], owner, created), "listed", created=created)

    def pages(self, target: str | None) -> list[Observation]:
        if self.kind == "ec2":
            read, parse, cursor = self.client.describe_instances, self._ec2, "NextToken"
            args: dict[str, Any] = {"InstanceIds": [target]} if target else {"MaxResults": 100}
        elif self.kind == "rds":
            read, parse, cursor = self.client.describe_db_instances, self._rds, "Marker"
            args = {"DBInstanceIdentifier": target} if target else {"MaxRecords": 100}
        else:
            read, parse, cursor = self.client.list_buckets, self._s3, "ContinuationToken"
            args = {"BucketRegion": self.region, "MaxBuckets": 100}
            if target:
                args["Prefix"] = target
        seen: set[str] = set()
        rows: dict[str, Observation] = {}
        for _ in range(5):
            page = read(**args)
            for obs in parse(page):
                key = obs.item.id
                if key in rows or (target and key != target and self.kind != "s3"):
                    raise _invalid()
                rows[key] = obs
                if len(rows) > _LIMIT:
                    break
            if len(rows) > _LIMIT:
                break
            token = page.get(cursor)
            if not token:
                if target:
                    if target not in rows:
                        raise RefError("aws_missing", "AWS resource not found in this region.", 3)
                    return [rows[target]]
                return [rows[key] for key in sorted(rows)]
            if not isinstance(token, str) or token in seen or len(token) > 4096:
                raise _invalid()
            seen.add(token)
            args[cursor] = token
        raise RefError("aws_limit", "AWS query exceeded five pages or 500 resources. Pin by ID.", 6)


def _read(
    kind: str, region: str | None, target: str | None = None, saved: AWSResource | None = None
) -> list[Observation]:
    if kind not in KINDS or (target is not None and not _valid(kind, target)):
        raise RefError("invalid_aws", "Use aws:ec2:INSTANCE_ID, aws:rds:DB_NAME or aws:s3:BUCKET.")
    with _guard():
        from botocore.config import Config

        selected = region if region is not None else os.environ.get("AWS_REGION")
        sdk = _sdk(selected)
        try:
            location = TypeAdapter(AWSRegion).validate_python(
                selected if selected is not None else sdk.region_name
            )
        except ValidationError:
            raise RefError("aws_region", "Specify a valid AWS region with --region.") from None
        partition = sdk.get_partition_for_region(location)
        if location not in sdk.get_available_regions(kind, partition_name=partition):
            raise RefError("aws_region", "Select a region supported by the installed AWS SDK.")
        config = Config(
            connect_timeout=4,
            read_timeout=8,
            retries={"total_max_attempts": 1},
            ignore_configured_endpoint_urls=True,
            s3={"us_east_1_regional_endpoint": "regional"},
        )
        sts = sdk.client("sts", region_name=location, config=config)
        account = _account(sts)
        if saved and _digest(account, location) != saved.scope:
            raise RefError(
                "stale_context", "Switch back to the AWS account used for this alias.", 3
            )
        reader = _Reader(
            location, account, sdk.client(kind, region_name=location, config=config), kind
        )
        result = reader.pages(target)
        if _account(sts) != account:
            raise RefError("stale_context", "AWS account changed during the query.", 3)
        if saved and result[0].item.fingerprint != saved.fingerprint:
            raise RefError("stale_reference", "AWS identity changed. Review and pin it again.", 3)
        return result


def pin(value: str, region: str | None) -> Observation:
    kind, _, key = value.partition(":")
    return _read(kind, region, key)[0]


def listing(kind: str, region: str | None) -> list[Observation]:
    return _read(kind, region)


def validate(item: AWSResource) -> Observation:
    return _read(item.kind, item.region, item.id, item)[0]
