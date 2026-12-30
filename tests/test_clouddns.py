"""Tests for both API clients."""

import copy
import itertools
import json
from io import BytesIO

import pytest
import requests

from nc_dnsapi import APIError, Client, CloudDNSClient, DNSRecord, RecordNotFoundError


class FakeAPI:
    """In-memory REST API whose record ids change with every revision."""

    def __init__(self):
        self.ids = itertools.count(1)
        self.zone = [
            {
                "name": "@",
                "type": "NS",
                "rdata": "root-dns.netcup.net.",
                "ttl": None,
                "immutable": True,
            },
            {
                "name": "@",
                "type": "MX",
                "rdata": "10 mail.example.com.",
                "ttl": 300,
                "immutable": False,
            },
            {"name": "www", "type": "A", "rdata": "192.0.2.1", "ttl": 300, "immutable": False},
            {
                "name": "txt",
                "type": "TXT",
                "rdata": '"hello world"',
                "ttl": 300,
                "immutable": False,
            },
        ]
        self.drafts = {}
        self.commits = 0
        self.fail_changeset = False

    def handle(self, method, path, params, data):
        if path == "domain":
            pages = {
                1: [{"id": 1, "fqdn": "my-example.com", "isDnsManaged": False}],
                2: [{"id": 2, "fqdn": "example.com", "isDnsManaged": True}],
            }
            page = params["page"]
            return pages[page], {"pagination": {"nextPage": page + 1 if page < 2 else None}}

        parts = path.split("/")
        assert parts[:4] == ["domain", "2", "dns", "revision"]
        if len(parts) == 4:
            draft = "rev{}".format(next(self.ids))
            self.drafts[draft] = [
                dict(r, identifier="rec{}".format(next(self.ids))) for r in copy.deepcopy(self.zone)
            ]
            return {"identifier": draft}, None

        draft = parts[4]
        action = (method,) + tuple(parts[5:6])
        if action == ("DELETE",):
            del self.drafts[draft]
            return None, None
        if action == ("GET", "record"):
            return self.drafts[draft], {}
        if action == ("DELETE", "record"):
            before = len(self.drafts[draft])
            self.drafts[draft] = [r for r in self.drafts[draft] if r["identifier"] != parts[6]]
            assert len(self.drafts[draft]) == before - 1
            return None, None
        if action == ("POST", "changeset"):
            if self.fail_changeset:
                return "invalidRecord", "error"
            for r in data["create"]:
                assert r["type"] != "TXT" or r["rdata"].startswith('"'), "TXT must be quoted"
                assert r["type"] != "TXT" or all(len(s) <= 255 for s in r["rdata"].split('"'))
            self.drafts[draft] += [
                dict(r, identifier="rec{}".format(next(self.ids)), immutable=False)
                for r in data["create"]
            ]
            return {}, None
        if action == ("POST", "commit"):
            self.zone = [
                {k: v for k, v in r.items() if k != "identifier"} for r in self.drafts.pop(draft)
            ]
            self.commits += 1
            return {}, None
        raise AssertionError((method, path))


@pytest.fixture
def server(monkeypatch):
    fake = FakeAPI()

    def request(session, method, url, params=None, json=None, timeout=None, **kwargs):
        assert session.headers["Authorization"] == "Bearer key"
        prefix = "https://api.netcup.com/v1/"
        assert url.startswith(prefix)
        result, meta = fake.handle(method, url[len(prefix) :], params, json)
        if meta == "error":
            return response(
                400, {"success": False, "errors": [{"code": result, "message": "Failed"}]}
            )
        return response(200, {"success": True, "errors": [], "meta": meta, "result": result})

    monkeypatch.setattr(requests.Session, "request", request)
    yield fake
    assert not fake.drafts, "draft was not discarded"


def response(status, body):
    r = requests.Response()
    r.status_code = status
    r._content = json.dumps(body).encode()
    return r


@pytest.fixture
def api(server):
    with CloudDNSClient("key") as client:
        yield client


def test_read(api, server):
    ns, mx, a, txt = api.dns_records("example.com")
    assert (mx.priority, mx.destination, mx.ttl) == ("10", "mail.example.com", 300)
    assert txt.destination == "hello world"
    assert server.commits == 0


@pytest.mark.parametrize(
    "record",
    [
        DNSRecord("@", "MX", "mail.example.com", priority=10),
        DNSRecord("@", "MX", "mail.example.com.", priority="10"),
        DNSRecord("WWW", "A", "192.0.2.1"),
        DNSRecord("txt", "TXT", '"hello world"'),
    ],
)
def test_exists(api, record):
    assert api.dns_record_exists("example.com", record)


@pytest.mark.parametrize(
    "record,rdata",
    [
        (DNSRecord("x", "CNAME", "www.example.com"), "www.example.com."),
        (DNSRecord("x", "CNAME", "www"), "www"),
        (DNSRecord("x", "SRV", "5 443 svc.example.com", priority=1), "1 5 443 svc.example.com."),
        (DNSRecord("x", "SRV", "1 5 443 svc.example.com."), "1 5 443 svc.example.com."),
        (DNSRecord("x", "TXT", "v=spf1 -all"), '"v=spf1 -all"'),
        (DNSRecord("x", "TXT", '"v=spf1 -all"'), '"v=spf1 -all"'),
        (DNSRecord("x", "TXT", '"a" "b"'), '"a" "b"'),
        (DNSRecord("x", "TXT", 'a "b" \\c'), r'"a \"b\" \\c"'),
        (DNSRecord("x", "TXT", "a" * 300), '"{}" "{}"'.format("a" * 255, "a" * 45)),
        (DNSRecord("x", "TXT", '"{}"'.format("a" * 300)), '"{}" "{}"'.format("a" * 255, "a" * 45)),
        (DNSRecord("x", "CAA", '0 issue "letsencrypt.org"'), '0 issue "letsencrypt.org"'),
    ],
)
def test_add(api, server, record, rdata):
    result = api.add_dns_record("example.com", record)
    assert len(result) == 5
    assert (server.zone[-1]["rdata"], server.zone[-1]["ttl"]) == (rdata, 3600)
    assert api.dns_record_exists("example.com", record)


@pytest.mark.parametrize(
    "text,rdata",
    [
        ("a" * 300, '"{}" "{}"'.format("a" * 200, "a" * 100)),
        ("\u00fc", r'"\195\188"'),
    ],
)
def test_text_in_other_notation_exists(api, server, text, rdata):
    server.zone.append({"name": "x", "type": "TXT", "rdata": rdata, "ttl": 300})
    assert api.dns_record_exists("example.com", DNSRecord("x", "TXT", text))


def test_update_keeps_ttl(api, server):
    record = api.dns_record("example.com", DNSRecord("www", "A", "192.0.2.1"))
    record.destination = "192.0.2.2"
    record.ttl = None
    api.update_dns_record("example.com", record)
    assert [(r["rdata"], r["ttl"]) for r in server.zone if r["type"] == "A"] == [("192.0.2.2", 300)]


def test_update_unchanged_is_no_commit(api, server):
    api.update_dns_records("example.com", api.dns_records("example.com"))
    assert server.commits == 0


def test_delete(api, server):
    record = api.dns_record("example.com", DNSRecord("www", "A", "192.0.2.1"))
    api.delete_dns_record("example.com", record)
    assert "A" not in [r["type"] for r in server.zone]
    api.delete_dns_record("example.com", DNSRecord("@", "MX", "mail.example.com", priority=10))
    assert "MX" not in [r["type"] for r in server.zone]


def test_delete_unknown(api):
    record = DNSRecord("www", "A", "192.0.2.1", id="108125")
    assert api.delete_dns_record("example.com", record) == []
    with pytest.raises(RecordNotFoundError):
        api.delete_dns_record("example.com", record, ignore_unknown=False)


def test_immutable(api, server):
    with pytest.raises(ValueError):
        api.delete_dns_record("example.com", DNSRecord("@", "NS", "root-dns.netcup.net"))
    assert server.commits == 0


def test_failed_change_is_not_published(api, server):
    before = copy.deepcopy(server.zone)
    server.fail_changeset = True
    record = api.dns_record("example.com", DNSRecord("www", "A", "192.0.2.1"))
    record.destination = "invalid"
    with pytest.raises(APIError) as error:
        api.update_dns_record("example.com", record)
    assert error.value.codes == ["invalidRecord"]
    assert server.zone == before


def test_domain_errors(api):
    with pytest.raises(APIError, match="not managed by CloudDNS"):
        api.dns_records("my-example.com")
    with pytest.raises(APIError, match="not found"):
        api.dns_records("other.com")


def test_legacy_client_does_not_send_ttl(monkeypatch):
    sent = []

    def post(url, data, **kwargs):
        sent.append(json.loads(data))
        return response(
            200, {"status": "success", "responsedata": {"apisessionid": "s", "dnsrecords": []}}
        )

    monkeypatch.setattr(requests, "post", post)
    Client(1, "key", "password").add_dns_record(
        "example.com", DNSRecord("www", "A", "192.0.2.1", ttl=300)
    )
    record = sent[-1]["param"]["dnsrecordset"]["dnsrecords"][0]
    assert sorted(record) == [
        "deleterecord",
        "destination",
        "hostname",
        "id",
        "priority",
        "state",
        "type",
    ]


@pytest.fixture
def redirects(monkeypatch):
    """Answer each request with a redirect and record the requests."""
    sent = []

    def send(adapter, request, **kwargs):
        sent.append(request)
        result = requests.Response()
        result.status_code = 307
        result.headers["Location"] = "http://other.example/"
        result.url = request.url
        result.request = request
        result.raw = BytesIO()
        return result

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return sent


def test_redirect_is_not_followed(redirects):
    with pytest.raises(APIError, match="redirected"):
        CloudDNSClient("key").dns_records("example.com")
    with pytest.raises(Exception, match="redirected"):
        Client(1, "key", "password")
    assert [r.url.split("/")[2] for r in redirects] == ["api.netcup.com", "ccp.netcup.net"]


def test_netrc_does_not_replace_key(redirects, tmp_path, monkeypatch):
    netrc = tmp_path / "netrc"
    netrc.write_text("machine api.netcup.com login other password other\n")
    monkeypatch.setenv("NETRC", str(netrc))
    with pytest.raises(APIError):
        CloudDNSClient(" key\n").dns_records("example.com")
    assert redirects[0].headers["Authorization"] == "Bearer key"


@pytest.mark.parametrize("key", ["", "sec\nret", "secr\u00e4t"])
def test_invalid_key_is_not_shown(key):
    with pytest.raises(ValueError) as error:
        CloudDNSClient(key)
    assert str(error.value) == "API key is empty or contains invalid characters"
