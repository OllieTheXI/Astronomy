# AstroSolver architecture

## Implemented components

- **SQLite foundation:** schema v5, transactional migrations, foreign-key
  enforcement, typed core/object repositories, source associations, and
  parameterized CRUD. Portable source-document metadata, extracted page
  storage, optional FTS5, and a deterministic search fallback are available.
- **Validation and ingestion:** decimal-string, Pint-unit, and restricted
  equation validation; transactional JSON/CSV imports; idempotent seed loading
  and offline exports.
- **Scientific records:** a limited source-linked seed covering 19 object
  records, 27 concepts, 9 constants, and 19 equations. Eight equation records
  transcribed from user-provided study guides are marked unverified; NGC 4536
  is unverified. The seed is not comprehensive.
- **Math engine:** a restricted AST-to-SymPy path, symbolic solving, Pint
  dimension checks, decimal-string values, and significant-figure display
  policy for the nineteen seeded equations. Unverified equations require an
  explicit experimental opt-in; calculability does not establish scientific
  verification.
- **Question parser:** position-preserving tokens, explicit quantity/unit
  extraction, deterministic exact/phrase matching, and ambiguity reporting.
- **Knowledge retrieval:** local-only lookup returning records and source
  locators.
- **Application service:** composes parser, retrieval, and calculations; it
  requires explicit known values and does not infer a value-to-symbol mapping.
- **Structured analysis:** validates decimal-string CSV series, prepares and
  renders H-R plots as dependency-free SVG, and estimates a strongest
  Lomb-Scargle grid peak with explicit caller-supplied frequencies.
- **CLI:** initializes/seeds the local database, answers sourced questions,
  creates H-R SVGs, and estimates periods without network access.

The database, repositories, validators, importers, scientific seed, math
engine, parser, retrieval layer, and service are separate modules. Initialization
and migrations do not belong in repository methods. Imported expressions are
restricted and never sent to Python `eval`, `exec`, or `sympify`.

## Runtime and dependency policy

The project supports Python 3.10+ and uses SQLite through the standard library.
Pint and SymPy are the only current runtime dependencies. All runtime knowledge
is local; there are no AI APIs, model downloads, pretrained models, or
network-source lookups.

## Remaining build gates

| Stage | Status | Boundary |
|---|---|---|
| Database and migration foundation | Complete | SQLite schema v5 and repositories. |
| Validation and import/export | Complete | Data checks and transactional offline workflows. |
| Scientific knowledge | In progress | Current seed is partial; source coverage and calibration work remain. |
| Mathematical engine | In progress | Nineteen seeded equations; domain constraints, uncertainty propagation, and broader coverage remain. |
| Question parser | In progress | Deterministic limited grammar; no general natural-language understanding or automatic value binding. |
| Knowledge retrieval | In progress | Local sourced-record retrieval and rights-aware source-page search; ranking and full corpus coverage remain limited. |
| Data analysis | In progress | CSV validation, H-R log-axis plot preparation/SVG, and limited period search; no classification, spectral-line analysis, rotation-curve mass inference, or uncertainty estimates. |
| Application services | In progress | A single local workflow exists; no complete product/API surface. |
| User interface | In progress | Local CLI exists; no graphical interface. |
| Final validation | Not started | Full science coverage, offline audit, and final acceptance remain. |

## Design and safety constraints

- Scientific claims and values require traceable sources and preserved locators.
  Exact, measured, derived, and approximate quantities must remain distinct.
- Similar object names and equal equation matches must not be resolved
  arbitrarily.
- A symbolic solver must preserve multiple mathematical roots unless a
  machine-readable domain rule is explicitly supported.
- A display precision policy is not uncertainty propagation.
- Image interpretation is not implemented. Structured data analysis must
  validate its input format and document assumptions.
- The period search is a uniform caller-selected grid. The highest peak can be
  an alias; no significance or uncertainty is inferred.
- Phase 0 remains free of schema, astronomy equations, and scientific
  constants; those belong to subsequent stages.
