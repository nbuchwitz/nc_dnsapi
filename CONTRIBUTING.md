# Contributing to nc_dnsapi

## Questions and bugs

Search the [issues](https://github.com/nbuchwitz/nc_dnsapi/issues) first. If yours is not there, [open a new one](https://github.com/nbuchwitz/nc_dnsapi/issues/new/choose).

Do not report security problems in public. Send them to <nb@tipi-net.de>.

## Enhancements

Open an issue which describes what you want to do and why the current behavior is not enough.

## Pull requests

1. Fork the repository and create a feature branch.
2. Make your changes. Add tests, and update the README if needed.
3. Run the [checks](#checks).
4. Commit each logical change separately, with a [conventional commit](https://www.conventionalcommits.org/en/v1.0.0/) message. Sign off your commits (`git commit -s`) to accept the [Developer Certificate of Origin](https://wiki.linuxfoundation.org/dco).
5. Push the branch to your fork and open a pull request.

By contributing, you agree that your work is published under the [license](LICENSE) of the project.

## Checks

CI runs these on every push and pull request:

```shell
python -m pip install black ruff pytest requests
black --check .
ruff check .
pytest
```

The tests use a fake API, so you do not need a netcup account.
