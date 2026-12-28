import sqlite3
import sys

import pytest

from astrosolver.db.schema import SCHEMA_VERSION
from astrosolver.db.setup import connect, initialize


@pytest.fixture
def database():
    connection = connect(":memory:")
    initialize(connection)
    try:
        yield connection
    finally:
        connection.close()


def _insert_source(database, citation):
    return database.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        (citation,),
    ).lastrowid


def _insert_concept(database, name="test concept", source_id=None):
    return database.execute(
        "INSERT INTO concepts (name, source_id) VALUES (?, ?)",
        (name, source_id),
    ).lastrowid


def _insert_equation(database, concept_id, source_id, name="test equation"):
    return database.execute(
        "INSERT INTO equations "
        "(concept_id, primary_source_id, name, formula) "
        "VALUES (?, ?, ?, ?)",
        (concept_id, source_id, name, "test expression"),
    ).lastrowid


def test_schema_initialization_creates_all_tables(database):
    table_names = (
        "sources",
        "concepts",
        "synonyms",
        "constants",
        "equations",
        "variables",
        "equation_sources",
        "constant_sources",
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
    )
    placeholders = ", ".join("?" for _ in table_names)
    rows = database.execute(
        f"SELECT name FROM sqlite_master WHERE type = ? "
        f"AND name IN ({placeholders})",
        ("table", *table_names),
    ).fetchall()

    assert {row[0] for row in rows} == set(table_names)
    assert database.execute("PRAGMA user_version").fetchone() == (
        SCHEMA_VERSION,
    )


def test_schema_initialization_is_idempotent(database):
    _insert_source(database, "test source")
    database.commit()
    initialize(database)
    initialize(database)

    source_count = database.execute(
        "SELECT COUNT(*) FROM sources WHERE citation = ?",
        ("test source",),
    ).fetchone()[0]
    assert source_count == 1
    assert database.execute("PRAGMA user_version").fetchone() == (
        SCHEMA_VERSION,
    )


def test_foreign_key_enforcement_is_enabled(database):
    assert database.execute("PRAGMA foreign_keys").fetchone() == (1,)

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO synonyms (concept_id, term) VALUES (?, ?)",
            (999, "missing concept"),
        )


def test_deleting_equation_cascades_to_variables(database):
    source_id = _insert_source(database, "primary source")
    supplemental_source_id = _insert_source(database, "supplemental source")
    concept_id = _insert_concept(database)
    equation_id = _insert_equation(database, concept_id, source_id)
    database.execute(
        "INSERT INTO variables (equation_id, symbol, name) VALUES (?, ?, ?)",
        (equation_id, "x", "test variable"),
    )
    database.execute(
        "INSERT INTO equation_sources "
        "(equation_id, source_id, page, chapter, section) "
        "VALUES (?, ?, ?, ?, ?)",
        (equation_id, supplemental_source_id, "12", "2", "2.1"),
    )

    database.execute(
        "DELETE FROM equations WHERE equation_id = ?",
        (equation_id,),
    )

    assert database.execute(
        "SELECT COUNT(*) FROM variables WHERE equation_id = ?",
        (equation_id,),
    ).fetchone() == (0,)
    assert database.execute(
        "SELECT COUNT(*) FROM equation_sources WHERE equation_id = ?",
        (equation_id,),
    ).fetchone() == (0,)


def test_required_and_unique_constraints(database):
    with pytest.raises(sqlite3.IntegrityError):
        database.execute("INSERT INTO sources DEFAULT VALUES")

    source_id = _insert_source(database, "test source")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_source(database, "test source")

    concept_id = _insert_concept(database)
    with pytest.raises(sqlite3.IntegrityError):
        _insert_concept(database, "TEST CONCEPT")

    database.execute(
        "INSERT INTO synonyms (concept_id, term) VALUES (?, ?)",
        (concept_id, "sample term"),
    )
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO synonyms (concept_id, term) VALUES (?, ?)",
            (concept_id, "SAMPLE TERM"),
        )

    equation_id = _insert_equation(database, concept_id, source_id)
    database.execute(
        "INSERT INTO variables (equation_id, symbol, name) VALUES (?, ?, ?)",
        (equation_id, "x", "first test variable"),
    )
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO variables (equation_id, symbol, name) VALUES (?, ?, ?)",
            (equation_id, "x", "duplicate test variable"),
        )


def test_constants_and_equations_require_valid_sources(database):
    concept_id = _insert_concept(database)

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO constants "
            "(concept_id, primary_source_id, name, symbol, value, unit) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                concept_id,
                999,
                "test constant",
                "test_symbol",
                "17.3",
                "dimensionless",
            ),
        )

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO equations "
            "(concept_id, primary_source_id, name, formula) "
            "VALUES (?, ?, ?, ?)",
            (concept_id, 999, "test equation", "test expression"),
        )


def test_variable_symbols_are_case_sensitive(database):
    source_id = _insert_source(database, "test source")
    concept_id = _insert_concept(database)
    equation_id = _insert_equation(database, concept_id, source_id)

    database.execute(
        "INSERT INTO variables (equation_id, symbol, name) VALUES (?, ?, ?)",
        (equation_id, "x", "lowercase variable"),
    )
    database.execute(
        "INSERT INTO variables (equation_id, symbol, name) VALUES (?, ?, ?)",
        (equation_id, "X", "uppercase variable"),
    )

    symbols = database.execute(
        "SELECT symbol FROM variables WHERE equation_id = ? ORDER BY symbol",
        (equation_id,),
    ).fetchall()
    assert symbols == [("X",), ("x",)]


def test_decimal_values_and_units_use_documented_storage(database):
    source_id = _insert_source(database, "test source")
    concept_id = _insert_concept(database)
    constant_id = database.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit, "
        "uncertainty) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            source_id,
            "test decimal value",
            "test_constant",
            "1.2300",
            "meter",
            "0.0010",
        ),
    ).lastrowid

    value, unit, uncertainty = database.execute(
        "SELECT value, unit, uncertainty FROM constants "
        "WHERE constant_id = ?",
        (constant_id,),
    ).fetchone()
    assert (value, unit, uncertainty) == ("1.2300", "meter", "0.0010")

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO constants "
            "(concept_id, primary_source_id, name, symbol, value, unit) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                concept_id,
                source_id,
                "empty value",
                "empty_value",
                "",
                "dimensionless",
            ),
        )

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO constants "
            "(concept_id, primary_source_id, name, symbol, value, unit, "
            "uncertainty) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                concept_id,
                source_id,
                "negative uncertainty",
                "negative_uncertainty",
                "1",
                "dimensionless",
                "-0.1",
            ),
        )


def test_equations_and_constants_support_multiple_located_sources(database):
    primary_source_id = _insert_source(database, "primary source")
    additional_source_id = _insert_source(database, "additional source")
    concept_id = _insert_concept(database)
    equation_id = _insert_equation(database, concept_id, primary_source_id)
    constant_id = database.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            primary_source_id,
            "test constant",
            "test_constant",
            "3.1400",
            "dimensionless",
        ),
    ).lastrowid

    database.execute(
        "UPDATE equations SET primary_source_page = ?, "
        "primary_source_chapter = ?, primary_source_section = ? "
        "WHERE equation_id = ?",
        ("4", "1", "1.2", equation_id),
    )
    database.execute(
        "INSERT INTO equation_sources "
        "(equation_id, source_id, source_role, page, chapter, section) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (equation_id, additional_source_id, "derivation", "8-9", "2", "2.3"),
    )
    database.execute(
        "INSERT INTO constant_sources "
        "(constant_id, source_id, page, chapter, section) "
        "VALUES (?, ?, ?, ?, ?)",
        (constant_id, additional_source_id, "15", "3", "3.1"),
    )

    equation_citations = database.execute(
        "SELECT source_id, page, chapter, section FROM equation_sources "
        "WHERE equation_id = ?",
        (equation_id,),
    ).fetchall()
    constant_citations = database.execute(
        "SELECT source_id, page, chapter, section FROM constant_sources "
        "WHERE constant_id = ?",
        (constant_id,),
    ).fetchall()
    assert equation_citations == [(additional_source_id, "8-9", "2", "2.3")]
    assert constant_citations == [(additional_source_id, "15", "3", "3.1")]
    assert database.execute(
        "SELECT primary_source_page, primary_source_chapter, "
        "primary_source_section FROM equations WHERE equation_id = ?",
        (equation_id,),
    ).fetchone() == ("4", "1", "1.2")

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "INSERT INTO equation_sources "
            "(equation_id, source_id, source_role, page, chapter, section) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (equation_id, additional_source_id, "derivation", "8-9", "2", "2.3"),
        )

    database.execute(
        "DELETE FROM constants WHERE constant_id = ?",
        (constant_id,),
    )
    assert database.execute(
        "SELECT COUNT(*) FROM constant_sources WHERE constant_id = ?",
        (constant_id,),
    ).fetchone() == (0,)


def test_source_deletion_is_restricted_for_all_provenance_relationships(database):
    equation_source_id = _insert_source(database, "equation source")
    constant_source_id = _insert_source(database, "constant source")
    equation_reference_id = _insert_source(database, "equation reference")
    constant_reference_id = _insert_source(database, "constant reference")
    concept_id = _insert_concept(database)
    equation_id = _insert_equation(database, concept_id, equation_source_id)
    constant_id = database.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            constant_source_id,
            "test constant",
            "test_constant",
            "2",
            "dimensionless",
        ),
    ).lastrowid
    database.execute(
        "INSERT INTO equation_sources (equation_id, source_id) VALUES (?, ?)",
        (equation_id, equation_reference_id),
    )
    database.execute(
        "INSERT INTO constant_sources (constant_id, source_id) VALUES (?, ?)",
        (constant_id, constant_reference_id),
    )

    for source_id in (
        equation_source_id,
        constant_source_id,
        equation_reference_id,
        constant_reference_id,
    ):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "DELETE FROM sources WHERE source_id = ?",
                (source_id,),
            )


def test_source_deletion_is_restricted_for_concept_and_synonym_sources(database):
    concept_source_id = _insert_source(database, "concept source")
    synonym_source_id = _insert_source(database, "synonym source")
    concept_id = _insert_concept(database, source_id=concept_source_id)
    database.execute(
        "INSERT INTO synonyms (concept_id, term, source_id) VALUES (?, ?, ?)",
        (concept_id, "test synonym", synonym_source_id),
    )

    for source_id in (concept_source_id, synonym_source_id):
        with pytest.raises(sqlite3.IntegrityError):
            database.execute(
                "DELETE FROM sources WHERE source_id = ?",
                (source_id,),
            )


def test_concept_deletion_cascades_synonyms_and_restricts_scientific_records(
    database,
):
    source_id = _insert_source(database, "test source")
    concept_id = _insert_concept(database)
    database.execute(
        "INSERT INTO synonyms (concept_id, term) VALUES (?, ?)",
        (concept_id, "test synonym"),
    )
    equation_id = _insert_equation(database, concept_id, source_id)

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "DELETE FROM concepts WHERE concept_id = ?",
            (concept_id,),
        )

    database.execute(
        "DELETE FROM equations WHERE equation_id = ?",
        (equation_id,),
    )
    constant_id = database.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            source_id,
            "test constant",
            "test_constant",
            "6.25",
            "dimensionless",
        ),
    ).lastrowid
    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "DELETE FROM concepts WHERE concept_id = ?",
            (concept_id,),
        )
    database.execute(
        "DELETE FROM constants WHERE constant_id = ?",
        (constant_id,),
    )
    database.execute(
        "DELETE FROM concepts WHERE concept_id = ?",
        (concept_id,),
    )
    assert database.execute(
        "SELECT COUNT(*) FROM synonyms WHERE concept_id = ?",
        (concept_id,),
    ).fetchone() == (0,)


def test_deleting_constant_referenced_by_variable_is_restricted(database):
    source_id = _insert_source(database, "test source")
    concept_id = _insert_concept(database)
    equation_id = _insert_equation(database, concept_id, source_id)
    constant_id = database.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            source_id,
            "test constant",
            "test_constant",
            "5",
            "dimensionless",
        ),
    ).lastrowid
    database.execute(
        "INSERT INTO variables "
        "(equation_id, constant_id, symbol, name) VALUES (?, ?, ?, ?)",
        (equation_id, constant_id, "k", "test variable"),
    )

    with pytest.raises(sqlite3.IntegrityError):
        database.execute(
            "DELETE FROM constants WHERE constant_id = ?",
            (constant_id,),
        )


@pytest.mark.parametrize("version", (0, 1))
def test_migration_preserves_legacy_data_and_sets_schema_version(version):
    connection = connect(":memory:")
    _create_v1_database(connection, version=version)
    try:
        initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (
            SCHEMA_VERSION,
        )
        assert connection.execute(
            "SELECT citation FROM sources WHERE source_id = ?",
            (1,),
        ).fetchone() == ("legacy source",)
        assert connection.execute(
            "SELECT source_id FROM concepts WHERE concept_id = ?",
            (1,),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT source_id FROM synonyms WHERE synonym_id = ?",
            (1,),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT primary_source_id, value, uncertainty FROM constants "
            "WHERE constant_id = ?",
            (1,),
        ).fetchone() == (1, "1.25", "0.125")
        assert connection.execute(
            "SELECT primary_source_id, formula FROM equations "
            "WHERE equation_id = ?",
            (1,),
        ).fetchone() == (1, "legacy expression")
        assert connection.execute(
            "SELECT constant_id, symbol FROM variables WHERE variable_id = ?",
            (1,),
        ).fetchone() == (1, "q")
        assert connection.execute(
            "SELECT payload FROM unrelated_data"
        ).fetchone() == ("keep this row",)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        connection.close()


def test_failed_migration_rolls_back_without_losing_legacy_data():
    connection = connect(":memory:")
    _create_v1_database(connection, version=1, constant_value="not-a-decimal")
    try:
        with pytest.raises(ValueError, match="valid decimal"):
            initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (1,)
        assert connection.execute(
            "SELECT value FROM constants WHERE constant_id = ?",
            (1,),
        ).fetchone() == ("not-a-decimal",)
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "astrosolver_v1_constants"),
        ).fetchone() is None
    finally:
        connection.close()


def test_v2_migration_preserves_data_and_adds_version_3_fields():
    connection = connect(":memory:")
    _create_v2_database(connection)
    try:
        initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (
            SCHEMA_VERSION,
        )
        assert connection.execute(
            "SELECT citation FROM sources WHERE source_id = ?",
            (1,),
        ).fetchone() == ("v2 source",)
        assert connection.execute(
            "SELECT value, uncertainty FROM constants WHERE constant_id = ?",
            (1,),
        ).fetchone() == ("1.2300", "0.0100")
        assert connection.execute(
            "SELECT expression, verification_status FROM equations "
            "WHERE equation_id = ?",
            (1,),
        ).fetchone() == (None, "unverified")
        assert connection.execute(
            "SELECT role, can_be_unknown FROM variables WHERE variable_id = ?",
            (1,),
        ).fetchone() == ("input", 1)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

        initialize(connection)
        assert connection.execute(
            "SELECT COUNT(*) FROM sources WHERE citation = ?",
            ("v2 source",),
        ).fetchone() == (1,)
    finally:
        connection.close()


def test_v2_migration_rejects_conflicting_schema_objects_before_changes():
    connection = connect(":memory:")
    _create_v2_database(connection)
    connection.execute(
        "CREATE VIEW astronomical_objects AS SELECT 1 AS object_id"
    )
    connection.commit()
    try:
        with pytest.raises(RuntimeError, match="conflicting schema objects"):
            initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (2,)
        concept_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(concepts)")
        }
        assert "category" not in concept_columns
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("view", "astronomical_objects"),
        ).fetchone() == ("astronomical_objects",)
    finally:
        connection.close()


def test_v2_migration_rolls_back_ddl_when_schema_creation_fails(monkeypatch):
    import astrosolver.db.migrations.v2_to_v4 as migration

    connection = connect(":memory:")
    _create_v2_database(connection)
    original_execute_schema = migration.execute_schema

    def execute_schema_then_fail(target_connection):
        original_execute_schema(target_connection)
        raise sqlite3.OperationalError("injected migration failure")

    monkeypatch.setattr(migration, "execute_schema", execute_schema_then_fail)
    try:
        with pytest.raises(sqlite3.OperationalError, match="injected"):
            initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (2,)
        concept_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(concepts)")
        }
        assert "category" not in concept_columns
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "astronomical_objects"),
        ).fetchone() is None
    finally:
        connection.close()


def test_v3_migration_adds_locator_uniqueness_without_losing_records():
    connection = connect(":memory:")
    initialize(connection)
    source_id = connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("v3 source",),
    ).lastrowid
    object_id = connection.execute(
        "INSERT INTO astronomical_objects (primary_name, object_type) "
        "VALUES (?, ?)",
        ("v3 object", "star"),
    ).lastrowid
    connection.execute(
        "INSERT INTO object_sources (object_id, source_id) VALUES (?, ?)",
        (object_id, source_id),
    )
    connection.execute("DROP INDEX uq_object_source_locator")
    connection.execute("DROP INDEX uq_concept_source_locator")
    for trigger in (
        "source_pages_ai",
        "source_pages_ad",
        "source_pages_au",
    ):
        connection.execute(f"DROP TRIGGER {trigger}")
    connection.execute("DROP TABLE source_page_fts")
    connection.execute("DROP TABLE source_pages")
    connection.execute("DROP TABLE source_documents")
    connection.execute("PRAGMA user_version = 3")
    connection.commit()

    try:
        initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (
            SCHEMA_VERSION,
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM object_sources WHERE object_id = ?",
            (object_id,),
        ).fetchone() == (1,)
        index_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = ?",
                ("index",),
            )
        }
        assert "uq_object_source_locator" in index_names
        assert "uq_concept_source_locator" in index_names
    finally:
        connection.close()


def test_v3_migration_rolls_back_when_existing_duplicate_links_conflict():
    connection = connect(":memory:")
    initialize(connection)
    source_id = connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("duplicate source",),
    ).lastrowid
    object_id = connection.execute(
        "INSERT INTO astronomical_objects (primary_name, object_type) "
        "VALUES (?, ?)",
        ("duplicate object", "star"),
    ).lastrowid
    connection.execute("DROP INDEX uq_object_source_locator")
    connection.execute("DROP INDEX uq_concept_source_locator")
    connection.executemany(
        "INSERT INTO object_sources (object_id, source_id) VALUES (?, ?)",
        ((object_id, source_id), (object_id, source_id)),
    )
    connection.execute("PRAGMA user_version = 3")
    connection.commit()

    try:
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):
            initialize(connection)

        assert connection.execute("PRAGMA user_version").fetchone() == (3,)
        assert connection.execute(
            "SELECT COUNT(*) FROM object_sources WHERE object_id = ?",
            (object_id,),
        ).fetchone() == (2,)
        index_names = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = ?",
                ("index",),
            )
        }
        assert "uq_object_source_locator" not in index_names
    finally:
        connection.close()


def test_current_schema_validation_rejects_missing_uniqueness_index():
    connection = connect(":memory:")
    initialize(connection)
    connection.execute("DROP INDEX uq_concept_source_locator")
    connection.commit()
    try:
        with pytest.raises(RuntimeError, match="missing or non-unique indexes"):
            initialize(connection)
    finally:
        connection.close()


def test_current_schema_validation_rejects_non_unique_locator_indexes():
    connection = connect(":memory:")
    initialize(connection)
    connection.execute("DROP INDEX uq_concept_source_locator")
    connection.execute(
        "CREATE INDEX uq_concept_source_locator ON concept_sources(concept_id)"
    )
    connection.commit()
    try:
        with pytest.raises(RuntimeError, match="missing or non-unique indexes"):
            initialize(connection)
    finally:
        connection.close()


def test_initialize_rejects_an_active_transaction():
    connection = connect(":memory:")
    connection.execute("CREATE TABLE unrelated (value TEXT)")
    connection.execute(
        "INSERT INTO unrelated (value) VALUES (?)",
        ("preserve me",),
    )
    try:
        with pytest.raises(sqlite3.OperationalError, match="active transaction"):
            initialize(connection)
        assert connection.execute(
            "SELECT value FROM unrelated"
        ).fetchone() == ("preserve me",)
    finally:
        connection.rollback()
        connection.close()


def test_initialize_rejects_newer_schema_versions():
    connection = connect(":memory:")
    connection.execute("PRAGMA user_version = 999")
    try:
        with pytest.raises(RuntimeError, match="newer than supported"):
            initialize(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (999,)
    finally:
        connection.close()


@pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="sqlite3 autocommit parameter is available starting in Python 3.12",
)
def test_initialize_commits_explicit_transaction_in_autocommit_mode():
    connection = sqlite3.connect(":memory:", autocommit=True)
    try:
        initialize(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (
            SCHEMA_VERSION,
        )
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = ? AND name = ?",
            ("table", "equations"),
        ).fetchone() == ("equations",)
    finally:
        connection.close()


def _create_v1_database(connection, version=1, constant_value=1.25):
    connection.executescript(
        """
        CREATE TABLE sources (
            source_id INTEGER PRIMARY KEY,
            citation TEXT NOT NULL UNIQUE,
            doi TEXT COLLATE NOCASE UNIQUE,
            url TEXT,
            published_year INTEGER CHECK (
                published_year IS NULL OR published_year >= 1
            )
        );
        CREATE TABLE concepts (
            concept_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            description TEXT,
            source_id INTEGER REFERENCES sources(source_id) ON DELETE SET NULL
        );
        CREATE TABLE synonyms (
            synonym_id INTEGER PRIMARY KEY,
            concept_id INTEGER NOT NULL
                REFERENCES concepts(concept_id) ON DELETE CASCADE,
            term TEXT NOT NULL COLLATE NOCASE,
            source_id INTEGER REFERENCES sources(source_id) ON DELETE SET NULL,
            UNIQUE (concept_id, term)
        );
        CREATE TABLE constants (
            constant_id INTEGER PRIMARY KEY,
            concept_id INTEGER NOT NULL
                REFERENCES concepts(concept_id) ON DELETE RESTRICT,
            source_id INTEGER NOT NULL
                REFERENCES sources(source_id) ON DELETE RESTRICT,
            name TEXT NOT NULL,
            symbol TEXT NOT NULL,
            value REAL NOT NULL,
            unit TEXT NOT NULL,
            uncertainty REAL CHECK (uncertainty IS NULL OR uncertainty >= 0),
            UNIQUE (source_id, symbol)
        );
        CREATE TABLE equations (
            equation_id INTEGER PRIMARY KEY,
            concept_id INTEGER NOT NULL
                REFERENCES concepts(concept_id) ON DELETE RESTRICT,
            source_id INTEGER NOT NULL
                REFERENCES sources(source_id) ON DELETE RESTRICT,
            name TEXT NOT NULL,
            formula TEXT NOT NULL,
            description TEXT,
            UNIQUE (source_id, name)
        );
        CREATE TABLE variables (
            variable_id INTEGER PRIMARY KEY,
            equation_id INTEGER NOT NULL
                REFERENCES equations(equation_id) ON DELETE CASCADE,
            constant_id INTEGER
                REFERENCES constants(constant_id) ON DELETE SET NULL,
            symbol TEXT NOT NULL COLLATE NOCASE,
            name TEXT NOT NULL,
            description TEXT,
            unit TEXT,
            UNIQUE (equation_id, symbol)
        );
        CREATE INDEX idx_concepts_source_id ON concepts(source_id);
        CREATE INDEX idx_synonyms_source_id ON synonyms(source_id);
        CREATE INDEX idx_constants_concept_id ON constants(concept_id);
        CREATE INDEX idx_equations_concept_id ON equations(concept_id);
        CREATE INDEX idx_variables_constant_id ON variables(constant_id);
        """
    )

    source_id = connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("legacy source",),
    ).lastrowid
    concept_id = connection.execute(
        "INSERT INTO concepts (name, source_id) VALUES (?, ?)",
        ("legacy concept", source_id),
    ).lastrowid
    connection.execute(
        "INSERT INTO synonyms (concept_id, term, source_id) VALUES (?, ?, ?)",
        (concept_id, "legacy synonym", source_id),
    )
    constant_id = connection.execute(
        "INSERT INTO constants "
        "(concept_id, source_id, name, symbol, value, unit, uncertainty) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            source_id,
            "legacy test constant",
            "q",
            constant_value,
            "dimensionless",
            0.125,
        ),
    ).lastrowid
    equation_id = connection.execute(
        "INSERT INTO equations "
        "(concept_id, source_id, name, formula) VALUES (?, ?, ?, ?)",
        (concept_id, source_id, "legacy equation", "legacy expression"),
    ).lastrowid
    connection.execute(
        "INSERT INTO variables "
        "(equation_id, constant_id, symbol, name) VALUES (?, ?, ?, ?)",
        (equation_id, constant_id, "q", "legacy variable"),
    )
    connection.execute(
        "CREATE TABLE unrelated_data (payload TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO unrelated_data (payload) VALUES (?)",
        ("keep this row",),
    )
    if version == 1:
        connection.execute("PRAGMA user_version = 1")
    connection.commit()


def _create_v2_database(connection):
    connection.executescript(
        """
        CREATE TABLE sources (
            source_id INTEGER PRIMARY KEY,
            citation TEXT NOT NULL UNIQUE CHECK (length(trim(citation)) > 0),
            doi TEXT COLLATE NOCASE UNIQUE,
            url TEXT,
            published_year INTEGER CHECK (
                published_year IS NULL OR published_year >= 1
            )
        );
        CREATE TABLE concepts (
            concept_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            description TEXT,
            source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT
        );
        CREATE TABLE synonyms (
            synonym_id INTEGER PRIMARY KEY,
            concept_id INTEGER NOT NULL
                REFERENCES concepts(concept_id) ON DELETE CASCADE,
            term TEXT NOT NULL COLLATE NOCASE,
            source_id INTEGER REFERENCES sources(source_id) ON DELETE RESTRICT,
            UNIQUE (concept_id, term)
        );
        CREATE TABLE constants (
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
            uncertainty TEXT
        );
        CREATE TABLE equations (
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
            description TEXT
        );
        CREATE TABLE variables (
            variable_id INTEGER PRIMARY KEY,
            equation_id INTEGER NOT NULL
                REFERENCES equations(equation_id) ON DELETE CASCADE,
            constant_id INTEGER REFERENCES constants(constant_id)
                ON DELETE RESTRICT,
            symbol TEXT NOT NULL COLLATE BINARY,
            name TEXT NOT NULL,
            description TEXT,
            unit TEXT,
            UNIQUE (equation_id, symbol)
        );
        CREATE TABLE equation_sources (
            equation_source_id INTEGER PRIMARY KEY,
            equation_id INTEGER NOT NULL
                REFERENCES equations(equation_id) ON DELETE CASCADE,
            source_id INTEGER NOT NULL
                REFERENCES sources(source_id) ON DELETE RESTRICT,
            source_role TEXT NOT NULL DEFAULT 'supporting',
            page TEXT,
            chapter TEXT,
            section TEXT
        );
        CREATE TABLE constant_sources (
            constant_source_id INTEGER PRIMARY KEY,
            constant_id INTEGER NOT NULL
                REFERENCES constants(constant_id) ON DELETE CASCADE,
            source_id INTEGER NOT NULL
                REFERENCES sources(source_id) ON DELETE RESTRICT,
            source_role TEXT NOT NULL DEFAULT 'supporting',
            page TEXT,
            chapter TEXT,
            section TEXT
        );
        """
    )
    source_id = connection.execute(
        "INSERT INTO sources (citation) VALUES (?)",
        ("v2 source",),
    ).lastrowid
    concept_id = connection.execute(
        "INSERT INTO concepts (name) VALUES (?)",
        ("v2 concept",),
    ).lastrowid
    constant_id = connection.execute(
        "INSERT INTO constants "
        "(concept_id, primary_source_id, name, symbol, value, unit, "
        "uncertainty) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            concept_id,
            source_id,
            "v2 constant",
            "x",
            "1.2300",
            "dimensionless",
            "0.0100",
        ),
    ).lastrowid
    equation_id = connection.execute(
        "INSERT INTO equations "
        "(concept_id, primary_source_id, name, formula) VALUES (?, ?, ?, ?)",
        (concept_id, source_id, "v2 equation", "v2 formula"),
    ).lastrowid
    connection.execute(
        "INSERT INTO variables (equation_id, constant_id, symbol, name) "
        "VALUES (?, ?, ?, ?)",
        (equation_id, constant_id, "x", "v2 variable"),
    )
    connection.execute("PRAGMA user_version = 2")
    connection.commit()
