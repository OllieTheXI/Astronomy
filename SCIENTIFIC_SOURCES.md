# Scientific source policy

Scientific content is not considered verified merely because it appears in a
seed file. Each scientific claim, numerical value, equation form, or empirical
calibration must be linked to a source and, where available, a page, chapter,
section, table, or dataset identifier.

## Source selection and data handling

- Prefer primary peer-reviewed publications for empirical calibrations and
  measurements. For established definitions and physical laws, use
  authoritative scientific organizations, observatory/archive documentation,
  or reputable university/textbook sources.
- Confirm that a source supports the recorded claim; preserve reported units,
  decimal precision, and uncertainty.
- Distinguish exact defined constants from measured or approximate values.
- Record calibration population, band, validity range, and assumptions when
  those are published.
- Keep multiple estimates as separate sourced measurements.
- Mark unresolved records unverified or omit unsupported numerical fields.
- Use original concise descriptions rather than reproducing copyrighted
  passages.

## Runtime policy

Seed files and the local SQLite database are the only knowledge inputs at
runtime. AstroSolver does not fetch sources on demand and does not depend on AI
services, pretrained models, or model downloads.

## Current seed scope

The current seed has 41 source records, 38 concepts, 10 constants, 19
equations, 19 astronomical objects, aliases, sourced relationships, and a
small set of measurements. New records cover NASA's spectrum and
multiwavelength references, OpenStax H-R/stellar-evolution sections, Leavitt's
1912 period-brightness result, Hubble's 1926 morphological classification,
Phillips' 1993 Type Ia light-curve result, GW170817's multi-messenger
observation, and a Cepheid/RR Lyrae review. The exact records are in
[`data/seed/`](./data/seed/).

Source pages actually read during this review included the NASA spectrum and
NASA Goddard multiwavelength pages, the two cited OpenStax sections, the
Cambridge abstract for the Cepheid/RR Lyrae review, and the publisher record
for the GW170817 article. The archival Leavitt, Hubble, and Phillips records
were reviewed through available bibliographic/abstract search text, but their
full article text was not independently read here. New concept records remain
`partially_verified`; none was promoted to `verified` from this source review.
Do not treat the new concept notes as complete calibrations or numerical
results.

Four user-provided PDFs and nine metadata-only web/article references are
recorded in the portable
[`data/sources/manifest.json`](./data/sources/manifest.json). The manifest
contains stable document keys, filenames, relative-path and checksum fields,
reuse status/notes, and existing page/section locators; it contains no
machine-specific filesystem paths. The original PDFs are not bundled or
extracted by default. The metadata-only entries have no copied page text or
images. The three study-guide documents have unverified
[OpenStax Astronomy 2e's preface](https://openstax.org/books/astronomy-2e/pages/preface)
states CC BY-NC-SA 4.0 terms; reuse must comply with attribution,
noncommercial, and share-alike requirements. Guide-derived equations remain
unverified pending comparison with authoritative sources.

Portable source metadata is registered in the schema-v6 `source_documents`
table. If a PDF's reuse status is explicitly set to `permitted`, its
selectable text can be indexed page-by-page in SQLite. SQLite FTS5 is optional;
search falls back to a deterministic parameterized substring query. Scanned
pages are not OCR'd, and the application never downloads source files.

The scientific inventory is intentionally incomplete. Most seeded objects and
concepts are only partially verified; NGC 4536 is explicitly unverified.
Coverage and known gaps are recorded in [SCIENCE_COVERAGE.md](./SCIENCE_COVERAGE.md).
