# Contributing

Install the development environment and run the tests before submitting a change:

```sh
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
.venv/bin/python -m ruff check .
.venv/bin/python -m pytest
```

Tests should use generated synthetic fixtures rather than personal or third-party documents. Changes to document transformations should preserve the safe-output naming behavior and add focused tests for malformed and encrypted inputs where applicable.
