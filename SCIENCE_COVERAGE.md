# Science coverage inventory

The seed is a reviewed starting subset, not a complete astronomy reference.
“Partially implemented” means a source-linked record and tested workflow
exists, but it does not assert complete coverage or sufficient evidence for
every use. No empirical calibration or value should be inferred where a record
is absent.

## 2027 event-topic audit

This audit maps the user's supplied event scope to the current implementation.
“Partial” means a limited record or calculation exists, not full event
readiness.

### A. Science and observations

| Topic | Status | Main gap |
|---|---|---|
| Stellar evolution, luminosity, blackbody radiation | Partial | Basic blackbody relations exist; no sourced lifecycle/track model or broad stellar-population library. |
| Stellar classification, spectral features, chemical composition, spectroscopy | Partial | Source-linked starter concepts exist; no vetted line catalog or spectrum measurement workflow. |
| H-R diagrams | Partial | CSV-to-SVG plotting and source-linked concepts exist; no classification, isochrone fitting, or uncertainty analysis. |
| Cepheid and RR Lyrae variables | Partial | Source-linked starter records exist; no verified period-luminosity calibration or source-specific validity range. |
| Type Ia supernovae | Partial | A source-linked object/concept exists; no standardized distance/calibration workflow. |
| Neutron stars, ULXs, gravitational waves | Partial | Some concepts and object records exist; no broad quantitative source catalog. |
| Normal/starburst galaxies, morphology, populations, clusters, interactions | Partial | Limited object descriptions and associations; many requested properties and source locators are absent. |
| Gamma-ray, X-ray, UV, optical, IR, radio data | Partial concepts; analysis missing | Multiwavelength concepts are sourced; no ingestion, plotting, or comparison pipeline for multi-band observations. |
| Gravitational waves, neutrinos, cosmic rays | Partial concepts; analysis missing | GW170817 and multi-messenger concepts have source links; waveform, neutrino, and cosmic-ray datasets are not analyzed. |
| Charts and graphs beyond H-R/time-series period estimate | Partial | No general graph or data-interpretation workflow. |

### B. Calculations

| Method or relationship | Status |
|---|---|
| Parallax, distance modulus | Partial; distance modulus currently omits extinction. |
| Spectroscopic parallax | Missing; no spectral-class absolute-magnitude calibration. |
| Cepheid/RR Lyrae period-luminosity | Source-linked historical/review concepts only; no verified calibration coefficients or validity ranges. |
| Type Ia supernova distance | Source-linked light-curve relation only; no standardization/extinction workflow. |
| Tully-Fisher distance | Missing; no verified band/population calibration. |
| Hubble's law | Partial; low-redshift linear relation only. |
| Kepler's laws/orbital mechanics | Partial; Kepler's third law, circular speed, and vis-viva are seeded; first/second-law workflows are absent. |
| Rotation/circular motion in galaxies | Partial; an idealized enclosed-mass relation exists, but no rotation-curve analysis. |
| Stefan-Boltzmann and Wien laws | Present as limited seeded calculations. |

### C. Required object identities

All sixteen requested object names are asserted in the seed-import test:
Andromeda, Sombrero, M51, NGC 4536, MCG+07-33-027, NGC 1569, Antennae,
Arp 143, Arp 147, Cartwheel, M82, M82 X-1, M82 X-2, SN 2014J, GW170817, and
Terzan 5. Identity presence does not mean complete object coverage: numerical
properties, uncertainties, competing distance estimates, multiwavelength
evidence, and citations remain incomplete. NGC 4536 remains explicitly
unverified.

## Prioritized completion roadmap

1. **Scientific verification and provenance:** compare every currently
   unverified equation and object claim against primary or authoritative
   sources; record locators, uncertainty, units, and applicability. Do not
   promote study-guide-only values to verified.
2. **Required calculation coverage:** add validated Cepheid/RR Lyrae,
   spectroscopic-parallax, Type Ia, and Tully-Fisher methods only after
   documenting calibration population, band, extinction treatment, scatter,
   and range. Add Kepler first/second-law and cosmological extensions with
   worked, cited tests.
3. **Observation coverage:** create sourced spectral-line/classification
   records and deterministic spectrum/light-curve workflows; then add
   multi-band and multi-messenger dataset handling with explicit units,
   citations, and uncertainty.
4. **Object completeness:** fill each required object's sourced properties
   and distinguish disagreements as separate measurements instead of
   selecting one unsupported value.
5. **Product and release gates:** keep the CLI as the selected interface;
   improve local ranking only if needed, test supported Python versions
   (especially 3.10), verify packaged seed data/offline installation, and
   close each acceptance test before marking a stage complete.

## Required astronomical objects

The seed contains the 16 requested names plus the three component/companion
records NGC 5195, NGC 4038, and NGC 4039. Object records and alias/source
associations are available through the local database.

| Object | Current record status |
|---|---|
| Andromeda Galaxy (M31) | Partially verified identity/classification; limited sourced properties. |
| Sombrero Galaxy | Partially verified identity/classification; properties incomplete. |
| Whirlpool Galaxy (M51) | Partially verified identity and interaction context; properties incomplete. |
| NGC 4536 | Explicitly unverified; no scientific values supplied. |
| MCG+07-33-027 | Partially verified starburst description; properties incomplete. |
| NGC 1569 | Partially verified starburst description; properties incomplete. |
| Antennae Galaxies | Partially verified pair identity and interaction description. |
| Arp 143 | Partially verified interacting-pair description. |
| Arp 147 | Partially verified interacting-pair/ring description. |
| Cartwheel Galaxy | Partially verified ring-galaxy description. |
| M82 | Partially verified identity, morphology, and starburst description. |
| M82 X-1 | Partially verified ULX record; reported black-hole interpretation is not asserted as settled. |
| M82 X-2 | Partially verified ULX and pulsar classification; distinct from X-1. |
| SN 2014J | Partially verified Type Ia description; extinction and distance analysis are not implemented. |
| GW170817 | Partially verified gravitational-wave event and binary neutron-star interpretation. |
| Terzan 5 | Partially verified stellar-system/bulge fossil-fragment description; not asserted simply as a globular cluster. |

Object-specific numerical properties, uncertainties, and source locators are
not complete. See the seed JSON for the actual available fields and references.

## Required concepts

The following concepts have source-linked records: stellar parallax, Kepler's
laws, spiral galaxies, galaxy interactions, starburst galaxies, ultraluminous
X-ray sources, pulsars, Type Ia supernovae, gravitational waves, ring
galaxies, galaxy distance, physical constants, blackbody radiation, Newtonian
gravity, Hubble's law, black holes, the Rayleigh criterion, exoplanet transits,
gravitational-wave chirp mass, radiative flux, Doppler shift, circular orbital
speed, the vis-viva equation, free-fall timescale, galaxy rotation curves,
pulsar characteristic age, and the virial theorem. The latter eight concepts
were added from user-provided study guides and remain unverified.

Starter source-linked concepts now cover stellar spectroscopy and composition,
the H-R diagram and stellar evolution, the historical Cepheid period-brightness
result, RR Lyrae variables, the Type Ia light-curve width-luminosity relation,
historical galaxy morphology, multiwavelength astronomy, and multi-messenger
astronomy. Their records are marked partially verified; they do not supply
empirical calibrations. A complete library is still missing spectral and
luminosity-class catalogs, colors, spectral lines, stellar populations,
globular clusters, neutron-star fundamentals, current galaxy morphology
coverage, bulges/disks/arms/halos, star-formation rates, tidal
disruption/tails/bridges, mergers, and rotation-curve datasets.

## Distance methods

| Method | Status |
|---|---|
| Annual trigonometric parallax | Partially implemented; source-backed reciprocal parsec relation. |
| Distance modulus | Partially implemented; extinction is explicitly excluded. |
| Spectroscopic parallax | Not implemented. |
| Cepheid period-luminosity relation | Source-linked historical relation only; no calibration. |
| RR Lyrae period-luminosity relation | Source-linked review concept only; no calibration. |
| Tully-Fisher relation | Not implemented; no calibration. |
| Type Ia supernova distances | Not implemented; a light-curve relation is sourced, but no standardization/calibration workflow exists. |
| Hubble's law | Partially implemented; a sourced linear recession-velocity relation is available. |

## Equations and calculations

The nineteen source-linked seeded equations are annual parallax, Newtonian
two-body Kepler's third law, Newtonian gravitational force, distance modulus,
Wien wavelength displacement, Stefan-Boltzmann luminosity, Hubble's law,
Schwarzschild radius, Rayleigh angular resolution, approximate transit depth,
binary chirp mass, inverse-square luminosity and flux, nonrelativistic Doppler
velocity, circular orbital speed, vis-viva orbital speed, uniform-sphere
free-fall time, enclosed mass from circular rotation, pulsar characteristic
age, and scalar virial equilibrium. The eight additions sourced to study
guides are marked unverified; dimensional checks and successful calculations
do not independently verify their scientific accuracy. This is not a complete
equation library.

Not implemented: luminosity/temperature ratios and radius-solving coverage,
extinction-corrected distance modulus, period-luminosity/Tully-Fisher/SN Ia
calibrations, Kepler's first/second laws, non-circular orbital velocity,
pulsar spin-down luminosity, star-formation-rate calibration, and
ring-expansion age. Available formulas remain idealized and limited to their
stated assumptions.

Four user-provided PDFs are represented in the portable
[`data/sources/manifest.json`](./data/sources/manifest.json), and the DSO guide
is associated with the existing object records by section. The PDFs are not
copied into the repository or database. Rights-aware page extraction and local
text-search infrastructure exists, but no supplied PDF has been indexed;
guide-derived formulas remain unverified.

The engine preserves all mathematical roots and does not infer a physically
preferred root from free-text validity notes. Significant-figure reporting is
a display policy, not uncertainty propagation. The approximate solar-mass
conversion includes a warning and its source citations; its uncertainty is not
propagated. Unverified equations are blocked by default and require an
explicit experimental-use option; partially verified equations are flagged in
calculation results.

## Structured data analysis

Partially implemented: decimal-string CSV validation, positive-temperature /
luminosity log transforms, reversed-temperature H-R SVG plotting, and a
Lomb-Scargle strongest-peak estimate over a caller-specified frequency grid.
The period routine reports alias, grid-resolution, and uncertainty limitations.
These operations require caller-supplied units and source citation.

Not implemented: stellar classification from H-R data, spectral feature
analysis and sourced line references, light-curve plotting and period
uncertainty/significance, rotation-curve analysis and assumption-aware mass
estimates, and general graph/dataset analysis. No image interpretation is
implemented.

## Parser, retrieval, and service boundaries

Implemented but limited: deterministic multi-label intent cues, explicit
numeric/unit extraction, BM25/TF-IDF and character n-gram record ranking,
object/concept/synonym/equation matching, bounded sourced-graph context and
rule inference, explicit abstention, a local unanswered-question queue, and
human-approved curation/relevance feedback. Every derived taxonomy inference
requires two cited premises; graph traversal is capped at two hops. Extracted
quantities are not automatically assigned to variables; callers must supply
symbol-keyed values for a calculation. The parser is not general natural
language understanding or a trained model.

## Verification

Tests exercise the seeded import, source/object/equation matching, retrieval,
calculation cases, units, and service clarification behavior. The full current
test result is recorded in [PROJECT_STATUS.md](./PROJECT_STATUS.md); a passing
suite does not establish scientific completeness.
