"""CRUD operations for the AstroSolver SQLite database."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import itertools
import sqlite3
from typing import Any, TypeVar

from astrosolver.db.schema import SCHEMA_VERSION

_SAVEPOINT_IDS = itertools.count(1)
ModelT = TypeVar("ModelT")


class RepositoryError(Exception):
    """Base class for repository errors."""


class RepositoryConfigurationError(RepositoryError):
    """The supplied connection is not ready for repository operations."""


class RecordNotFoundError(RepositoryError):
    """A requested record does not exist."""


class DuplicateRecordError(RepositoryError):
    """A write conflicts with a unique database constraint."""


class InvalidReferenceError(RepositoryError):
    """A write references a missing or protected related record."""


class ConstraintViolationError(RepositoryError):
    """A write violates a database constraint other than uniqueness or a FK."""


@dataclass(frozen=True)
class Source:
    source_id: int
    citation: str
    doi: str | None
    url: str | None
    published_year: int | None


@dataclass(frozen=True)
class Concept:
    concept_id: int
    name: str
    description: str | None
    source_id: int | None
    category: str | None = None
    detailed_explanation: str | None = None
    verification_status: str = "unverified"


@dataclass(frozen=True)
class Synonym:
    synonym_id: int
    concept_id: int
    term: str
    source_id: int | None


@dataclass(frozen=True)
class Constant:
    constant_id: int
    concept_id: int
    primary_source_id: int
    primary_source_page: str | None
    primary_source_chapter: str | None
    primary_source_section: str | None
    name: str
    symbol: str
    value: str
    unit: str
    uncertainty: str | None
    constant_type: str | None = None
    description: str | None = None
    applicability_notes: str | None = None
    precision_status: str = "unverified"


@dataclass(frozen=True)
class Equation:
    equation_id: int
    concept_id: int
    primary_source_id: int
    primary_source_page: str | None
    primary_source_chapter: str | None
    primary_source_section: str | None
    name: str
    formula: str
    description: str | None
    category: str | None = None
    expression: str | None = None
    assumptions: str | None = None
    validity_conditions: str | None = None
    verification_status: str = "unverified"


@dataclass(frozen=True)
class Variable:
    variable_id: int
    equation_id: int
    constant_id: int | None
    symbol: str
    name: str
    description: str | None
    unit: str | None
    definition: str | None = None
    physical_dimension: str | None = None
    role: str = "input"
    can_be_unknown: int = 1


@dataclass(frozen=True)
class EquationSource:
    equation_source_id: int
    equation_id: int
    source_id: int
    source_role: str
    page: str | None
    chapter: str | None
    section: str | None


@dataclass(frozen=True)
class ConstantSource:
    constant_source_id: int
    constant_id: int
    source_id: int
    source_role: str
    page: str | None
    chapter: str | None
    section: str | None


class Repository:
    """Typed CRUD access to an initialized database using the current schema."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        if connection.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RepositoryConfigurationError(
                "Repository requires a connection with foreign keys enabled"
            )
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise RepositoryConfigurationError(
                f"Repository requires schema version {SCHEMA_VERSION}; "
                f"found {version}. Call initialize(connection) first."
            )
        self._connection = connection

    @contextmanager
    def transaction(self) -> Generator[None, None, None]:
        """Group repository writes atomically; nested groups use savepoints."""
        nested = self._connection.in_transaction
        if nested:
            savepoint = f"astrosolver_repo_{next(_SAVEPOINT_IDS)}"
            self._connection.execute(f"SAVEPOINT {savepoint}")
            try:
                yield
                self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            except BaseException:
                if self._connection.in_transaction:
                    self._connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    self._connection.execute(f"RELEASE SAVEPOINT {savepoint}")
                raise
            return

        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._connection.execute("COMMIT")
        except BaseException:
            if self._connection.in_transaction:
                self._connection.execute("ROLLBACK")
            raise

    def create_source(
        self,
        citation: str,
        *,
        doi: str | None = None,
        url: str | None = None,
        published_year: int | None = None,
    ) -> Source:
        return self._insert(
            "sources",
            "source_id",
            ("citation", "doi", "url", "published_year"),
            (citation, doi, url, published_year),
            Source,
            "source",
        )

    def get_source(self, source_id: int) -> Source:
        return self._get("sources", "source_id", source_id, Source, "source")

    def list_sources(self) -> list[Source]:
        return self._list("sources", "source_id", Source)

    def update_source(
        self,
        source_id: int,
        *,
        citation: str,
        doi: str | None = None,
        url: str | None = None,
        published_year: int | None = None,
    ) -> Source:
        return self._update(
            "sources",
            "source_id",
            source_id,
            ("citation", "doi", "url", "published_year"),
            (citation, doi, url, published_year),
            Source,
            "source",
        )

    def delete_source(self, source_id: int) -> None:
        self._delete("sources", "source_id", source_id, "source")

    def create_concept(
        self,
        name: str,
        *,
        description: str | None = None,
        source_id: int | None = None,
        category: str | None = None,
        detailed_explanation: str | None = None,
        verification_status: str = "unverified",
    ) -> Concept:
        return self._insert(
            "concepts",
            "concept_id",
            (
                "name",
                "description",
                "source_id",
                "category",
                "detailed_explanation",
                "verification_status",
            ),
            (
                name,
                description,
                source_id,
                category,
                detailed_explanation,
                verification_status,
            ),
            Concept,
            "concept",
        )

    def get_concept(self, concept_id: int) -> Concept:
        return self._get("concepts", "concept_id", concept_id, Concept, "concept")

    def list_concepts(self) -> list[Concept]:
        return self._list("concepts", "concept_id", Concept)

    def update_concept(
        self,
        concept_id: int,
        *,
        name: str,
        description: str | None = None,
        source_id: int | None = None,
        category: str | None = None,
        detailed_explanation: str | None = None,
        verification_status: str = "unverified",
    ) -> Concept:
        return self._update(
            "concepts",
            "concept_id",
            concept_id,
            (
                "name",
                "description",
                "source_id",
                "category",
                "detailed_explanation",
                "verification_status",
            ),
            (
                name,
                description,
                source_id,
                category,
                detailed_explanation,
                verification_status,
            ),
            Concept,
            "concept",
        )

    def delete_concept(self, concept_id: int) -> None:
        self._delete("concepts", "concept_id", concept_id, "concept")

    def create_synonym(
        self,
        concept_id: int,
        term: str,
        *,
        source_id: int | None = None,
    ) -> Synonym:
        return self._insert(
            "synonyms",
            "synonym_id",
            ("concept_id", "term", "source_id"),
            (concept_id, term, source_id),
            Synonym,
            "synonym",
        )

    def get_synonym(self, synonym_id: int) -> Synonym:
        return self._get("synonyms", "synonym_id", synonym_id, Synonym, "synonym")

    def list_synonyms(self) -> list[Synonym]:
        return self._list("synonyms", "synonym_id", Synonym)

    def update_synonym(
        self,
        synonym_id: int,
        *,
        concept_id: int,
        term: str,
        source_id: int | None = None,
    ) -> Synonym:
        return self._update(
            "synonyms",
            "synonym_id",
            synonym_id,
            ("concept_id", "term", "source_id"),
            (concept_id, term, source_id),
            Synonym,
            "synonym",
        )

    def delete_synonym(self, synonym_id: int) -> None:
        self._delete("synonyms", "synonym_id", synonym_id, "synonym")

    def create_constant(
        self,
        concept_id: int,
        primary_source_id: int,
        name: str,
        symbol: str,
        value: str,
        unit: str,
        *,
        uncertainty: str | None = None,
        primary_source_page: str | None = None,
        primary_source_chapter: str | None = None,
        primary_source_section: str | None = None,
        constant_type: str | None = None,
        description: str | None = None,
        applicability_notes: str | None = None,
        precision_status: str = "unverified",
    ) -> Constant:
        value = _validate_decimal_text(value, "value")
        if uncertainty is not None:
            uncertainty = _validate_decimal_text(
                uncertainty, "uncertainty", nonnegative=True
            )
        return self._insert(
            "constants",
            "constant_id",
            (
                "concept_id",
                "primary_source_id",
                "primary_source_page",
                "primary_source_chapter",
                "primary_source_section",
                "name",
                "symbol",
                "value",
                "unit",
                "uncertainty",
                "constant_type",
                "description",
                "applicability_notes",
                "precision_status",
            ),
            (
                concept_id,
                primary_source_id,
                primary_source_page,
                primary_source_chapter,
                primary_source_section,
                name,
                symbol,
                value,
                unit,
                uncertainty,
                constant_type,
                description,
                applicability_notes,
                precision_status,
            ),
            Constant,
            "constant",
        )

    def get_constant(self, constant_id: int) -> Constant:
        return self._get(
            "constants", "constant_id", constant_id, Constant, "constant"
        )

    def list_constants(self) -> list[Constant]:
        return self._list("constants", "constant_id", Constant)

    def update_constant(
        self,
        constant_id: int,
        *,
        concept_id: int,
        primary_source_id: int,
        name: str,
        symbol: str,
        value: str,
        unit: str,
        uncertainty: str | None = None,
        primary_source_page: str | None = None,
        primary_source_chapter: str | None = None,
        primary_source_section: str | None = None,
        constant_type: str | None = None,
        description: str | None = None,
        applicability_notes: str | None = None,
        precision_status: str = "unverified",
    ) -> Constant:
        value = _validate_decimal_text(value, "value")
        if uncertainty is not None:
            uncertainty = _validate_decimal_text(
                uncertainty, "uncertainty", nonnegative=True
            )
        return self._update(
            "constants",
            "constant_id",
            constant_id,
            (
                "concept_id",
                "primary_source_id",
                "primary_source_page",
                "primary_source_chapter",
                "primary_source_section",
                "name",
                "symbol",
                "value",
                "unit",
                "uncertainty",
                "constant_type",
                "description",
                "applicability_notes",
                "precision_status",
            ),
            (
                concept_id,
                primary_source_id,
                primary_source_page,
                primary_source_chapter,
                primary_source_section,
                name,
                symbol,
                value,
                unit,
                uncertainty,
                constant_type,
                description,
                applicability_notes,
                precision_status,
            ),
            Constant,
            "constant",
        )

    def delete_constant(self, constant_id: int) -> None:
        self._delete("constants", "constant_id", constant_id, "constant")

    def create_equation(
        self,
        concept_id: int,
        primary_source_id: int,
        name: str,
        formula: str,
        *,
        description: str | None = None,
        primary_source_page: str | None = None,
        primary_source_chapter: str | None = None,
        primary_source_section: str | None = None,
        category: str | None = None,
        expression: str | None = None,
        assumptions: str | None = None,
        validity_conditions: str | None = None,
        verification_status: str = "unverified",
    ) -> Equation:
        return self._insert(
            "equations",
            "equation_id",
            (
                "concept_id",
                "primary_source_id",
                "primary_source_page",
                "primary_source_chapter",
                "primary_source_section",
                "name",
                "formula",
                "description",
                "category",
                "expression",
                "assumptions",
                "validity_conditions",
                "verification_status",
            ),
            (
                concept_id,
                primary_source_id,
                primary_source_page,
                primary_source_chapter,
                primary_source_section,
                name,
                formula,
                description,
                category,
                expression,
                assumptions,
                validity_conditions,
                verification_status,
            ),
            Equation,
            "equation",
        )

    def get_equation(self, equation_id: int) -> Equation:
        return self._get(
            "equations", "equation_id", equation_id, Equation, "equation"
        )

    def list_equations(self) -> list[Equation]:
        return self._list("equations", "equation_id", Equation)

    def update_equation(
        self,
        equation_id: int,
        *,
        concept_id: int,
        primary_source_id: int,
        name: str,
        formula: str,
        description: str | None = None,
        primary_source_page: str | None = None,
        primary_source_chapter: str | None = None,
        primary_source_section: str | None = None,
        category: str | None = None,
        expression: str | None = None,
        assumptions: str | None = None,
        validity_conditions: str | None = None,
        verification_status: str = "unverified",
    ) -> Equation:
        return self._update(
            "equations",
            "equation_id",
            equation_id,
            (
                "concept_id",
                "primary_source_id",
                "primary_source_page",
                "primary_source_chapter",
                "primary_source_section",
                "name",
                "formula",
                "description",
                "category",
                "expression",
                "assumptions",
                "validity_conditions",
                "verification_status",
            ),
            (
                concept_id,
                primary_source_id,
                primary_source_page,
                primary_source_chapter,
                primary_source_section,
                name,
                formula,
                description,
                category,
                expression,
                assumptions,
                validity_conditions,
                verification_status,
            ),
            Equation,
            "equation",
        )

    def delete_equation(self, equation_id: int) -> None:
        self._delete("equations", "equation_id", equation_id, "equation")

    def create_variable(
        self,
        equation_id: int,
        symbol: str,
        name: str,
        *,
        constant_id: int | None = None,
        description: str | None = None,
        unit: str | None = None,
        definition: str | None = None,
        physical_dimension: str | None = None,
        role: str = "input",
        can_be_unknown: int = 1,
    ) -> Variable:
        return self._insert(
            "variables",
            "variable_id",
            (
                "equation_id",
                "constant_id",
                "symbol",
                "name",
                "description",
                "unit",
                "definition",
                "physical_dimension",
                "role",
                "can_be_unknown",
            ),
            (
                equation_id,
                constant_id,
                symbol,
                name,
                description,
                unit,
                definition,
                physical_dimension,
                role,
                can_be_unknown,
            ),
            Variable,
            "variable",
        )

    def get_variable(self, variable_id: int) -> Variable:
        return self._get(
            "variables", "variable_id", variable_id, Variable, "variable"
        )

    def list_variables(self) -> list[Variable]:
        return self._list("variables", "variable_id", Variable)

    def update_variable(
        self,
        variable_id: int,
        *,
        equation_id: int,
        symbol: str,
        name: str,
        constant_id: int | None = None,
        description: str | None = None,
        unit: str | None = None,
        definition: str | None = None,
        physical_dimension: str | None = None,
        role: str = "input",
        can_be_unknown: int = 1,
    ) -> Variable:
        return self._update(
            "variables",
            "variable_id",
            variable_id,
            (
                "equation_id",
                "constant_id",
                "symbol",
                "name",
                "description",
                "unit",
                "definition",
                "physical_dimension",
                "role",
                "can_be_unknown",
            ),
            (
                equation_id,
                constant_id,
                symbol,
                name,
                description,
                unit,
                definition,
                physical_dimension,
                role,
                can_be_unknown,
            ),
            Variable,
            "variable",
        )

    def delete_variable(self, variable_id: int) -> None:
        self._delete("variables", "variable_id", variable_id, "variable")

    def create_equation_source(
        self,
        equation_id: int,
        source_id: int,
        *,
        source_role: str = "supporting",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> EquationSource:
        return self._insert(
            "equation_sources",
            "equation_source_id",
            (
                "equation_id",
                "source_id",
                "source_role",
                "page",
                "chapter",
                "section",
            ),
            (equation_id, source_id, source_role, page, chapter, section),
            EquationSource,
            "equation source association",
        )

    def get_equation_source(self, equation_source_id: int) -> EquationSource:
        return self._get(
            "equation_sources",
            "equation_source_id",
            equation_source_id,
            EquationSource,
            "equation source association",
        )

    def list_equation_sources(self) -> list[EquationSource]:
        return self._list(
            "equation_sources", "equation_source_id", EquationSource
        )

    def update_equation_source(
        self,
        equation_source_id: int,
        *,
        equation_id: int,
        source_id: int,
        source_role: str = "supporting",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> EquationSource:
        return self._update(
            "equation_sources",
            "equation_source_id",
            equation_source_id,
            (
                "equation_id",
                "source_id",
                "source_role",
                "page",
                "chapter",
                "section",
            ),
            (equation_id, source_id, source_role, page, chapter, section),
            EquationSource,
            "equation source association",
        )

    def delete_equation_source(self, equation_source_id: int) -> None:
        self._delete(
            "equation_sources",
            "equation_source_id",
            equation_source_id,
            "equation source association",
        )

    def create_constant_source(
        self,
        constant_id: int,
        source_id: int,
        *,
        source_role: str = "supporting",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ConstantSource:
        return self._insert(
            "constant_sources",
            "constant_source_id",
            (
                "constant_id",
                "source_id",
                "source_role",
                "page",
                "chapter",
                "section",
            ),
            (constant_id, source_id, source_role, page, chapter, section),
            ConstantSource,
            "constant source association",
        )

    def get_constant_source(self, constant_source_id: int) -> ConstantSource:
        return self._get(
            "constant_sources",
            "constant_source_id",
            constant_source_id,
            ConstantSource,
            "constant source association",
        )

    def list_constant_sources(self) -> list[ConstantSource]:
        return self._list(
            "constant_sources", "constant_source_id", ConstantSource
        )

    def update_constant_source(
        self,
        constant_source_id: int,
        *,
        constant_id: int,
        source_id: int,
        source_role: str = "supporting",
        page: str | None = None,
        chapter: str | None = None,
        section: str | None = None,
    ) -> ConstantSource:
        return self._update(
            "constant_sources",
            "constant_source_id",
            constant_source_id,
            (
                "constant_id",
                "source_id",
                "source_role",
                "page",
                "chapter",
                "section",
            ),
            (constant_id, source_id, source_role, page, chapter, section),
            ConstantSource,
            "constant source association",
        )

    def delete_constant_source(self, constant_source_id: int) -> None:
        self._delete(
            "constant_sources",
            "constant_source_id",
            constant_source_id,
            "constant source association",
        )

    def _insert(
        self,
        table: str,
        id_column: str,
        columns: tuple[str, ...],
        values: tuple[Any, ...],
        model: type[ModelT],
        entity: str,
    ) -> ModelT:
        column_sql = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        cursor = self._write(
            f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",
            values,
            entity,
            "create",
        )
        if cursor.lastrowid is None:
            raise RepositoryError(f"SQLite did not return an ID for {entity}")
        return self._get(table, id_column, cursor.lastrowid, model, entity)

    def _get(
        self,
        table: str,
        id_column: str,
        record_id: int,
        model: type[ModelT],
        entity: str,
    ) -> ModelT:
        cursor = self._connection.execute(
            f"SELECT * FROM {table} WHERE {id_column} = ?",
            (record_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise RecordNotFoundError(f"{entity} {record_id} was not found")
        return _materialize(cursor, row, model)

    def _list(
        self,
        table: str,
        id_column: str,
        model: type[ModelT],
    ) -> list[ModelT]:
        cursor = self._connection.execute(
            f"SELECT * FROM {table} ORDER BY {id_column}"
        )
        return [_materialize(cursor, row, model) for row in cursor.fetchall()]

    def _update(
        self,
        table: str,
        id_column: str,
        record_id: int,
        columns: tuple[str, ...],
        values: tuple[Any, ...],
        model: type[ModelT],
        entity: str,
    ) -> ModelT:
        assignments = ", ".join(f"{column} = ?" for column in columns)
        cursor = self._write(
            f"UPDATE {table} SET {assignments} WHERE {id_column} = ?",
            (*values, record_id),
            entity,
            "update",
        )
        if cursor.rowcount == 0:
            raise RecordNotFoundError(f"{entity} {record_id} was not found")
        return self._get(table, id_column, record_id, model, entity)

    def _delete(
        self,
        table: str,
        id_column: str,
        record_id: int,
        entity: str,
    ) -> None:
        cursor = self._write(
            f"DELETE FROM {table} WHERE {id_column} = ?",
            (record_id,),
            entity,
            "delete",
        )
        if cursor.rowcount == 0:
            raise RecordNotFoundError(f"{entity} {record_id} was not found")

    def _write(
        self,
        sql: str,
        parameters: tuple[Any, ...],
        entity: str,
        action: str,
    ) -> sqlite3.Cursor:
        try:
            with self.transaction():
                return self._connection.execute(sql, parameters)
        except sqlite3.IntegrityError as error:
            message = str(error)
            error_message = f"Could not {action} {entity}: {message}"
            if "FOREIGN KEY constraint failed" in message:
                raise InvalidReferenceError(error_message) from error
            if "UNIQUE constraint failed" in message:
                raise DuplicateRecordError(error_message) from error
            raise ConstraintViolationError(error_message) from error


def _materialize(
    cursor: sqlite3.Cursor,
    row: tuple[Any, ...],
    model: type[ModelT],
) -> ModelT:
    column_names = tuple(column[0] for column in cursor.description or ())
    return model(**dict(zip(column_names, row)))


def _validate_decimal_text(
    value: str,
    field_name: str,
    *,
    nonnegative: bool = False,
) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be provided as a decimal string")
    if not value or value.strip() != value:
        raise ValueError(f"{field_name} must be a non-empty decimal string")
    try:
        decimal_value = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{field_name} is not a valid decimal string") from error
    if not decimal_value.is_finite():
        raise ValueError(f"{field_name} must be finite")
    if nonnegative and value.startswith("-"):
        raise ValueError(f"{field_name} must be non-negative")
    return value
