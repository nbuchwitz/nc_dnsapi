"""API wrapper for the netcup DNS APIs."""

import json
import re
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Set, Tuple, Union

import requests

name = "nc_dns"


class DNSZone:
    """Settings of a zone, only available in the legacy API."""

    def __init__(
        self,
        name: str,
        ttl: Union[int, str],
        serial: Union[int, str],
        refresh: Union[int, str],
        retry: Union[int, str],
        expire: Union[int, str],
        dnssecstatus: Union[bool, str],
    ) -> None:
        self.name = name
        self.ttl = ttl
        self.serial = serial
        self.refresh = refresh
        self.retry = retry
        self.expire = expire
        self.dnssecstatus = dnssecstatus

    def __str__(self) -> str:
        """Show all settings."""
        return str(self.__dict__)

    def __eq__(self, other: object) -> bool:
        """Compare all settings."""
        return self.__dict__ == other.__dict__


class DNSRecord:
    """Record of a zone."""

    __valid_types = [
        "A",
        "AAAA",
        "MX",
        "CNAME",
        "CAA",
        "SRV",
        "TXT",
        "TLSA",
        "NS",
        "DS",
        "OPENPGPKEY",
        "SMIMEA",
        "SSHFP",
    ]

    def __init__(
        self, hostname: str, type: str, destination: str, **kwargs: Union[int, str, bool, None]
    ) -> None:
        self.hostname = hostname
        self.type = type.upper()
        self.destination = destination
        self.priority = kwargs.get("priority", None)
        self.id = kwargs.get("id", None)
        # Only supported by CloudDNSClient
        self.ttl = kwargs.get("ttl", None)
        self.deleterecord = kwargs.get("deleterecord", False)
        self.state = True

        if self.type not in self.__valid_types:
            raise TypeError("Invalid record type: {}".format(self.type))

    def __str__(self) -> str:
        """Show all values which are set."""
        return "{}({})".format(
            self.__class__.__name__,
            ", ".join("{}={!r}".format(k, v) for k, v in self.__dict__.items() if v is not None),
        )

    __repr__ = __str__

    def __eq__(self, other: object) -> bool:
        """Compare the values, and the ids if both records have one."""
        if not isinstance(other, DNSRecord):
            return False

        result = (
            self.hostname == other.hostname
            and self.destination == other.destination
            and self.type == other.type
        )

        if self.type == "MX" and other.type == self.type and self.priority:
            result = result and int(self.priority) == int(other.priority)

        if self.id and other.id:
            result = result and self.id == other.id

        return result


class Client:
    """Client for the legacy API, which does not manage CloudDNS domains."""

    __endpoint = "https://ccp.netcup.net/run/webservice/servers/endpoint.php?JSON"
    __api_session_id = None

    def request(self, action: str, **kwargs: Dict[str, Any]) -> Union[Dict[str, Any], List]:
        """Send a request and return the decoded response."""
        params = kwargs.get("params", {})
        params.update(
            {
                "apikey": self.__api_key,
                "customernumber": self.__customer,
            }
        )

        if "apipassword" not in params and not self.__api_session_id:
            raise Exception("Request was called on closed connection")

        if self.__api_session_id:
            params.update({"apisessionid": self.__api_session_id})

        response = requests.post(
            self.__endpoint,
            data=json.dumps({"action": action, "param": params}),
            timeout=self.__api_timeout,
            # The request contains the credentials
            allow_redirects=False,
        )

        if response.is_redirect:
            raise Exception("API request was redirected")

        if response.ok:
            data = response.json()

            if data["status"] == "success":
                return data
            elif data["statuscode"] == 5029:
                # empty dns zone
                return []
            else:
                exception_message = f"{data['longmessage']} ({data['statuscode']})"
                if data["statuscode"] == 4013 and action == "login":
                    exception_message += (
                        ". This error occured during login and is usually "
                        "caused by wrong API credentials. Please check the provided values."
                    )

                raise Exception(exception_message)
        else:
            raise Exception(f"{response.reason} ({response.status_code})")

    def logout(self) -> None:
        """End the session."""
        self.request("logout")
        self.__api_session_id = None

    def login(self) -> None:
        """Start a session."""
        data = self.request("login", params={"apipassword": self.__api_password})
        self.__api_session_id = data["responsedata"]["apisessionid"]

    def add_dns_record(self, domain: str, record: DNSRecord) -> List[DNSRecord]:
        """Add a record."""
        return self.update_dns_records(domain, [record])

    def update_dns_record(self, domain: str, record: DNSRecord) -> List[DNSRecord]:
        """Update the record with the same id."""
        if not record.id:
            raise ValueError("Missing id of record to update")

        return self.update_dns_records(domain, [record])

    def update_dns_records(self, domain: str, records: Sequence[DNSRecord]) -> List[DNSRecord]:
        """Add, update or delete records."""
        if not all(isinstance(r, DNSRecord) for r in records):
            raise TypeError("Record has to be instance of DNSRecord")

        data = self.request(
            "updateDnsRecords",
            params={
                "domainname": domain,
                "dnsrecordset": {
                    "dnsrecords": [
                        {k: v for k, v in record.__dict__.items() if k != "ttl"}
                        for record in records
                    ]
                },
            },
        )

        if "responsedata" not in data:
            return []

        return [DNSRecord(**r) for r in data["responsedata"]["dnsrecords"]]

    def dns_record_exists(self, domain: str, record: DNSRecord) -> bool:
        """Tell whether the zone contains the record."""
        return record in self.dns_records(domain)

    def dns_record(self, domain: str, record: DNSRecord) -> Optional[DNSRecord]:
        """Return the matching record of the zone, or None."""
        records = self.dns_records(domain)

        for r in records:
            if record == r:
                return r

        return None

    def delete_dns_record(
        self, domain: str, record: DNSRecord, ignore_unknown: bool = True
    ) -> List[DNSRecord]:
        """Delete the record with the same id."""
        if not record or not record.id:
            raise ValueError("Missing id of record to update")

        record.deleterecord = True

        try:
            return self.update_dns_records(domain, [record])
        except Exception as ex:
            if not ignore_unknown:
                raise ex
            else:
                return []

    def delete_dns_records(self, domain: str, records: Sequence[DNSRecord]) -> List[DNSRecord]:
        """Delete the records with the same ids."""
        for r in records:
            r.deleterecord = True

        return self.update_dns_records(domain, records)

    def dns_records(self, domain: str) -> List[DNSRecord]:
        """Return all records of the zone."""
        data = self.request("infoDnsRecords", params={"domainname": domain})

        if "responsedata" not in data:
            return []

        return [DNSRecord(**r) for r in data["responsedata"]["dnsrecords"]]

    def update_dns_zone(self, domain: str, zone: DNSZone) -> None:
        """Update the settings of the zone."""
        if not isinstance(zone, DNSZone):
            raise TypeError("Zone has to be instance of DNSZone")

        self.request("updateDnsZone", params={"domainname": domain, "dnszone": zone.__dict__})

    def dns_zone(self, domain: str) -> DNSZone:
        """Return the settings of the zone."""
        data = self.request("infoDnsZone", params={"domainname": domain})
        return DNSZone(**data["responsedata"])

    def __init__(self, customer: int, api_key: str, api_password: str, timeout: float = 5) -> None:
        self.__customer = customer
        self.__api_key = api_key
        self.__api_password = api_password
        self.__api_timeout = timeout

        self.login()

    def __enter__(self) -> "Client":
        """Return the client, which already has a session."""
        return self

    def __exit__(self, *args: object) -> None:
        """End the session."""
        self.logout()


class APIError(Exception):
    """Error of the REST API. The error codes, e.g. authenticationError, are in codes."""

    def __init__(self, message: str, codes: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.codes = list(codes)


class RecordNotFoundError(Exception):
    """The zone does not contain the record."""


def _fqdn(target: str) -> str:
    """Add the trailing dot to a full hostname."""
    # Single labels and "@" are relative to the zone
    return target + "." if "." in target and not target.endswith(".") else target


def _txt_strings(text: str) -> List[List[str]]:
    """Split a text into its strings, and those into characters and escape sequences."""
    if re.fullmatch(r'"(?:[^"\\]|\\.)*"(?:\s*"(?:[^"\\]|\\.)*")*', text):
        strings = re.findall(r'"((?:[^"\\]|\\.)*)"', text)
    else:
        strings = [re.sub(r'(["\\])', r"\\\1", text)]

    return [re.findall(r"\\(?:[01]\d\d|2[0-4]\d|25[0-5]|.)|[^\\]", s) for s in strings]


def _txt_bytes(char: str) -> bytes:
    """Decode a character or escape sequence."""
    if len(char) == 4:
        return bytes([int(char[1:])])
    return char[-1].encode()


def _txt_rdata(text: str) -> str:
    """Quote a text and split it into strings of at most 255 bytes, the limit of DNS."""
    result = []

    for chars in _txt_strings(text):
        chunk, size = "", 0
        for char in chars:
            length = len(_txt_bytes(char))
            if size + length > 255:
                result.append(chunk)
                chunk, size = "", 0
            chunk += char
            size += length
        result.append(chunk)

    return " ".join('"{}"'.format(chunk) for chunk in result)


def _to_rdata(record: DNSRecord) -> str:
    """Convert priority and destination to the zone file format of the REST API."""
    destination = str(record.destination).strip()

    if record.type == "TXT":
        return _txt_rdata(destination)

    if record.type in ("CNAME", "NS"):
        return _fqdn(destination)

    if record.type in ("MX", "SRV"):
        fields = destination.split()
        if len(fields) == (1 if record.type == "MX" else 3):
            if record.priority in (None, ""):
                raise ValueError("Missing priority of {} record".format(record.type))
            fields.insert(0, str(record.priority))
        fields[-1] = _fqdn(fields[-1])
        return " ".join(fields)

    return destination


def _from_api(data: Dict[str, Any]) -> DNSRecord:
    """Convert a record of the REST API."""
    destination = data["rdata"]
    priority = None

    if data["type"] in ("MX", "SRV"):
        priority, destination = destination.split(None, 1)
    if data["type"] in ("MX", "SRV", "CNAME", "NS") and len(destination) > 1:
        destination = re.sub(r"\.$", "", destination)

    record = DNSRecord(
        data["name"],
        data["type"],
        destination,
        priority=priority,
        id=data["identifier"],
        ttl=data.get("ttl"),
    )
    if record.type == "TXT":
        # Keep the quotes of texts with several strings or escaped characters
        match = re.fullmatch(r'"([^"\\]*)"', destination)
        record.destination = match[1] if match else destination

    return record


def _record_key(record: DNSRecord) -> Tuple[str, str, str]:
    """Get the values which identify a record without its id."""
    rdata = _to_rdata(record)
    if record.type == "TXT":
        # The API may split or escape a text differently
        rdata = b"".join(_txt_bytes(c) for s in _txt_strings(rdata) for c in s).decode("latin-1")

    return record.hostname.lower(), record.type, rdata


def _pagination(data: Dict[str, Any]) -> Dict[str, Any]:
    return (data.get("meta") or {}).get("pagination") or {}


class CloudDNSClient:
    """Client for the netcup REST API, which only manages CloudDNS domains.

    The changes of a call are made in a draft of the zone and published at once.
    """

    __endpoint = "https://api.netcup.com/v1/"
    DEFAULT_TTL = 3600

    def __init__(self, api_key: str, timeout: float = 30) -> None:
        api_key = api_key.strip()
        # requests shows invalid headers in its error message
        if not api_key or not api_key.isascii() or not api_key.isprintable():
            raise ValueError("API key is empty or contains invalid characters")

        self.__api_timeout = timeout
        self.__session = requests.Session()
        self.__session.headers["Authorization"] = "Bearer {}".format(api_key)
        # Keep ~/.netrc from replacing the API key
        self.__session.auth = lambda request: request
        self.__domain_ids: Dict[str, int] = {}
        # Values by domain and id, to find records whose id differs in another revision
        self.__known: Dict[Tuple[str, str], Tuple[str, str, str]] = {}

    def __enter__(self) -> "CloudDNSClient":
        """Return the client."""
        return self

    def __exit__(self, *args: object) -> None:
        """Close the connection."""
        self.close()

    def close(self) -> None:
        """Close the connection."""
        self.__session.close()

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Send a request and return the decoded response, which is empty without content."""
        response = self.__session.request(
            method,
            self.__endpoint + path,
            params=params,
            json=data,
            timeout=self.__api_timeout,
            allow_redirects=False,
        )

        if response.is_redirect:
            raise APIError("API request was redirected")

        if response.status_code == 204:
            return {}

        try:
            body = response.json()
        except ValueError:
            body = None

        if not isinstance(body, dict):
            raise APIError(
                "Unexpected response: {} ({})".format(response.reason, response.status_code)
            )

        if not response.ok or not body.get("success"):
            errors = body.get("errors") or []
            message = ", ".join("{} ({})".format(e.get("message"), e.get("code")) for e in errors)
            raise APIError(
                message or "{} ({})".format(response.reason, response.status_code),
                [e.get("code") for e in errors],
            )

        return body

    @staticmethod
    def __normalize_domain(domain: str) -> str:
        return domain.rstrip(".").encode("idna").decode("ascii").lower()

    def __domains(self, name: str) -> Iterator[Dict[str, Any]]:
        """Get the domains found for a name. They may include other domains of the account."""
        page = 1
        while page:
            data = self.request("GET", "domain", params={"fqdn": name, "page": page})
            yield from data["result"]

            next_page = _pagination(data).get("nextPage") or 0
            page = next_page if next_page > page else 0

    def __domain_id(self, domain: str) -> int:
        name = self.__normalize_domain(domain)

        if name not in self.__domain_ids:
            for entry in self.__domains(name):
                if self.__normalize_domain(entry["fqdn"]) == name:
                    break
            else:
                raise APIError(f"Domain {domain} not found", ["resourceDoesNotExist"])

            if not entry["isDnsManaged"]:
                raise APIError(f"{domain} is not managed by CloudDNS, use Client instead")
            self.__domain_ids[name] = entry["id"]

        return self.__domain_ids[name]

    def __read(self, domain: str, revision: str) -> Tuple[List[DNSRecord], Set[str]]:
        """Get the records of a revision and the ids of those which cannot be changed."""
        data = self.request("GET", revision + "/record")

        # The endpoint has no paging parameters
        if (_pagination(data).get("totalEntries") or 0) > len(data["result"]):
            raise APIError("Incomplete list of records for {}".format(domain))

        records = [_from_api(r) for r in data["result"]]
        name = self.__normalize_domain(domain)
        self.__known.update({(name, r.id): _record_key(r) for r in records})
        immutable = {r["identifier"] for r in data["result"] if r.get("immutable")}

        return records, immutable

    @contextmanager
    def __draft(self, domain: str) -> Iterator[Dict[str, Any]]:
        """Create a draft and discard it, unless the caller sets draft["committed"]."""
        path = "domain/{}/dns/revision".format(self.__domain_id(domain))
        revision = self.request("POST", path)["result"]["identifier"]
        draft = {"path": "{}/{}".format(path, revision), "committed": False}

        try:
            yield draft
        finally:
            if not draft["committed"]:
                try:
                    self.request("DELETE", draft["path"])
                except (APIError, requests.RequestException):
                    # Do not hide the original error
                    pass

    def __find(self, domain: str, records: List[DNSRecord], record: DNSRecord) -> DNSRecord:
        if record.id:
            for r in records:
                if r.id == record.id:
                    return r
            key = self.__known.get((self.__normalize_domain(domain), record.id))
        else:
            key = _record_key(record)

        for r in records:
            if _record_key(r) == key:
                return r

        raise RecordNotFoundError("Record not found in {}: {}".format(domain, record))

    def dns_records(self, domain: str) -> List[DNSRecord]:
        """Return all records of the zone."""
        with self.__draft(domain) as draft:
            return self.__read(domain, draft["path"])[0]

    def dns_record(self, domain: str, record: DNSRecord) -> Optional[DNSRecord]:
        """Return the record with the same hostname, type and destination, or None."""
        key = _record_key(record)

        for r in self.dns_records(domain):
            if _record_key(r) == key:
                return r

        return None

    def dns_record_exists(self, domain: str, record: DNSRecord) -> bool:
        """Tell whether the zone contains the record."""
        return self.dns_record(domain, record) is not None

    def add_dns_record(self, domain: str, record: DNSRecord) -> List[DNSRecord]:
        """Add a record."""
        return self.update_dns_records(domain, [record])

    def update_dns_record(self, domain: str, record: DNSRecord) -> List[DNSRecord]:
        """Replace the record with the same id."""
        if not record.id:
            raise ValueError("Missing id of record to update")

        return self.update_dns_records(domain, [record])

    def delete_dns_record(
        self, domain: str, record: DNSRecord, ignore_unknown: bool = True
    ) -> List[DNSRecord]:
        """Delete a record by its id, or by its values if it has none."""
        if not record:
            raise ValueError("Missing record to delete")

        try:
            return self.delete_dns_records(domain, [record])
        except RecordNotFoundError:
            if not ignore_unknown:
                raise
            return []

    def delete_dns_records(self, domain: str, records: Sequence[DNSRecord]) -> List[DNSRecord]:
        """Delete records by their ids, or by their values if they have none."""
        for r in records:
            r.deleterecord = True

        return self.update_dns_records(domain, records)

    def __plan(
        self,
        domain: str,
        current: List[DNSRecord],
        immutable: Set[str],
        records: Sequence[DNSRecord],
    ) -> Tuple[List[str], List[Dict[str, Any]]]:
        """Get the ids to delete and the records to create."""
        delete: List[str] = []
        create = []

        for record in records:
            old = None
            if record.id or record.deleterecord:
                old = self.__find(domain, current, record)

            if not record.deleterecord:
                ttl = record.ttl or (old.ttl if old else None)
                if old and _record_key(old) == _record_key(record) and old.ttl == ttl:
                    continue
                create.append(
                    {
                        "name": record.hostname.lower(),
                        "type": record.type,
                        "rdata": _to_rdata(record),
                        "ttl": int(ttl or self.DEFAULT_TTL),
                    }
                )

            if old and old.id in immutable:
                raise ValueError(f"Record cannot be changed: {old}")
            if old and old.id not in delete:
                delete.append(old.id)

        return delete, create

    def update_dns_records(self, domain: str, records: Sequence[DNSRecord]) -> List[DNSRecord]:
        """Create records without id, replace those with id, delete those with deleterecord set.

        Returns all records of the zone.
        """
        if not all(isinstance(r, DNSRecord) for r in records):
            raise TypeError("Record has to be instance of DNSRecord")

        with self.__draft(domain) as draft:
            current, immutable = self.__read(domain, draft["path"])
            delete, create = self.__plan(domain, current, immutable, records)
            if not delete and not create:
                return current

            # Records cannot be modified, so they are replaced
            for record_id in delete:
                self.request("DELETE", f"{draft['path']}/record/{record_id}")

            if create:
                self.request(
                    "POST",
                    draft["path"] + "/changeset",
                    data={"autoCommit": False, "strict": False, "create": create},
                )

            result = self.__read(domain, draft["path"])[0]
            self.request("POST", draft["path"] + "/commit")
            draft["committed"] = True

            return result
