"""SQLite schema for the AstroSolver database."""

import sqlite3

SCHEMA_VERSION = 6
V2_TABLES = frozenset(
    {
        "sources",
        "concepts",
        "synonyms",
        "constants",
        "equations",
        "variables",
        "equation_sources",
        "constant_sources",
    }
)
V3_TABLES = V2_TABLES | frozenset(
    {
        "astronomical_objects",
        "object_aliases",
        "object_relationships",
        "object_measurements",
        "object_sources",
        "object_concepts",
        "object_equations",
        "concept_sources",
        "concept_relationships",
        "calibrations",
    }
)
V4_TABLES = V3_TABLES
SOURCE_TABLES = frozenset({"source_documents", "source_pages"})
V5_TABLES = V4_TABLES | SOURCE_TABLES
V6_TABLES = V5_TABLES

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sources (
    source_id INTEGER PRIMARY KEY,
    citation TEXT NOT NULL UNIQUE CHECK (length(trim(citation)) > 0),
    doi TEXT COLLATE NOCASE UNIQUE,
    url TEXT,
    published_year INTEGER CHECK (
        published_year IS NULL OR published_year >= 1
    )
);

CREATE TABLE IF NOT EXISTS concepts (
    concept_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    description TEXT,
    source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
    category TEXT,
    detailed_explanation TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN
            ('unverified', 'partially_verified', 'verified'))
);

CREATE TABLE IF NOT EXISTS synonyms (
    synonym_id INTEGER PRIMARY KEY,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE CASCADE,
    term TEXT NOT NULL COLLATE NOCASE,
    source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
    UNIQUE (concept_id, term)
);

CREATE TABLE IF NOT EXISTS constants (
    constant_id INTEGER PRIMARY KEY,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    primary_source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    primary_source_page TEXT,
    primary_source_chapter TEXT,
    primary_source_section TEXT,
    name TEXT NOT NULL,
    symbol TEXT NOT NULL COLLATE BINARY,
    value TEXT NOT NULL CHECK (length(trim(value)) > 0),
    unit TEXT NOT NULL CHECK (length(trim(unit)) > 0),
    uncertainty TEXT CHECK (
        uncertainty IS NULL OR
        (length(trim(uncertainty)) > 0 AND
         substr(trim(uncertainty), 1, 1) != '-')
    ),
    constant_type TEXT,
    description TEXT,
    applicability_notes TEXT,
    precision_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (precision_status IN
            ('unverified', 'exact', 'measured', 'approximate'))
);

CREATE TABLE IF NOT EXISTS equations (
    equation_id INTEGER PRIMARY KEY,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    primary_source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    primary_source_page TEXT,
    primary_source_chapter TEXT,
    primary_source_section TEXT,
    name TEXT NOT NULL,
    formula TEXT NOT NULL,
    description TEXT,
    category TEXT,
    expression TEXT,
    assumptions TEXT,
    validity_conditions TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN
            ('unverified', 'partially_verified', 'verified'))
);

CREATE TABLE IF NOT EXISTS variables (
    variable_id INTEGER PRIMARY KEY,
    equation_id INTEGER NOT NULL
        REFERENCES equations(equation_id) ON DELETE CASCADE,
    constant_id INTEGER
        REFERENCES constants(constant_id) ON DELETE RESTRICT,
    symbol TEXT NOT NULL COLLATE BINARY,
    name TEXT NOT NULL,
    description TEXT,
    unit TEXT CHECK (unit IS NULL OR length(trim(unit)) > 0),
    definition TEXT,
    physical_dimension TEXT,
    role TEXT NOT NULL DEFAULT 'input' CHECK (length(trim(role)) > 0),
    can_be_unknown INTEGER NOT NULL DEFAULT 1
        CHECK (can_be_unknown IN (0, 1)),
    UNIQUE (equation_id, symbol)
);

CREATE TABLE IF NOT EXISTS equation_sources (
    equation_source_id INTEGER PRIMARY KEY,
    equation_id INTEGER NOT NULL
        REFERENCES equations(equation_id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_role TEXT NOT NULL DEFAULT 'supporting'
        CHECK (length(trim(source_role)) > 0),
    page TEXT,
    chapter TEXT,
    section TEXT
);

CREATE TABLE IF NOT EXISTS constant_sources (
    constant_source_id INTEGER PRIMARY KEY,
    constant_id INTEGER NOT NULL
        REFERENCES constants(constant_id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_role TEXT NOT NULL DEFAULT 'supporting'
        CHECK (length(trim(source_role)) > 0),
    page TEXT,
    chapter TEXT,
    section TEXT
);

CREATE TABLE IF NOT EXISTS astronomical_objects (
    object_id INTEGER PRIMARY KEY,
    primary_name TEXT NOT NULL COLLATE NOCASE UNIQUE
        CHECK (length(trim(primary_name)) > 0),
    object_type TEXT NOT NULL CHECK (length(trim(object_type)) > 0),
    subtype TEXT,
    constellation TEXT,
    ra TEXT CHECK (ra IS NULL OR length(trim(ra)) > 0),
    dec TEXT CHECK (dec IS NULL OR length(trim(dec)) > 0),
    coordinate_frame TEXT NOT NULL DEFAULT 'ICRS'
        CHECK (length(trim(coordinate_frame)) > 0),
    coordinate_epoch TEXT,
    distance_value TEXT CHECK (
        distance_value IS NULL OR length(trim(distance_value)) > 0
    ),
    distance_unit TEXT CHECK (
        distance_unit IS NULL OR length(trim(distance_unit)) > 0
    ),
    distance_uncertainty TEXT CHECK (
        distance_uncertainty IS NULL OR
        (length(trim(distance_uncertainty)) > 0 AND
         substr(trim(distance_uncertainty), 1, 1) != '-')
    ),
    apparent_magnitude TEXT CHECK (
        apparent_magnitude IS NULL OR length(trim(apparent_magnitude)) > 0
    ),
    absolute_magnitude TEXT CHECK (
        absolute_magnitude IS NULL OR length(trim(absolute_magnitude)) > 0
    ),
    redshift TEXT CHECK (redshift IS NULL OR length(trim(redshift)) > 0),
    angular_size TEXT CHECK (
        angular_size IS NULL OR length(trim(angular_size)) > 0
    ),
    angular_size_unit TEXT CHECK (
        angular_size_unit IS NULL OR length(trim(angular_size_unit)) > 0
    ),
    physical_size TEXT CHECK (
        physical_size IS NULL OR length(trim(physical_size)) > 0
    ),
    physical_size_unit TEXT CHECK (
        physical_size_unit IS NULL OR length(trim(physical_size_unit)) > 0
    ),
    morphological_class TEXT,
    description TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN
            ('unverified', 'partially_verified', 'verified')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (
        (distance_value IS NULL AND distance_unit IS NULL) OR
        (distance_value IS NOT NULL AND distance_unit IS NOT NULL)
    ),
    CHECK (distance_uncertainty IS NULL OR distance_value IS NOT NULL)
);

CREATE TABLE IF NOT EXISTS object_aliases (
    alias_id INTEGER PRIMARY KEY,
    object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    alias TEXT NOT NULL COLLATE NOCASE CHECK (length(trim(alias)) > 0),
    alias_type TEXT NOT NULL CHECK (length(trim(alias_type)) > 0),
    source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
    UNIQUE (object_id, alias)
);

CREATE TABLE IF NOT EXISTS object_relationships (
    relationship_id INTEGER PRIMARY KEY,
    source_object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    target_object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    relationship_type TEXT NOT NULL
        CHECK (length(trim(relationship_type)) > 0),
    description TEXT,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    confidence_or_status TEXT NOT NULL DEFAULT 'reported'
        CHECK (length(trim(confidence_or_status)) > 0),
    CHECK (source_object_id != target_object_id),
    UNIQUE (
        source_object_id,
        target_object_id,
        relationship_type,
        source_id
    )
);

CREATE TABLE IF NOT EXISTS object_measurements (
    measurement_id INTEGER PRIMARY KEY,
    object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    property_name TEXT NOT NULL COLLATE NOCASE
        CHECK (length(trim(property_name)) > 0),
    value TEXT NOT NULL CHECK (length(trim(value)) > 0),
    unit TEXT NOT NULL CHECK (length(trim(unit)) > 0),
    uncertainty TEXT CHECK (
        uncertainty IS NULL OR
        (length(trim(uncertainty)) > 0 AND
         substr(trim(uncertainty), 1, 1) != '-')
    ),
    uncertainty_plus TEXT CHECK (
        uncertainty_plus IS NULL OR
        (length(trim(uncertainty_plus)) > 0 AND
         substr(trim(uncertainty_plus), 1, 1) != '-')
    ),
    uncertainty_minus TEXT CHECK (
        uncertainty_minus IS NULL OR
        (length(trim(uncertainty_minus)) > 0 AND
         substr(trim(uncertainty_minus), 1, 1) != '-')
    ),
    measurement_method TEXT,
    observation_date TEXT,
    band TEXT,
    epoch TEXT,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_page TEXT,
    source_chapter TEXT,
    source_section TEXT,
    notes TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN
            ('unverified', 'partially_verified', 'verified'))
);

CREATE TABLE IF NOT EXISTS object_sources (
    object_source_id INTEGER PRIMARY KEY,
    object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_role TEXT NOT NULL DEFAULT 'reference'
        CHECK (length(trim(source_role)) > 0),
    page TEXT,
    chapter TEXT,
    section TEXT
);

CREATE TABLE IF NOT EXISTS object_concepts (
    object_concept_id INTEGER PRIMARY KEY,
    object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    relationship_type TEXT NOT NULL DEFAULT 'associated'
        CHECK (length(trim(relationship_type)) > 0),
    source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
    UNIQUE (object_id, concept_id, relationship_type)
);

CREATE TABLE IF NOT EXISTS object_equations (
    object_equation_id INTEGER PRIMARY KEY,
    object_id INTEGER NOT NULL
        REFERENCES astronomical_objects(object_id) ON DELETE RESTRICT,
    equation_id INTEGER NOT NULL
        REFERENCES equations(equation_id) ON DELETE RESTRICT,
    relationship_type TEXT NOT NULL DEFAULT 'relevant'
        CHECK (length(trim(relationship_type)) > 0),
    source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
    UNIQUE (object_id, equation_id, relationship_type)
);

CREATE TABLE IF NOT EXISTS concept_sources (
    concept_source_id INTEGER PRIMARY KEY,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_role TEXT NOT NULL DEFAULT 'reference'
        CHECK (length(trim(source_role)) > 0),
    page TEXT,
    chapter TEXT,
    section TEXT
);

CREATE TABLE IF NOT EXISTS concept_relationships (
    concept_relationship_id INTEGER PRIMARY KEY,
    concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    related_concept_id INTEGER NOT NULL
        REFERENCES concepts(concept_id) ON DELETE RESTRICT,
    relationship_type TEXT NOT NULL
        CHECK (length(trim(relationship_type)) > 0),
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    description TEXT,
    CHECK (concept_id != related_concept_id),
    UNIQUE (concept_id, related_concept_id, relationship_type, source_id)
);

CREATE TABLE IF NOT EXISTS calibrations (
    calibration_id INTEGER PRIMARY KEY,
    equation_id INTEGER
        REFERENCES equations(equation_id) ON DELETE RESTRICT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    calibration_form TEXT NOT NULL
        CHECK (length(trim(calibration_form)) > 0),
    coefficients_json TEXT NOT NULL
        CHECK (length(trim(coefficients_json)) > 0),
    photometric_band TEXT,
    applicable_population TEXT NOT NULL
        CHECK (length(trim(applicable_population)) > 0),
    velocity_convention TEXT,
    minimum_period TEXT,
    maximum_period TEXT,
    uncertainty TEXT,
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    source_page TEXT,
    source_chapter TEXT,
    source_section TEXT,
    validity_notes TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN
            ('unverified', 'partially_verified', 'verified')),
    UNIQUE (name, source_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_equation_source_locator
    ON equation_sources (
        equation_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    );
CREATE UNIQUE INDEX IF NOT EXISTS uq_constant_source_locator
    ON constant_sources (
        constant_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    );
CREATE UNIQUE INDEX IF NOT EXISTS uq_object_source_locator
    ON object_sources (
        object_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    );
CREATE UNIQUE INDEX IF NOT EXISTS uq_concept_source_locator
    ON concept_sources (
        concept_id,
        source_id,
        source_role,
        COALESCE(page, ''),
        COALESCE(chapter, ''),
        COALESCE(section, '')
    );

CREATE INDEX IF NOT EXISTS idx_concepts_source_id
    ON concepts(source_id);
CREATE INDEX IF NOT EXISTS idx_synonyms_source_id
    ON synonyms(source_id);
CREATE INDEX IF NOT EXISTS idx_constants_concept_symbol
    ON constants(concept_id, symbol);
CREATE INDEX IF NOT EXISTS idx_constants_primary_source_id
    ON constants(primary_source_id);
CREATE INDEX IF NOT EXISTS idx_equations_concept_name
    ON equations(concept_id, name);
CREATE INDEX IF NOT EXISTS idx_equations_primary_source_id
    ON equations(primary_source_id);
CREATE INDEX IF NOT EXISTS idx_variables_constant_id
    ON variables(constant_id);
CREATE INDEX IF NOT EXISTS idx_equation_sources_source_id
    ON equation_sources(source_id);
CREATE INDEX IF NOT EXISTS idx_constant_sources_source_id
    ON constant_sources(source_id);
CREATE INDEX IF NOT EXISTS idx_object_aliases_alias
    ON object_aliases(alias COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_object_relationships_source_object
    ON object_relationships(source_object_id);
CREATE INDEX IF NOT EXISTS idx_object_relationships_target_object
    ON object_relationships(target_object_id);
CREATE INDEX IF NOT EXISTS idx_object_measurements_object_property
    ON object_measurements(object_id, property_name);
CREATE INDEX IF NOT EXISTS idx_object_measurements_source_id
    ON object_measurements(source_id);
CREATE INDEX IF NOT EXISTS idx_object_sources_source_id
    ON object_sources(source_id);
CREATE INDEX IF NOT EXISTS idx_object_concepts_concept_id
    ON object_concepts(concept_id);
CREATE INDEX IF NOT EXISTS idx_object_equations_equation_id
    ON object_equations(equation_id);
CREATE INDEX IF NOT EXISTS idx_concept_sources_source_id
    ON concept_sources(source_id);
CREATE INDEX IF NOT EXISTS idx_concept_relationships_related_concept_id
    ON concept_relationships(related_concept_id);
CREATE INDEX IF NOT EXISTS idx_calibrations_equation_id
    ON calibrations(equation_id);
CREATE INDEX IF NOT EXISTS idx_calibrations_source_id
    ON calibrations(source_id);
"""

SOURCE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS source_documents (
    document_key TEXT NOT NULL PRIMARY KEY
        CHECK (length(trim(document_key)) > 0),
    source_id INTEGER NOT NULL
        REFERENCES sources(source_id) ON DELETE RESTRICT,
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    filename TEXT NOT NULL CHECK (length(trim(filename)) > 0),
    relative_path TEXT CHECK (
        relative_path IS NULL OR (
            length(trim(relative_path)) > 0 AND
            substr(relative_path, 1, 1) != '/' AND
            substr(relative_path, 1, 1) != char(92) AND
            instr(relative_path, char(92)) = 0 AND
            instr(relative_path, ':') = 0 AND
            instr('/' || relative_path || '/', '/../') = 0
        )
    ),
    canonical_url TEXT,
    sha256 TEXT CHECK (sha256 IS NULL OR length(sha256) = 64),
    license_id TEXT,
    reuse_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (reuse_status IN
            ('unknown', 'conditional', 'permitted', 'prohibited')),
    reuse_notes TEXT NOT NULL DEFAULT '',
    locators_json TEXT NOT NULL DEFAULT '[]'
        CHECK (length(trim(locators_json)) > 0),
    extraction_status TEXT NOT NULL DEFAULT 'not_started'
        CHECK (extraction_status IN
            ('not_started', 'indexed', 'no_text', 'failed')),
    page_count INTEGER CHECK (page_count IS NULL OR page_count >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_id, filename)
);

CREATE TABLE IF NOT EXISTS source_pages (
    page_id INTEGER PRIMARY KEY,
    document_key TEXT NOT NULL
        REFERENCES source_documents(document_key)
            ON DELETE CASCADE ON UPDATE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number >= 1),
    page_label TEXT,
    section_locator TEXT,
    page_text TEXT NOT NULL,
    UNIQUE (document_key, page_number)
);

CREATE INDEX IF NOT EXISTS idx_source_documents_source_id
    ON source_documents(source_id);
CREATE INDEX IF NOT EXISTS idx_source_pages_document_page
    ON source_pages(document_key, page_number);
"""

_SOURCE_FTS_SQL = (
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS source_page_fts
    USING fts5(page_text, content='source_pages', content_rowid='page_id')
    """,
    """
    CREATE TRIGGER IF NOT EXISTS source_pages_ai
    AFTER INSERT ON source_pages BEGIN
        INSERT INTO source_page_fts(rowid, page_text)
        VALUES (new.page_id, new.page_text);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS source_pages_ad
    AFTER DELETE ON source_pages BEGIN
        INSERT INTO source_page_fts(source_page_fts, rowid, page_text)
        VALUES ('delete', old.page_id, old.page_text);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS source_pages_au
    AFTER UPDATE OF page_text ON source_pages BEGIN
        INSERT INTO source_page_fts(source_page_fts, rowid, page_text)
        VALUES ('delete', old.page_id, old.page_text);
        INSERT INTO source_page_fts(rowid, page_text)
        VALUES (new.page_id, new.page_text);
    END
    """,
)


def execute_schema(connection: sqlite3.Connection) -> None:
    """Execute the static schema one statement at a time."""
    _execute_statements(connection, SCHEMA_SQL)


def execute_source_schema(connection: sqlite3.Connection) -> None:
    """Create the document metadata and extracted-page tables."""
    _execute_statements(connection, SOURCE_SCHEMA_SQL)


def enable_source_fts(connection: sqlite3.Connection) -> bool:
    """Enable FTS5 when available; callers may use a deterministic SQL fallback."""
    try:
        connection.execute(_SOURCE_FTS_SQL[0])
    except sqlite3.OperationalError as error:
        if "no such module: fts5" in str(error).casefold():
            return False
        raise
    for statement in _SOURCE_FTS_SQL[1:]:
        connection.execute(statement)
    return True


def _execute_statements(connection: sqlite3.Connection, sql: str) -> None:
    """Execute a static SQL script without implicitly committing a transaction."""
    statement = ""
    for line in sql.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            if statement.strip():
                connection.execute(statement)
            statement = ""

    if statement.strip():
        raise sqlite3.ProgrammingError("Incomplete SQL statement in schema SQL")
