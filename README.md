# AstroSolver

AstroSolver is an offline Python package for source-backed astronomy knowledge
and deterministic scientific calculations. It uses SQLite from Python's
standard library and a `src/` package layout. Runtime dependencies are limited
to Pint for units and SymPy for symbolic mathematics. It has no LLM, AI API,
trained-model, neural-network, or machine-learning dependency, and makes no
network requests at runtime.

The project is under active development and is not feature-complete. The
included scientific dataset is deliberately limited; see
[SCIENCE_COVERAGE.md](./SCIENCE_COVERAGE.md) and
[PROJECT_STATUS.md](./PROJECT_STATUS.md) before relying on it.

## Development setup

```bash
python -m pip install -e ".[test]"
python -m pytest -v
```

Python 3.10 or newer is supported. Tests use in-memory SQLite databases unless
they specifically exercise import/export behavior.

## Database

The current SQLite schema is version 5, recorded in `PRAGMA user_version`.
`initialize(connection)` creates a new database or transactionally migrates
supported unversioned and version 1 through version 4 databases. Existing
scientific records and source associations are preserved. Legacy local `file:`
URLs are replaced by filename-only document metadata. Each connection created
by `connect()` enables foreign-key enforcement.

Scientific decimal values and uncertainties are stored as decimal strings,
not binary floating-point numbers. Units are stored as Pint-compatible
expressions. Database initialization/migration, repository CRUD, data
validation, and import/export are separate concerns.

```python
from astrosolver.db.repository import Repository
from astrosolver.db.setup import connect, initialize

connection = connect("astrosolver.db")
initialize(connection)
repository = Repository(connection)

with repository.transaction():
    source = repository.create_source("Example citation")
    repository.create_concept("Example concept", source_id=source.source_id)
```

`ObjectRepository` adds CRUD for astronomical objects, aliases, measurements,
sourced relationships, and object/concept/equation associations. Exact
name/alias lookups return all matches; callers must handle ambiguity.

## Offline knowledge and imports

Machine-readable source-backed seed files live in [`data/seed/`](./data/seed/).
They currently include a limited set of concepts, constants, equations,
astronomical objects, aliases, relationships, and measurements. Some records
are only partially verified; NGC 4536 is explicitly unverified. Loading is
transactional and repeatable:

```python
from astrosolver.ingestion.seed_loader import load_seed_directory

report = load_seed_directory(connection, "data/seed")
```

JSON and CSV imports validate database fields, decimal strings, Pint units,
equation syntax, and references before writing. Exports are local JSON/CSV.
The application does not retrieve or update scientific sources online.

To add knowledge, append records to the corresponding seed JSON arrays. Add a
source in `sources.json` first, then refer to its exact citation from a concept,
constant, equation, or association record. Equation records can include nested
variables and source page/chapter/section locators. Numerical values must be
JSON strings. Load additions with `astrosolver --database astro.db seed
data/seed`; conflicting edits to existing stable records are rejected rather
than silently overwriting database data.

The user-provided PDFs are registered as local source references. Their files
remain outside the repository by default; the database stores metadata and
does not contain their bytes or extracted text until the source license/reuse
status permits indexing. The portable manifest is in
[`data/sources/`](./data/sources/). To register its metadata and search indexed
pages:

```bash
astrosolver --database astro.db register-sources
astrosolver --database astro.db index-source <document-key>
astrosolver --database astro.db search-source-text "spectral classification"
```

Set a document's `relative_path`, checksum, and verified reuse status in the
manifest before indexing. PDF extraction requires the optional
`python -m pip install -e ".[sources]"` extra; scanned pages are not OCR'd.
SQLite FTS5 is used where available, with a deterministic local SQL fallback.
Selected formulas transcribed from study guides remain unverified until
checked against authoritative references.

## Calculations

`astrosolver.math_engine` parses stored expressions through a restricted
grammar, solves them symbolically, validates dimensions with Pint, and reports
source citations, assumptions, and conservative significant figures. The
current seed contains nineteen equations, including annual parallax, Kepler's
third law, Newtonian force, distance modulus, blackbody laws, Hubble's law,
Schwarzschild radius, Rayleigh resolution, transit depth, chirp mass,
inverse-square flux, Doppler velocity, vis-viva, free-fall time, rotation
curve mass, pulsar characteristic age, and the virial relation. Eight entries
transcribed from user-provided study guides are marked unverified; a successful
calculation is not scientific validation.

The solver does not silently choose among multiple mathematical roots. Its
significant-figure display rule is not uncertainty propagation. Approximate
solar-mass conversions are identified as approximate and their uncertainty is
not propagated. Unverified equations are rejected by default. The CLI
`--allow-unverified` flag enables explicitly experimental calculations and
adds a warning to the result.

## Parsing and application workflow

`astrosolver.parser` uses deterministic text rules and local SQLite records to
extract explicit decimal quantities, normalize a small set of common units,
and match object names, concepts, synonyms, and equations. It does not infer
unstated units or automatically bind extracted numbers to equation variables.
Ambiguous matches are returned for clarification.

Retrieval is local deterministic matching over those structured database
records, not a general full-text PDF search, semantic search, or AI system.

`astrosolver.retrieval` returns local records with source locators, and
`astrosolver.application.AstroSolverService` coordinates retrieval and
calculation. A calculation requires an unambiguous equation and target plus
explicit symbol-keyed input values; errors are surfaced to the caller.

## Command-line interface

The CLI operates locally and prints concise JSON answers by default. Use
`--verbose` on `ask` when structured parser and calculation diagnostics are
needed; those diagnostics are not shown in the normal answer:

```bash
astrosolver --database astro.db init
astrosolver --database astro.db seed
astrosolver --database astro.db ask "What is the distance modulus?"
astrosolver --database astro.db ask "Calculate the distance from apparent and absolute magnitude" \
  --values '{"m":{"value":"8","unit":"dimensionless"},"M":{"value":"3","unit":"dimensionless"}}'
astrosolver --database astro.db ask "What is the distance of Andromeda Galaxy?"
astrosolver --database astro.db ask "Compare the distance of Andromeda Galaxy vs M82"
astrosolver --database astro.db ask "What is the distance modulus?" --verbose
```

Object-property answers use stored, cited measurements. Comparisons show a
property matrix, convert compatible units to the first available unit in each
row, mark converted values with `*`, and use `N/A` when a measurement is
missing. Measurement seed records can include asymmetric uncertainties,
method, observing band, and epoch; omit unavailable metadata rather than
inferring it. For portable seed data, an `object_measurements.source_id`
string may contain the exact source citation and is resolved to the database's
numeric foreign key during import. The database migration to schema version 6
adds the measurement metadata columns without deleting existing values.

## Desktop question window

On macOS, the native Tkinter window opens without a web server or network
connection. In VS Code, choose **AstroSolver - Offline Desktop** in **Run and
Debug** and press **F5**. Running `python -m astrosolver` or `astrosolver`
without a subcommand opens the same window; `astrosolver gui` is also
available. On startup it initializes the selected SQLite database and
idempotently loads the packaged seed records. Type a question and press
**Ask**; comparisons appear as a scrollable property matrix.

The window requires a Python installation that includes Tkinter. The active
project interpreter has Tkinter available. If a different interpreter reports
that Tkinter is missing, select a Tk-enabled Python interpreter in VS Code.

Structured CSV tools are available through `hr-plot` and `period`. They require
explicit column units and a source citation. H-R output is an SVG; existing
files are not replaced unless `--force` is provided. Period estimates require a
caller-specified frequency range and report their limitations. Neither tool
infers stellar classifications or period uncertainties.

Scientific coverage and advanced data-analysis workflows remain incomplete.
See [PROJECT_STATUS.md](./PROJECT_STATUS.md) for current gates.
