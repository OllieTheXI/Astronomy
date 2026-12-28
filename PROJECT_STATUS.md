# AstroSolver project status

AstroSolver is still under active development; this status does not mark the
requested product or science coverage complete.

## Runtime baseline

- Python support: 3.10+ (`pyproject.toml`).
- Database: standard-library SQLite; schema version 5.
- Runtime dependencies: Pint and SymPy; optional `pypdf` source extraction
  extra. No AI APIs, trained models, or model-inference/download dependencies.
- Runtime knowledge and retrieval are local/offline.
- Tests use the active project interpreter: `./.venv/bin/python`.

## Build gates

| Stage | Status | Implemented scope and remaining boundary |
|---|---|---|
| 0. Project initialization | Complete | `src/` layout, packaging, SQLite setup, pytest. |
| 1. Database foundation/repository | Complete | Schema v5, transactional migrations, scientific/object CRUD, provenance associations, portable source documents/pages, optional FTS5. |
| 2. Validation and import/export | Complete | Decimal/unit/expression validation, transactional JSON/CSV, seed loading and exports. |
| 3. Scientific knowledge | In progress | 31 sources, 27 concepts, 9 constants, 19 equations, 19 objects; eight study-guide equations remain unverified, NGC 4536 is unverified, and many topics/calibrations are absent. |
| 4. Mathematical engine | In progress | Restricted SymPy solver and Pint dimensional checks; unverified equations now require explicit experimental opt-in. Physical domain constraints, uncertainty propagation, and broader equation coverage remain. |
| 5. Question parser | In progress | Deterministic limited matching and explicit quantity extraction; no general language understanding or automatic input binding. |
| 6. Knowledge retrieval | In progress | Local source-linked records plus page-text search infrastructure; no complete indexed corpus or ranked general search system. |
| 7. Data analysis | In progress | Validated CSV, H-R log-axis SVG, and caller-grid Lomb-Scargle peak estimate; no classification, line analysis, rotation curves, or uncertainty estimates. |
| 8. Application services | In progress | Local workflow coordinates retrieval and calculation; callers must provide explicit symbol-keyed values. |
| 9. User interface | Partial | Offline CLI is the selected interface; GUI is out of scope unless requested. |
| 10. Final validation | Not started | Full science coverage, Python 3.10 validation, offline audit, and final acceptance remain. |

## Verification

- Full suite: `./.venv/bin/python -m pytest -v` — **106 passed**.
- Editable install with optional extractor:
  `./.venv/bin/python -m pip install -e '.[test,sources]'` — succeeded;
  pypdf 7.4.2 was installed in the project environment.
- `git diff --check` — passed.
- `./.venv/bin/python -m compileall -q src tests` — passed.
- Persistent ignored `astrosolver.db` migrated from schema v4 to v5 and its
  source manifest registered. It contains 31 sources, 27 concepts, 9 constants,
  19 equations, 19 objects, 4 source-document metadata rows, and no indexed
  pages. It has no `file:` source URLs, passes `PRAGMA integrity_check`, and
  has no foreign-key violations.
- Environment: project `.venv`, Python 3.15.3.
- Python 3.10 compatibility has not been separately exercised.
- Baseline before these changes: **91 passed**.

## Known limitations

- Seeded content is a small, source-linked subset, not a complete astronomy
  knowledge base. Records and measurements must be checked before scientific
  use.
- Four user-provided PDF sources are in a portable metadata manifest. Their
  files are not copied, and no document text is indexed until reuse terms
  permit it. Extraction, page storage, FTS5/fallback search, and schema-v5
  migration are tested, but no supplied PDF is indexed.
- Mathematical multiple roots are preserved; free-text validity conditions
  are not executable physical-domain constraints.
- Display significant figures are not uncertainty propagation. The approximate
  solar-mass conversion's CODATA-derived uncertainty is not propagated.
- Parser-extracted numbers are not automatically associated with equation
  symbols. The service requires explicit values and clarification for
  unresolved choices.
- Stage 7 analysis and Stage 9 interface remain partial; no GUI is available.

See [SCIENCE_COVERAGE.md](./SCIENCE_COVERAGE.md) and
[SCIENTIFIC_SOURCES.md](./SCIENTIFIC_SOURCES.md) for detailed scope and
provenance notes.

## Backlog-to-implementation map

This map was prepared from the inspected source tree, schema v4, seed records,
and existing tests before starting the next implementation changes. It records
the current evidence boundary; “present” does not mean scientifically complete.

| Unfinished scope | Existing implementation | Gap and database impact | Source material needed | Required tests | Dependencies | Acceptance criteria |
|---|---|---|---|---|---|---|
| Portable source management and PDF text search | `data/sources/manifest.json`, schema-v5 document/page tables, a local PDF extractor, and FTS5/substring search now exist. No supplied PDF has been copied or indexed. | The three study-guide reuse terms remain unverified; OpenStax extraction has conditional licensing obligations. End-to-end processing of user source files must wait until files are placed under `data/sources/` with an allowed reuse status and checksum. | Verify each document's license/reuse terms; retain only metadata and permitted content. OpenStax's [book preface](https://openstax.org/books/astronomy-2e/pages/preface) states CC BY-NC-SA 4.0; the three study-guide PDFs' redistribution/extraction permissions remain unverified. | Migration from v4; manifest validation and path traversal; checksum mismatch; synthetic PDF text; permission gate; FTS and deterministic fallback; repeated indexing; search results with page locators. | Standard-library SQLite; optional `pypdf` extra. No OCR or network retrieval. | No machine-specific path is required; documents have stable IDs and safe relative paths; extraction is blocked until reuse is explicitly allowed; search returns citation and page/section; operation works without FTS5 via documented fallback. |
| Verify all 19 equations and 9 constants | `data/seed/equations.json`, `constants.json`, provenance associations, dimensional tests, and source locators. | Eleven equations are only partially verified and eight are unverified; dimensional consistency and successful solves do not establish scientific validity. Some empirical/approximate forms need scoped assumptions, and locator quality is uneven. No broad schema change is required unless verification evidence requires richer locators or applicability. | Independently authoritative references for each equation and constant; page/chapter/section/table/equation number; definition, convention, assumptions, and validity range. Keep unconfirmed records unverified. | One independently calculated reference case per equation; dimensional and limiting-case checks; source-locator assertions; explicit status/promotion tests. | No new scientific-computing dependency beyond existing SymPy/Pint. | Every promoted record has a verified derivation/reference and applicable scope; every unverified record remains visibly unverified and unavailable to normal calculations. |
| Complete required astronomy knowledge and concepts | 27 concepts, 19 objects, aliases, relationships, and 16-name coverage regression. | Missing classification, spectral features, chemical composition, stellar populations, Cepheid/RR Lyrae, morphology, interaction, and multi-messenger coverage; existing object records have few measurements and incomplete disagreement handling. Extend concepts/objects/measurements and provenance, not equations alone. | Authoritative catalogs, review articles, primary papers, and event-specific datasets with stable citations and locators. | Required-topic inventory coverage; required-object property/provenance checks; conflicting estimates remain separately represented; no unsupported value is inferred. | No new runtime dependency for curated records. | Each required topic has concise sourced content; each required object has evidence-linked properties and explicit uncertainty/disagreement or a documented gap. |
| Add distance and orbital calculation coverage | Restricted symbolic engine covers parallax, distance modulus, Kepler III, circular speed, and vis-viva among 19 equations. | Spectroscopic parallax, Cepheid/RR Lyrae, standardized Type Ia, Tully-Fisher, extinction-corrected modulus, Kepler I/II, and richer cosmological models are absent. Calibration metadata exists but has no completed vetted workflow. | Calibration papers and accepted band/population/range/extinction/velocity conventions for empirical relations; textbook or primary sources for orbital laws. | Independently evaluated examples, invalid-range cases, unit checks, and calibration/source-locator assertions. | Existing SymPy and Pint. | Every supported method declares inputs, units, convention, calibration population/range, uncertainty, source, and tested boundaries; unsupported methods report missing knowledge rather than fabricate an answer. |
| Enforce equation verification and physical domain constraints | Equation records contain `verification_status`, assumptions, and free-text validity notes; the calculator now blocks unverified records by default and requires an explicit experimental opt-in. Partially verified results carry a warning. | Free-text validity conditions are not executable, and retrieval can still list unverified formulas. Add structured physical constraints after defining their scientific representation. | Verified status evidence plus domain statements from each equation's source. | Default rejection; explicit experimental opt-in/warning; zero/negative/out-of-range inputs; no change to mathematical-root ambiguity behavior. | Existing SymPy/Pint; no model dependencies. | Normal calculations cannot silently use unverified science; supported domain conditions are machine-readable, enforced, and surfaced in results. |
| Input-to-variable mapping and question handling | Deterministic parser extracts quantities and matches object/concept/equation names; service accepts explicit symbol-keyed values. | Extracted values are not bound to symbols; no complete multi-step or clarification workflow; free text is intentionally not general language understanding. | No new source content for parsing; equation variable definitions and explicit unit aliases must be curated. | Ambiguous numbers/units, repeated quantities, symbol/name collisions, multi-object questions, and confirmation-required binding tests. | Standard library; no AI or network APIs. | A value is auto-bound only when a deterministic rule is unique and evidenced; all other cases request clarification and never guess. |
| Improve local retrieval | Structured exact/phrase matching plus a portable source-page search index with optional FTS5 and deterministic `LIKE` fallback. | No licensed source corpus is currently indexed; ranking evaluation, typo handling, and general relevance benchmarks remain. | Licensed local text and source/page metadata; a small manually labeled query set. | Exact/phrase and full-text results, ranking ties, no-result behavior, malformed queries, offline behavior, and fallback search. | SQLite FTS5 when available; parameterized `LIKE` fallback; no embeddings or AI. | Results are reproducible, cite document/page locators, and work offline on SQLite builds without FTS5. |
| Expand observational and numerical analysis | Decimal-preserving CSV validation, H-R SVG, and caller-grid Lomb-Scargle strongest-peak estimate. | No spectral line/classification workflow, light-curve uncertainty/significance, rotation-curve fitting, image interpretation, or multi-band/multi-messenger dataset model. Existing period output uses floats and warns about limitations. | Documented dataset schemas, instrument/band metadata, source citations, line catalogs, and validated synthetic/reference cases. | Input-format/units, known-line and redshift examples, light-curve recovery/aliases, uncertainty propagation, and explicit unsupported-data behavior. | Start with standard library; introduce numerical dependencies only when justified and independently validated. | Analysis functions state assumptions and limitations, preserve input provenance, and do not infer classifications or significance without a validated method. |
| Improve uncertainty and result reporting | Decimal-string storage, significant-figure display policy, approximate solar-mass warning, and source citations. | No propagated measurement uncertainty/covariance; display precision is not uncertainty analysis. Expand result models and source/calibration metadata without replacing reported values. | Reported uncertainties, covariance when published, and measurement/calibration methodology. | Analytic propagation against independent cases; missing/invalid uncertainty; exact constants versus measured inputs; unit conversion. | Existing Decimal/Pint/SymPy where suitable. | Results distinguish exact, measured, approximate, and derived values, preserve original inputs, and report uncertainty only when justified. |
| Complete CLI and user-facing workflows | Offline CLI supports init, seed, ask/calculate, H-R SVG, period estimation, source registration, PDF indexing, and source-text search; unverified calculations have an opt-in flag. | Structured validation diagnostics and complete guided workflows remain. A GUI is not a requirement. | Local curated metadata and safe usage documentation. | CLI parsing, database migration, manifest/search, explicit unverified opt-in, errors, and end-to-end offline fixtures. | Existing argparse; optional PDF extra only for document extraction. | Each implemented workflow is discoverable, deterministic, offline, and reports provenance, limitations, and actionable errors. |
| Packaging, reproducibility, and final acceptance | `pyproject.toml` uses `src/`, editable installation, package discovery, and seed data-files. | No verified clean offline install/wheel workflow or Python 3.10 run; packaged seed discovery and source-manifest placement need validation. | No external scientific sources needed at runtime; package only reusable project data. | Editable and wheel installs; clean temporary database; no-network smoke test; SQLite integrity/FK checks; supported Python matrix. | Existing setuptools; maintain only necessary optional extras. | Python 3.10+ and current interpreter pass the same suite; runtime makes no network calls and installs without model/AI dependencies. |

## Prioritized remaining work

1. Obtain reuse permissions where possible and index only permitted local PDF
   files; the portable registry and rights-aware extraction/search pipeline
   are now implemented.
2. Verify each seeded scientific equation and constant independently; keep
   unverified equations blocked from normal calculation unless explicitly
   selected for experimental use.
3. Add missing calibrated distance/orbital methods, then source-backed
   observations and object properties.
4. Add explicit physical constraints and uncertainty-aware calculations.
5. Improve deterministic parsing/retrieval and structured observational
   analysis while keeping unsupported inferences out.
6. Validate offline packaging and Python 3.10+ before marking final acceptance.
