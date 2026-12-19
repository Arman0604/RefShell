"""Exercise the real SDK request contracts against stubbed, isolated responses."""

import os
import sys
from datetime import UTC, datetime, timedelta

import pytest

from refshell.adapters import aws
from refshell.graph import evidence

REGION = "ap-south-1"
ACCOUNT = "123456789012"
INSTANCE = "i-0123456789abcdef0"
VPC = "vpc-1234abcd"
SUBNET = "subnet-01234567"
BUCKET = "example-refshell"
CREATED = datetime(2026, 1, 1, tzinfo=UTC)


def ec2(identity=INSTANCE, owner=ACCOUNT, state="running"):
    return {
        "Reservations": [
            {
                "OwnerId": owner,
                "Instances": [
                    {
                        "InstanceId": identity,
                        "State": {"Name": state},
                        "VpcId": VPC,
                        "SubnetId": SUBNET,
                        "Tags": [{"Key": "private", "Value": "private-sentinel"}],
                    }
                ],
            }
        ]
    }


def rds(stamp="db-ABC123"):
    return {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "orders",
                "DbiResourceId": stamp,
                "Engine": "postgres",
                "DBInstanceArn": f"arn:aws:rds:{REGION}:{ACCOUNT}:db:orders",
                "DBInstanceStatus": "available",
                "DBSubnetGroup": {"VpcId": VPC},
                "MasterUsername": "private-sentinel",
            }
        ]
    }


def bucket(name=BUCKET, created=CREATED):
    return {
        "Buckets": [{"Name": name, "CreationDate": created, "BucketRegion": REGION}],
        "Owner": {"ID": "a" * 64},
    }


@pytest.fixture
def cloud(monkeypatch):
    boto3 = pytest.importorskip("boto3")
    from botocore.stub import Stubber

    def blocked(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr("botocore.httpsession.URLLib3Session.send", blocked)
    sdk = boto3.Session(
        aws_access_key_id="fixture", aws_secret_access_key="fixture", region_name=REGION
    )
    real_client = sdk.client
    clients = {}
    stubs = {}

    def expect(kind, payload, args=None, *, account=ACCOUNT, after=ACCOUNT, page=False, end=True):
        for name in ("sts", kind):
            if name not in clients:
                clients[name] = real_client(name)
                stubs[name] = Stubber(clients[name])
                stubs[name].activate()
        if not page:
            stubs["sts"].add_response("get_caller_identity", {"Account": account}, {})
        if payload is None:
            return
        op = {"ec2": "describe_instances", "rds": "describe_db_instances", "s3": "list_buckets"}[
            kind
        ]
        if args is None:
            args = {
                "ec2": {"InstanceIds": [INSTANCE]},
                "rds": {"DBInstanceIdentifier": "orders"},
                "s3": {"MaxBuckets": 100, "BucketRegion": REGION, "Prefix": BUCKET},
            }[kind]
        if isinstance(payload, str):
            stubs[kind].add_client_error(op, payload, "private-sentinel", expected_params=args)
            return
        stubs[kind].add_response(op, payload, args)
        if end:
            stubs["sts"].add_response("get_caller_identity", {"Account": after}, {})

    def client(name, *, region_name, config):
        assert region_name == REGION and config.ignore_configured_endpoint_urls
        assert config.retries["total_max_attempts"] == 1
        assert config.connect_timeout <= 5 and config.read_timeout <= 10
        return clients[name]

    monkeypatch.setattr(sdk, "client", client)
    monkeypatch.setattr(aws, "_sdk", lambda region: sdk)
    yield expect
    for stub in stubs.values():
        stub.assert_no_pending_responses()
        stub.deactivate()


def test_saved_ec2_scope_and_privacy(ref, cloud, isolated_home, monkeypatch):
    cloud("ec2", ec2())
    row = ref("pin", "aws:ec2:" + INSTANCE, "--region", REGION, "--as", "web")
    assert row["id"] == INSTANCE and row["status"] == "running"
    assert row["subnet"] == SUBNET and row["vpc"] == VPC
    assert "private-sentinel" not in str(row) and ACCOUNT not in str(row)
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    cloud("ec2", ec2(state="stopped"))
    assert ref("show", "@web.status")["value"] == "stopped"
    cloud("ec2", None, account="111111111111")
    assert ref("inspect", "@web", status=3) == "stale_context"
    cloud("ec2", ec2(), after="111111111111")
    assert ref("inspect", "@web", status=3) == "stale_context"
    raw = (isolated_home / "store" / "refshell.sqlite3").read_bytes()
    assert b"private-sentinel" not in raw and ACCOUNT.encode() not in raw


def test_live_pages_local_snapshot_and_no_implicit_cloud(ref, cloud, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    cloud("ec2", {**ec2(), "NextToken": "second"}, {"MaxResults": 100}, end=False)
    cloud("ec2", ec2("i-00000000"), {"MaxResults": 100, "NextToken": "second"}, page=True)
    result = ref("select", "--type", "ec2", "--name", "i-*", "--save", "fleet")
    assert [i["id"] for i in result["items"]] == ["i-00000000", INSTANCE]
    cloud("ec2", ec2())
    ref("pin", "@fleet[1]", "--as", "web")
    monkeypatch.setattr(aws, "_sdk", lambda *_: pytest.fail("unexpected AWS access"))
    ref("list")
    ref("doctor")
    ref("tag", "@web", "#prod")
    assert ref("find", "--tag", "#prod")["items"][0]["status"] == "stored"
    assert ref("select", "--type", "ec2", "--from", "@fleet")["items"][1]["id"] == INSTANCE
    assert ref("inspect", "@fleet")["items"][1]["status"] == "stored"
    ref("graph", "discover", "--no-runtime")
    assert ref("restart", "@web", "--dry-run", status=2) == "incompatible_members"
    assert ref("ask", "web details", status=2) == "explicit_aws"


def test_rds_replacement_and_bucket_prefix(ref, cloud):
    cloud("rds", rds())
    data = ref("pin", "aws:rds:orders", "--as", "db")
    assert data["engine"] == "postgres" and "private-sentinel" not in str(data)
    cloud("rds", rds("db-NEW"))
    assert ref("inspect", "@db", status=3) == "stale_reference"
    cloud("s3", bucket(BUCKET + "-other"), end=False)
    assert ref("pin", "aws:s3:" + BUCKET, status=3) == "aws_missing"
    cloud("s3", bucket())
    data = ref("pin", "aws:s3:" + BUCKET, "--as", "files")
    assert data["created"] == CREATED.isoformat()
    cloud("s3", bucket(created=CREATED + timedelta(days=1)))
    assert ref("show", "@files.id", status=3) == "stale_reference"


def test_graph_and_atomic_failure(ref, cloud, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    resources = [("ec2", INSTANCE, ec2()), ("rds", "orders", rds()), ("s3", BUCKET, bucket())]
    scan = ["graph", "discover", "--no-runtime"]
    for kind, key, data in resources:
        cloud(kind, data)
        ref("pin", f"aws:{kind}:{key}", "--as", kind)
        scan.extend(["--aws", "@" + kind])
    for kind, _, data in resources:
        cloud(kind, data)
    graph = ref(*scan, "--aws", "@ec2")
    assert len([n for n in graph["nodes"] if n["kind"] == "aws_vpc"]) == 1
    deps = ref("dependencies", "@ec2")["items"]
    assert [(r["kind"], r["distance"]) for r in deps] == [("aws_subnet", 1), ("aws_vpc", 2)]
    assert ref("dependencies", "@s3")["items"] == []
    alias = deps[1]["aliases"][0]
    assert {r["kind"] for r in ref("dependents", alias)["items"]} == {"ec2", "rds", "aws_subnet"}
    assert ref("show", alias + ".id")["value"] == VPC
    assert ref(*scan, "--aws", alias, status=2) == "expected_aws"
    cloud("ec2", "UnauthorizedOperation")
    assert ref(*scan, status=4) == "aws_denied"
    assert ref("graph", "show") == graph
    later = evidence.now() + timedelta(minutes=6)
    monkeypatch.setattr(evidence, "now", lambda: later)
    assert ref("dependents", alias)["count"] == 0


@pytest.mark.parametrize(
    ("kind", "response", "args", "expected"),
    [
        ("s3", bucket(), {"MaxBuckets": 100, "BucketRegion": REGION}, BUCKET),
        ("rds", rds(), {"MaxRecords": 100}, "orders"),
    ],
)
def test_service_listing(ref, cloud, kind, response, args, expected):
    cloud(kind, response, args)
    assert ref("select", "--type", kind, "--region", REGION)["items"][0]["id"] == expected
    assert not ref("list")["items"]


@pytest.mark.parametrize(
    ("response", "error", "code"),
    [
        ("AccessDenied", "aws_denied", 4),
        ("InvalidInstanceID.NotFound", "aws_missing", 3),
        ("RequestExpired", "aws_unavailable", 4),
        (ec2("i-aaaaaaaa"), "aws_response", 4),
        (ec2(owner="111111111111"), "aws_response", 4),
        ({"Reservations": []}, "aws_missing", 3),
    ],
)
def test_errors(ref, cloud, response, error, code):
    cloud("ec2", response, end=False)
    assert ref("pin", "aws:ec2:" + INSTANCE, status=code) == error
    assert ref("list")["items"] == []


def test_limit_and_no_partial_save(ref, cloud):
    for n in range(5):
        args = {"MaxRecords": 100}
        if n:
            args["Marker"] = str(n)
        cloud("rds", {"DBInstances": [], "Marker": str(n + 1)}, args, page=bool(n), end=False)
    assert ref("select", "--type", "rds", "--save", "dbs", status=6) == "aws_limit"
    assert ref("list")["items"] == []


def test_reject_unknown_targets_and_flags_before_sdk(ref, monkeypatch):
    monkeypatch.setattr(aws, "_sdk", lambda *_: pytest.fail("unexpected AWS access"))
    for value in ("ec2:i-1234", "s3:../../etc", "ec2:--dry-run", "rds:-x", "iam:admin"):
        assert ref("pin", "aws:" + value, status=2) == "invalid_aws"
    assert ref("select", "--type", "file", "--region", REGION, status=2) == "aws_region"
    assert ref("pin", ".", "--region", REGION, status=2) == "aws_region"


def test_missing_optional_sdk(ref, monkeypatch):
    assert os.environ["AWS_EC2_METADATA_DISABLED"] == "true"
    monkeypatch.setitem(sys.modules, "botocore.exceptions", None)
    assert ref("select", "--type", "s3", "--region", REGION, status=4) == "missing_aws"


def test_sdk_region_and_credentials(ref, monkeypatch):
    pytest.importorskip("boto3")
    monkeypatch.setattr(
        "botocore.httpsession.URLLib3Session.send",
        lambda *_: pytest.fail("Unexpected network request"),
    )
    monkeypatch.setenv("BOTO_CONFIG", os.environ["AWS_CONFIG_FILE"])
    assert ref("select", "--type", "ec2", status=2) == "aws_region"
    assert ref("select", "--type", "ec2", "--region", "bad", status=2) == "aws_region"
    assert ref("select", "--type", "ec2", "--region", REGION, status=4) == "aws_credentials"


def test_s3_pages_and_wrong_region(ref, cloud):
    args = {"MaxBuckets": 100, "BucketRegion": REGION}
    cloud("s3", {**bucket(), "ContinuationToken": "next"}, args, end=False)
    cloud("s3", bucket("example-two"), {**args, "ContinuationToken": "next"}, page=True)
    assert len(ref("select", "--type", "s3")["items"]) == 2
    wrong = bucket()
    wrong["Buckets"][0]["BucketRegion"] = "us-east-1"
    cloud("s3", wrong, end=False)
    assert ref("pin", "aws:s3:" + BUCKET, status=4) == "aws_response"


def test_natural_provider_requests(cloud, tmp_path, monkeypatch):
    from refshell.adapters import filesystem as fs
    from refshell.console import Output
    from refshell.core.config import load_settings
    from refshell.core.references import References
    from refshell.interactive.dispatch import dispatch
    from refshell.interactive.session import State

    state = State(fs.local(tmp_path))
    refs = References(load_settings())
    monkeypatch.setattr(Output, "interactive", lambda *_: True)
    reviewed = []
    monkeypatch.setattr(
        Output, "confirm_files", lambda self, q, lines: reviewed.append(lines) is None
    )
    cloud("ec2", ec2())
    cloud("ec2", ec2())
    assert dispatch(f"save AWS EC2 instance {INSTANCE} in {REGION} as machine", state, refs) == 0
    assert refs.store.alias_target("machine")
    assert dispatch("inspect AWS resource @machine", state, refs) == 0
    assert len(reviewed) == 2
