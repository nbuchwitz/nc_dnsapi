# nc_dnsapi
A simple API wrapper for the netcup DNS API

[![Linter](https://github.com/nbuchwitz/nc_dnsapi/actions/workflows/lint.yml/badge.svg)](https://github.com/nbuchwitz/nc_dnsapi/actions/workflows/lint.yml)
[![Tests](https://github.com/nbuchwitz/nc_dnsapi/actions/workflows/test.yml/badge.svg)](https://github.com/nbuchwitz/nc_dnsapi/actions/workflows/test.yml)
![Python 3.9 to 3.15](https://img.shields.io/badge/Python-3.9_to_3.15-blue?logo=python)

The domain decides which client you need:

| Client | API | Domains |
| --- | --- | --- |
| `CloudDNSClient` | [REST API](https://www.netcup.com/en/helpcenter/documentation/domain/netcup-api) | CloudDNS |
| `Client` | [Legacy API](https://www.netcup.com/en/helpcenter/documentation/domain/our-api), deprecated by netcup | all others |

Do not use `Client` for CloudDNS domains. The legacy API may report success without changing the zone.

## CloudDNS

Create an API key in the CCP under "Master Data > API".

```python
from nc_dnsapi import CloudDNSClient, DNSRecord

with CloudDNSClient("your-api-key") as api:
    # fetch records
    for record in api.dns_records("example.com"):
        print(record)

    # add record, the default TTL is 3600
    api.add_dns_record("example.com", DNSRecord("my-hostname", "A", "127.0.0.2", ttl=300))

    # update record
    record = api.dns_record("example.com", DNSRecord("my-hostname", "A", "127.0.0.2"))
    record.destination = "127.0.0.3"
    api.update_dns_record("example.com", record)

    # delete record
    api.delete_dns_record("example.com", DNSRecord("my-hostname", "A", "127.0.0.3"))
```

Differences to `Client`:

- Record ids of the legacy API are not valid.
- Records have a `ttl`.
- The changes of a call are published together or not at all.
- There are no zone settings, so `dns_zone()` and `update_dns_zone()` do not exist.
- `delete_dns_record()` only ignores unknown records, not other errors.

## Legacy API

```python
from nc_dnsapi import Client, DNSRecord

customer = 123456
api_key = "your-personal-api-key"
api_password = "your-private-api-password"

with Client(customer, api_key, api_password) as api:
    # fetch records
    records = api.dns_records("example.com")
    for record in records:
        print(record)

    # fetch zone details
    zone = api.dns_zone("example.com")
    print(zone)

    # update single record
    api.update_dns_record("example.com", DNSRecord("my-hostname", "A", "127.0.0.2", id=108125))

    # update list of records
    api.update_dns_records("example.com", [
        DNSRecord("my-hostname", "A", "127.0.0.2", id=108125),
        DNSRecord("my-hostname2", "A", "127.0.0.2", id=108126),
    ])

    # delete record
    api.delete_dns_record("example.com", DNSRecord("my-hostname", "A", "127.0.0.2", id=108125))

    # add record
    api.add_dns_record("example.com", DNSRecord("another-host", "AAAA", "::1"))

    # update zone
    zone = api.dns_zone("example.com")
    zone.refresh = 3600
    api.update_dns_zone("example.com", zone)
```
