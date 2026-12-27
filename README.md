# AstroSolver

AstroSolver is initialized as a Python package using a `src/` layout and SQLite
from Python's standard library. The Phase 0 foundation does not contain a
database schema, astronomy equations, scientific constants, or trained models.

## Development setup

Install the package in editable mode with its test dependency:

```bash
python -m pip install -e ".[test]"
```

Run the test suite:

```bash
pytest
```

The database helper exposes a basic SQLite connection and enables foreign-key
enforcement for each connection.
