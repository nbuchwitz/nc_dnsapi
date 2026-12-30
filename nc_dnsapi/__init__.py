"""API wrapper for the netcup DNS API."""

import json
from typing import Any, Dict, List, Optional, Sequence, Union

import requests

name = "nc_dns"


class DNSZone:
    """Settings of a zone."""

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
    """Client for the netcup DNS API."""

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
                "dnsrecordset": {"dnsrecords": [record.__dict__ for record in records]},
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
