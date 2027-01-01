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

The current SQLite schema is version 6, recorded in `PRAGMA user_version`.
`initialize(connection)` creates a new database or transactionally migrates
supported unversioned and version 1 through version 5 databases. Existing
scientific records and source associations are preserved. Each connection
created by `connect()` enables foreign-key enforcement.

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

Qualitative explanations are maintained as curated records, not generated
from arbitrary text. Add a `description` and, when supported, a
`detailed_explanation` plus `verification_status` to `concepts.json`; connect
the concept to sources with `concept_sources.json` page/chapter/section
locators. Use `astronomical_objects.json` and `object_sources.json` for
object-specific descriptions, and `object_relationships.json` for sourced
relationships. Each explanation or relationship must have traceable source
metadata. AstroSolver displays these notes with citations and labels their
verification status; it does not fill gaps with guesses. Sourced
`object_concepts` links let object questions retrieve their classifications.
Sourced `concept_relationships` can add explanatory links between concepts.
Retrieval spreads activation over at most two graph hops and labels those
edges as related context rather than direct answers. The only built-in
multi-edge inference rule is the transitive rule for explicitly sourced
`is-a`/`subclass-of` links; each premise remains cited. Edges marked
`contradicts`, `disagrees_with`, or `inconsistent_with` are reported as
disagreement evidence rather than resolved automatically.

The local record ranker is deterministic: it combines BM25, normalized
TF-IDF, exact phrase boosts, and character n-gram similarity with weights
defined in `src/astrosolver/ranking.py`. It expands terms only from curated
database synonyms and transparent normalization/stemming rules. There are no
embeddings, learned weights, external services, or model downloads.

Unanswered or unsupported questions, explicit relevance feedback, and
human-approved curation are stored beside a file-backed database in
`<database>.curation.jsonl`. In-memory databases do not write a journal.
Relevance feedback is query- and record-specific; it only reorders existing
matches and never changes scientific values or verification status. Approved
claims remain `unverified` and include the selected source citation and
locator; approved aliases are lexical only. Retrieval reads the local database
and journal for each request, so new curation is visible without a stale
search index or schema migration.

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

Source-page search may use a local `<database>.source-index.json` sidecar.
SQLite remains authoritative; the sidecar is fingerprinted from the database
schema and indexed content, search configuration, and indexer version. Stale
or invalid caches are rebuilt to a same-directory temporary file and swapped
into place atomically.

Concept, alias, and approved-claim ranking statistics are persisted separately
in `<database>.retrieval-index.json`. It stores per-document term frequencies,
corpus document frequencies and average length, normalized phrases, and
character n-grams used for fuzzy ranking. Cache fingerprints include the
relevant record text, SQLite schema/version for database-backed collections,
ranking configuration, stop words, and indexer version. Both caches are local
derived data; SQLite and the curation journal remain authoritative.

## Retrieval evaluation and integrity

The versioned golden suite at
[`data/evaluation/golden_queries.json`](./data/evaluation/golden_queries.json)
covers definitions, hybrid mechanisms, a misspelled informal query, an H-R
diagram query, a strict one-word typo, an abbreviation alias, and an
out-of-scope trap. Run all deterministic scoring
ablations or inspect one mode:

```bash
astrosolver --database astro.db evaluate --ablation
astrosolver --database astro.db evaluate --mode alias-fuzzy
astrosolver --database astro.db audit
```

The report includes source recall at the benchmark's `k`, accuracy and locator
validation for cited direct-evidence concepts, abstention precision, intent
accuracy, and SHA-256 hashes of each result. A zero-prediction abstention
precision is reported as `0`, not a success-shaped default. Qualitative
responses require lexical support for the requested details and limit direct
concept claims to two relevant records; unsupported details produce an
abstention instead of borrowing an unrelated source.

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

Rule-based, multi-label intent cues recognize definition, explanation,
description, identification, listing, comparison, cause/effect, calculation,
and follow-up-shaped questions. A follow-up label does not imply conversation
memory: each request is evaluated independently. Qualitative answers separate
direct evidence, rule-derived inferences, and related context; unsupported
questions receive an abstention and can be added to the local review queue.
Object comparisons include sourced object notes alongside the measurement
matrix. If an allowed source PDF has been indexed, AstroSolver also searches
page text by question keywords and shows short excerpts with page/section
locators. This is deterministic retrieval and rule-based composition, not
semantic-model inference, model training, or an AI API. Documents with unknown
or non-permitted reuse status cannot be indexed through the supported workflow.

An out-of-scope qualitative abstention includes a deterministic
`abstention_context`: recognized concept names, unmatched normalized query
terms, up to five alphabetically ordered one-hop concept pivots, and an
optional equation handoff. The handoff ranks equation names, descriptions,
assumptions, validity conditions, and declared variable names/descriptions
with local BM25/TF-IDF and fuzzy matching; it requires a minimum score of 6,
at least two distinct matched query terms in the combined equation record and
in the equation name. Tied solver matches are omitted. The desktop window
renders the missing/recognized
pieces, clickable concept pivots, and a solver action; only explicit
unit-compatible values are prefilled.
Primary multi-word noun chunks are checked against complete registered
concepts, aliases, equations, variables, and astronomical-object names across
question types. A partial token hit cannot validate an otherwise unknown
compound such as "Dyson sphere". Single-word typo retrieval remains available.

The context payload has this JSON shape:

```json
{
  "reason": "out_of_scope",
  "recognized_pieces": ["Stellar parallax"],
  "missing_pieces": ["quasar", "blue"],
  "graph_pivots": ["Galaxy distance"],
  "solver_handoff": {"id": 16, "name": "Uniform-sphere free-fall time"}
}
```

`solver_handoff` is `null` when no unambiguous quantitative candidate passes
the matching threshold. Evaluation reports include this payload for predicted
abstentions.

`astrosolver.retrieval` returns local records with source locators, and
`astrosolver.application.AstroSolverService` coordinates retrieval and
calculation. A calculation requires an unambiguous equation and target plus
explicit symbol-keyed input values; errors are surfaced to the caller.

## Command-line interface

The CLI operates locally and prints a readable answer by default. Equation
handoffs include formatted symbols and plain-English variable definitions;
assumptions and validity regimes appear in a Details section. Use `--json` for
a concise structured response or `--verbose` for parser and calculation
diagnostics:

```bash
astrosolver --database astro.db init
astrosolver --database astro.db seed
astrosolver --database astro.db ask "What is the distance modulus?"
astrosolver --database astro.db ask "What is the distance modulus?" --json
astrosolver --database astro.db ask "Calculate the distance from apparent and absolute magnitude" \
  --values '{"m":{"value":"8","unit":"dimensionless"},"M":{"value":"3","unit":"dimensionless"}}'
astrosolver --database astro.db ask "What is the distance of Andromeda Galaxy?"
astrosolver --database astro.db ask "Compare the distance of Andromeda Galaxy vs M82"
astrosolver --database astro.db ask "What is the distance modulus?" --verbose
astrosolver --database astro.db gaps
astrosolver --database astro.db resolve-gap "Why are quasars blue?" --note "Reviewed source coverage"
astrosolver --database astro.db feedback "Explain stellar parallax" --entity-type concept --entity-name "Stellar parallax" --relevant
astrosolver --database astro.db approve-alias --concept "Stellar parallax" --term "geometric parallax"
astrosolver --database astro.db approve-claim --concept "Stellar parallax" --claim "A sourced claim." --source-citation "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars"
astrosolver --database astro.db approve-edge --concept "Stellar parallax" --related-concept "Galaxy distance" --relationship "estimates" --source-citation "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars"
astrosolver --database astro.db reject-edge --concept "Stellar parallax" --related-concept "Galaxy distance" --relationship "estimates" --source-citation "OpenStax, Astronomy 2e, Section 19.2: Surveying the Stars" --note "The cited source does not establish this edge."
astrosolver --database astro.db undo-curation <event-id> --note "Reconsidered the curation action."
```

The curation commands are intentionally explicit. `gaps` reviews grouped
unanswered questions; `resolve-gap` records a human review; `feedback` accepts
one query-specific relevance judgment. `approve-alias`, `approve-claim`,
`approve-edge`, and `reject-edge` require a deliberate operator action.
`undo-curation` appends an undo event; aliases and graph edges are reconciled
with SQLite from the journal on the next CLI or service startup. Claims are
quarantined in the local journal and remain unverified until their source is
independently reviewed. Only citations already present in the local database
can be attached to approved claims and relationships.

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

The window provides answer helpfulness controls and a view of unanswered local
questions; detailed claim and relationship approvals are available through the
CLI curation commands. The window requires a Python installation that includes Tkinter. The active
project interpreter has Tkinter available. If a different interpreter reports
that Tkinter is missing, select a Tk-enabled Python interpreter in VS Code.

Structured CSV tools are available through `hr-plot` and `period`. They require
explicit column units and a source citation. H-R output is an SVG; existing
files are not replaced unless `--force` is provided. Period estimates require a
caller-specified frequency range and report their limitations. Neither tool
infers stellar classifications or period uncertainties.

Scientific coverage and advanced data-analysis workflows remain incomplete.
See [PROJECT_STATUS.md](./PROJECT_STATUS.md) for current gates.
