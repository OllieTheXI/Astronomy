"""Offline command-line interface for database, seed, and question workflows."""

import argparse
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
import sqlite3
import sysconfig
from typing import Any, Iterable, Sequence

from rich.console import Console
from rich.table import Table

from astrosolver.analysis import (
    NumericDataset,
    estimate_period,
    load_numeric_csv,
    make_hr_diagram,
    render_svg,
)
from astrosolver.auditing import audit_database
from astrosolver.application import AstroSolverService, ServiceResponse
from astrosolver.application.service import generate_comparison_matrix
from astrosolver.curation import (
    CurationJournal,
    journal_path_for_connection,
    synchronize_curation_actions,
)
from astrosolver.db.setup import connect, initialize
from astrosolver.evaluation import (
    DEFAULT_BENCHMARK,
    compare_ablations,
    evaluate_benchmark,
)
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine import unit_engine
from astrosolver.presentation import (
    clean_status_text,
    format_equation,
    format_equation_details,
)
from astrosolver.source_documents import (
    index_source_document,
    register_source_manifest,
    search_source_text,
)


def main(argv: Sequence[str] | None = None) -> int:
    parser = _argument_parser()
    arguments = parser.parse_args(argv)
    if arguments.command in {None, "gui"}:
        from astrosolver.gui import launch_gui

        launch_gui(arguments.database, _default_seed_directory())
        return 0
    if arguments.command == "hr-plot":
        _run_hr_plot(arguments, parser)
        return 0
    if arguments.command == "period":
        _run_period_analysis(arguments, parser)
        return 0
    if arguments.command == "ask":
        known_values = _load_known_values(arguments.values, parser)
    else:
        known_values = {}

    with closing(connect(arguments.database)) as connection:
        initialize(connection)
        journal_path = journal_path_for_connection(connection)
        if journal_path is not None:
            synchronize_curation_actions(
                connection,
                CurationJournal(journal_path),
            )
        if arguments.command == "init":
            result: Any = {"status": "initialized", "database": arguments.database}
        elif arguments.command == "seed":
            directory = arguments.directory or _default_seed_directory()
            report = load_seed_directory(connection, directory)
            result = asdict(report)
            print(json.dumps(result, indent=2))
            return 1 if report.rolled_back or report.invalid_records else 0
        elif arguments.command == "register-sources":
            manifest = arguments.manifest or _default_source_manifest()
            result = asdict(register_source_manifest(connection, manifest))
        elif arguments.command == "index-source":
            manifest = arguments.manifest or _default_source_manifest()
            result: dict[str, Any] = {
                "status": "indexed",
                "document_key": arguments.document_key,
                "pages": index_source_document(
                    connection,
                    arguments.document_key,
                    manifest.parent,
                ),
            }
        elif arguments.command == "search-source-text":
            result = {
                "matches": [
                    asdict(match)
                    for match in search_source_text(
                        connection,
                        arguments.query,
                        limit=arguments.limit,
                    )
                ]
            }
        elif arguments.command == "audit":
            journal_path = journal_path_for_connection(connection)
            result = audit_database(
                connection,
                journal_path=str(journal_path) if journal_path else None,
            )
        elif arguments.command == "evaluate":
            if arguments.ablation:
                result = compare_ablations(connection, arguments.benchmark)
            else:
                result = evaluate_benchmark(
                    connection,
                    arguments.benchmark,
                    mode=arguments.mode,
                )
        elif arguments.command == "gaps":
            journal = _journal_for_connection(connection)
            result = {
                "unanswered_questions": [
                    asdict(gap) for gap in journal.list_gaps()
                ]
            }
        elif arguments.command == "resolve-gap":
            journal = _journal_for_connection(connection)
            event_id = journal.resolve_gap(
                " ".join(arguments.query),
                arguments.note,
            )
            result = {"status": "resolved", "event_id": event_id}
        elif arguments.command == "reject-gap":
            journal = _journal_for_connection(connection)
            event_id = journal.reject_gap(
                " ".join(arguments.query),
                arguments.note,
            )
            result = {"status": "rejected", "event_id": event_id}
        elif arguments.command == "feedback":
            journal = _journal_for_connection(connection)
            journal.record_feedback(
                " ".join(arguments.query),
                arguments.entity_type,
                arguments.entity_name,
                arguments.relevant,
            )
            result = {"status": "feedback_recorded"}
        elif arguments.command == "approve-alias":
            result = _approve_alias(
                connection,
                _journal_for_connection(connection),
                arguments.concept,
                arguments.term,
            )
        elif arguments.command == "reject-alias":
            journal = _journal_for_connection(connection)
            event_id = journal.reject_alias(
                concept=arguments.concept,
                term=arguments.term,
                note=arguments.note,
            )
            result = {"status": "alias_rejected", "event_id": event_id}
        elif arguments.command == "approve-claim":
            result = _approve_claim(
                connection,
                _journal_for_connection(connection),
                arguments.concept,
                arguments.claim,
                arguments.source_citation,
                page=arguments.page,
                chapter=arguments.chapter,
                section=arguments.section,
            )
        elif arguments.command == "reject-claim":
            journal = _journal_for_connection(connection)
            event_id = journal.reject_claim(
                subject=arguments.concept,
                text=arguments.claim,
                note=arguments.note,
            )
            result = {"status": "claim_rejected", "event_id": event_id}
        elif arguments.command == "undo-curation":
            journal = _journal_for_connection(connection)
            result = _undo_curation(
                connection,
                journal,
                arguments.event_id,
                arguments.note,
            )
        elif arguments.command == "curation-log":
            journal = _journal_for_connection(connection)
            result = {"events": journal.audit_events()}
        elif arguments.command == "approve-edge":
            result = _approve_edge(
                connection,
                _journal_for_connection(connection),
                arguments.concept,
                arguments.related_concept,
                arguments.relationship,
                arguments.source_citation,
                arguments.description,
            )
        elif arguments.command == "reject-edge":
            result = _reject_edge(
                connection,
                _journal_for_connection(connection),
                arguments.concept,
                arguments.related_concept,
                arguments.relationship,
                arguments.source_citation,
                arguments.note,
            )
        else:
            response = AstroSolverService(connection).answer(
                " ".join(arguments.question),
                known_values=known_values,
                target_variable=arguments.target,
                equation_id=arguments.equation_id,
                allow_unverified=arguments.allow_unverified,
            )
            if response.status == "comparison":
                if len(response.knowledge.objects) < 2:
                    result = {
                        "status": "comparison_unavailable",
                        "answer": (
                            "No verifiable comparison: name at least two "
                            "recognized astronomical objects."
                        ),
                    }
                else:
                    fact_intent = (
                        response.knowledge.parsed_question.fact_lookup_intent
                    )
                    matrix = generate_comparison_matrix(
                        response.knowledge.objects,
                        unit_engine,
                        property_name=(
                            None
                            if fact_intent.property_name == "generic"
                            else fact_intent.property_name
                        ),
                    )
                    if response.qualitative_answer:
                        Console().print(response.qualitative_answer)
                    print_comparison_table(matrix)
                    return 0
            else:
                result = (
                    asdict(response)
                    if arguments.verbose
                    else _concise_response(response)
                )
                if response.solver_suggestion is not None:
                    result["solver_suggestion"] = asdict(
                        response.solver_suggestion
                    )
                if response.calculation_context is not None:
                    result["calculation_context"] = (
                        response.calculation_context
                    )
                if not arguments.json_output and not arguments.verbose:
                    Console().print(_human_response(response))
                    return 0
    print(json.dumps(result, indent=2))
    return 0


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="astrosolver",
        description="Offline astronomy knowledge and calculation tools.",
    )
    parser.add_argument(
        "--database",
        default="astrosolver.db",
        help="SQLite database path (default: %(default)s)",
    )
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("init", help="create or migrate the local database")
    commands.add_parser("gui", help="open the offline desktop question window")

    seed = commands.add_parser("seed", help="load source-backed seed records")
    seed.add_argument(
        "directory",
        nargs="?",
        type=Path,
        help="seed directory (defaults to the packaged seed data)",
    )

    register_sources = commands.add_parser(
        "register-sources",
        help="register portable source-document metadata",
    )
    register_sources.add_argument(
        "manifest",
        nargs="?",
        type=Path,
        help="manifest path (defaults to the packaged source manifest)",
    )

    index_source = commands.add_parser(
        "index-source",
        help="extract permitted PDF text into local searchable pages",
    )
    index_source.add_argument("document_key")
    index_source.add_argument(
        "--manifest",
        type=Path,
        help="manifest path; its directory is the source-file root",
    )

    source_search = commands.add_parser(
        "search-source-text",
        help="search locally indexed source pages",
    )
    source_search.add_argument("query")
    source_search.add_argument("--limit", type=int, default=20)

    commands.add_parser(
        "audit",
        help="audit graph integrity, citations, locators, and local curation",
    )

    evaluate = commands.add_parser(
        "evaluate",
        help="run the version-controlled retrieval benchmark",
    )
    evaluate.add_argument(
        "--benchmark",
        type=Path,
        default=DEFAULT_BENCHMARK,
        help="benchmark JSON path",
    )
    evaluate.add_argument(
        "--mode",
        choices=("lexical-only", "alias-fuzzy", "graph-boosted"),
        default="graph-boosted",
        help="retrieval mode to score (default: %(default)s)",
    )
    evaluate.add_argument(
        "--ablation",
        action="store_true",
        help="compare lexical-only, alias+fuzzy, and graph-boosted modes",
    )

    commands.add_parser(
        "gaps",
        help="review grouped, unanswered local questions",
    )
    resolve_gap = commands.add_parser(
        "resolve-gap",
        help="mark an unanswered local question as reviewed",
    )
    resolve_gap.add_argument("query", nargs="+")
    resolve_gap.add_argument("--note", required=True)
    reject_gap = commands.add_parser(
        "reject-gap",
        help="reject an unanswered question as out of scope or unsuitable",
    )
    reject_gap.add_argument("query", nargs="+")
    reject_gap.add_argument("--note", required=True)

    feedback = commands.add_parser(
        "feedback",
        help="record explicit local relevance feedback for a result",
    )
    feedback.add_argument("query", nargs="+")
    feedback.add_argument(
        "--entity-type",
        choices=("object", "concept", "equation"),
        required=True,
    )
    feedback.add_argument("--entity-name", required=True)
    relevance = feedback.add_mutually_exclusive_group(required=True)
    relevance.add_argument("--relevant", dest="relevant", action="store_true")
    relevance.add_argument("--not-relevant", dest="relevant", action="store_false")

    approve_alias = commands.add_parser(
        "approve-alias",
        help="add a human-approved local concept alias",
    )
    approve_alias.add_argument("--concept", required=True)
    approve_alias.add_argument("--term", required=True)

    reject_alias = commands.add_parser(
        "reject-alias",
        help="record a rejected local concept alias",
    )
    reject_alias.add_argument("--concept", required=True)
    reject_alias.add_argument("--term", required=True)
    reject_alias.add_argument("--note", required=True)

    approve_claim = commands.add_parser(
        "approve-claim",
        help="quarantine a human-approved, cited claim for a concept",
    )
    approve_claim.add_argument("--concept", required=True)
    approve_claim.add_argument("--claim", required=True)
    approve_claim.add_argument("--source-citation", required=True)
    approve_claim.add_argument("--page")
    approve_claim.add_argument("--chapter")
    approve_claim.add_argument("--section")

    reject_claim = commands.add_parser(
        "reject-claim",
        help="record a rejected local claim candidate",
    )
    reject_claim.add_argument("--concept", required=True)
    reject_claim.add_argument("--claim", required=True)
    reject_claim.add_argument("--note", required=True)

    undo_curation = commands.add_parser(
        "undo-curation",
        help="append an undo event for an earlier curation action",
    )
    undo_curation.add_argument("event_id")
    undo_curation.add_argument("--note", required=True)
    commands.add_parser(
        "curation-log",
        help="list append-only local curation audit events",
    )

    approve_edge = commands.add_parser(
        "approve-edge",
        help="add a human-approved, cited concept relationship",
    )
    approve_edge.add_argument("--concept", required=True)
    approve_edge.add_argument("--related-concept", required=True)
    approve_edge.add_argument("--relationship", required=True)
    approve_edge.add_argument("--source-citation", required=True)
    approve_edge.add_argument("--description")

    reject_edge = commands.add_parser(
        "reject-edge",
        help="record a rejected sourced concept relationship",
    )
    reject_edge.add_argument("--concept", required=True)
    reject_edge.add_argument("--related-concept", required=True)
    reject_edge.add_argument("--relationship", required=True)
    reject_edge.add_argument("--source-citation", required=True)
    reject_edge.add_argument("--note", required=True)

    ask = commands.add_parser(
        "ask",
        help="retrieve local knowledge or run a supported calculation",
    )
    ask.add_argument("question", nargs="+")
    ask.add_argument(
        "--values",
        help=(
            "JSON object mapping equation symbols to values, e.g. "
            '\'{"T":{"value":"6000","unit":"kelvin"}}\''
        ),
    )
    ask.add_argument("--target", help="target variable symbol")
    ask.add_argument(
        "--allow-unverified",
        action="store_true",
        help="allow explicitly experimental calculations from unverified equations",
    )
    ask.add_argument(
        "--equation-id",
        type=int,
        help="select one of the equations matched by the question",
    )
    ask.add_argument(
        "--verbose",
        action="store_true",
        help="include structured parser and calculation diagnostics",
    )
    ask.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="print the concise structured response as JSON",
    )

    hr_plot = commands.add_parser(
        "hr-plot",
        help="validate a temperature/luminosity CSV and render an H-R SVG",
    )
    _add_dataset_arguments(hr_plot)
    hr_plot.add_argument("--output", required=True, type=Path)
    hr_plot.add_argument("--width", type=int, default=800)
    hr_plot.add_argument("--height", type=int, default=600)
    hr_plot.add_argument(
        "--force",
        action="store_true",
        help="allow replacing an existing SVG file",
    )

    period = commands.add_parser(
        "period",
        help="estimate a period from a structured time-series CSV",
    )
    _add_dataset_arguments(period)
    period.add_argument("--minimum-frequency", required=True, type=float)
    period.add_argument("--maximum-frequency", required=True, type=float)
    period.add_argument("--frequency-count", type=int, default=1024)
    return parser


def _concise_response(response: ServiceResponse) -> dict[str, Any]:
    if response.fact_lookup_answer is not None:
        return {
            "status": response.status,
            "answer": response.fact_lookup_answer,
        }

    if response.qualitative_answer is not None:
        result = {
            "status": response.status,
            "answer": response.qualitative_answer,
        }
        if response.abstention_context is not None:
            result["abstention_context"] = asdict(
                response.abstention_context
            )
        return result

    if response.calculation is not None:
        calculation = response.calculation
        if calculation.status == "success":
            answer = (
                f"{calculation.target_variable_name}: "
                f"{calculation.final_numerical_result}"
            )
            if calculation.final_unit:
                answer += f" {calculation.final_unit}"
        elif calculation.missing_variables:
            answer = (
                "Please provide values for: "
                + ", ".join(calculation.missing_variables)
                + "."
            )
        elif calculation.possible_solutions:
            answer = (
                "The equation has multiple possible solutions; provide "
                "additional constraints to select one."
            )
        else:
            answer = calculation.status.replace("_", " ").capitalize() + "."
        result: dict[str, Any] = {
            "status": response.status,
            "answer": answer,
            "verification_status": calculation.verification_status,
            "sources": list(calculation.source_citations),
        }
        if calculation.warnings:
            result["notes"] = list(calculation.warnings)
        return result

    if response.clarification_prompt:
        return {
            "status": response.status,
            "answer": response.clarification_prompt,
        }

    knowledge = response.knowledge
    if knowledge.concepts:
        concept = next(
            (
                item
                for item in knowledge.concepts
                if item.description or item.detailed_explanation
            ),
            knowledge.concepts[0],
        )
        answer = (
            concept.description
            or concept.detailed_explanation
            or concept.name
        )
        if len(knowledge.equations) == 1:
            equation = knowledge.equations[0]
            answer += f" Formula: {equation.name}: {equation.formula}"
        return {
            "status": response.status,
            "answer": answer,
            "verification_status": concept.verification_status,
            "sources": _source_summaries(concept.sources),
        }

    if knowledge.objects:
        obj = knowledge.objects[0]
        answer = obj.attributes.get("description") or obj.primary_name
        return {
            "status": response.status,
            "answer": answer,
            "sources": _source_summaries(obj.sources),
        }

    if knowledge.equations:
        candidates = knowledge.equations[:3]
        answer = "Possible relationships: " + "; ".join(
            f"{item.name}: {item.formula}" for item in candidates
        )
        return {
            "status": response.status,
            "answer": answer,
            "sources": _source_summaries(
                source
                for item in candidates
                for source in item.sources
            ),
        }

    return {
        "status": response.status,
        "answer": (
            "No directly matched, source-backed answer was found in the "
            "local database."
        ),
    }


def _human_response(response: ServiceResponse) -> str:
    if response.fact_lookup_answer is not None:
        return clean_status_text(response.fact_lookup_answer)
    if response.qualitative_answer is not None:
        answer = response.qualitative_answer
        suggestion = response.solver_suggestion
        if suggestion is None:
            return answer
        equation = format_equation(
            suggestion.equation_name,
            suggestion.formula,
            suggestion.variables,
        )
        details = format_equation_details(
            assumptions=suggestion.assumptions,
            validity_conditions=suggestion.validity_conditions,
            description=suggestion.description,
        )
        if details:
            equation += f"\n\nDetails\n{details}"
        return (
            f"{answer}\n\n"
            f"This looks like a calculation for the "
            f"{suggestion.equation_name}.\n"
            f"{equation}\n"
            f"Use --equation-id {suggestion.equation_id} and --values "
            "to calculate."
        )
    if response.clarification_prompt:
        return response.clarification_prompt
    if response.calculation is not None:
        calculation = response.calculation
        if calculation.status == "success":
            result = (
                f"Computed result: {calculation.target_variable_name}: "
                f"{calculation.final_numerical_result}"
            )
            if calculation.final_unit:
                result += f" {calculation.final_unit}"
        elif calculation.missing_variables:
            result = (
                "Please provide values for: "
                + ", ".join(calculation.missing_variables)
                + "."
            )
        elif calculation.possible_solutions:
            result = (
                "The equation has multiple possible solutions; provide "
                "additional constraints to select one."
            )
        else:
            result = (
                "The calculation could not be completed with the current "
                "inputs. Review the equation details or provide missing values."
            )
        equation = next(
            (
                item
                for item in response.knowledge.equations
                if item.equation_id == calculation.equation_id
            ),
            None,
        )
        if equation is not None:
            result += (
                "\n\n"
                + format_equation(
                    equation.name,
                    equation.formula,
                    equation.variables,
                )
            )
            details = format_equation_details(
                assumptions=equation.assumptions,
                validity_conditions=equation.validity_conditions,
                description=equation.description,
            )
            if details:
                result += "\n\nDetails\n" + details
        if calculation.source_citations:
            result += "\n\nSources\n" + "\n".join(
                calculation.source_citations
            )
        if calculation.warnings:
            result += "\n\nNotes\n" + "\n".join(calculation.warnings)
        return result
    knowledge = response.knowledge
    if knowledge.concepts:
        concept = next(
            (
                item
                for item in knowledge.concepts
                if item.description or item.detailed_explanation
            ),
            knowledge.concepts[0],
        )
        return (
            concept.description
            or concept.detailed_explanation
            or concept.name
        )
    if knowledge.objects:
        item = knowledge.objects[0]
        return item.attributes.get("description") or item.primary_name
    if knowledge.equations:
        return "\n\n".join(
            format_equation(item.name, item.formula, item.variables)
            for item in knowledge.equations[:3]
        )
    return (
        "No directly matched, source-backed answer was found in the "
        "local database."
    )


def print_comparison_table(matrix: dict[str, list[str]]) -> None:
    table = Table()
    table.add_column("Property")
    for object_name in matrix["Property"]:
        table.add_column(object_name, justify="right", overflow="fold")
    for property_name, values in matrix.items():
        if property_name == "Property":
            continue
        table.add_row(property_name, *values)
    if len(matrix) == 1:
        table.add_row("No sourced measurements", *["N/A"] * len(matrix["Property"]))
    Console().print(table)


def _source_summaries(sources: Iterable[Any]) -> list[dict[str, str]]:
    summaries: list[dict[str, str]] = []
    seen: set[tuple[str, str | None, str | None, str | None, str | None]] = set()
    for source in sources:
        key = (
            source.citation,
            source.url,
            source.page,
            source.chapter,
            source.section,
        )
        if key in seen:
            continue
        seen.add(key)
        summary = {"citation": source.citation}
        for field in ("url", "page", "chapter", "section"):
            value = getattr(source, field)
            if value:
                summary[field] = value
        summaries.append(summary)
        if len(summaries) == 3:
            break
    return summaries


def _add_dataset_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("csv_file", type=Path)
    parser.add_argument("--x-column", required=True)
    parser.add_argument("--y-column", required=True)
    parser.add_argument("--x-unit", required=True)
    parser.add_argument("--y-unit", required=True)
    parser.add_argument("--source", required=True, dest="source_citation")


def _run_hr_plot(
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    dataset = _load_cli_dataset(arguments, parser)
    try:
        plot = make_hr_diagram(dataset)
        svg = render_svg(plot, width=arguments.width, height=arguments.height)
    except ValueError as error:
        parser.error(str(error))
    _write_output(arguments.output, svg, arguments.force, parser)
    print(
        json.dumps(
            {
                "status": "rendered",
                "output": str(arguments.output),
                "points": len(plot.points),
                "source_citation": plot.source_citation,
                "classification": "not inferred",
            },
            indent=2,
        )
    )


def _run_period_analysis(
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> None:
    dataset = _load_cli_dataset(arguments, parser)
    try:
        result = estimate_period(
            dataset,
            minimum_frequency=arguments.minimum_frequency,
            maximum_frequency=arguments.maximum_frequency,
            frequency_count=arguments.frequency_count,
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(asdict(result), indent=2))


def _load_cli_dataset(
    arguments: argparse.Namespace,
    parser: argparse.ArgumentParser,
) -> NumericDataset:
    try:
        return load_numeric_csv(
            arguments.csv_file,
            x_column=arguments.x_column,
            y_column=arguments.y_column,
            x_unit=arguments.x_unit,
            y_unit=arguments.y_unit,
            source_citation=arguments.source_citation,
        )
    except (OSError, ValueError) as error:
        parser.error(str(error))


def _write_output(
    path: Path,
    contents: str,
    force: bool,
    parser: argparse.ArgumentParser,
) -> None:
    try:
        with path.open("w" if force else "x", encoding="utf-8") as file:
            file.write(contents)
            file.write("\n")
    except FileExistsError:
        parser.error(
            f"output file already exists: {path}; pass --force to replace it"
        )
    except OSError as error:
        parser.error(f"could not write output file {path}: {error}")


def _journal_for_connection(
    connection: sqlite3.Connection,
) -> CurationJournal:
    path = journal_path_for_connection(connection)
    if path is None:
        raise RuntimeError("curation commands require a file-backed database")
    return CurationJournal(path)


def _approve_alias(
    connection: sqlite3.Connection,
    journal: CurationJournal,
    concept_name: str,
    term: str,
) -> dict[str, Any]:
    if not term.strip():
        raise ValueError("alias term must not be empty")
    concept_id = _concept_id(connection, concept_name)
    matches = connection.execute(
        "SELECT concept_id FROM synonyms WHERE term = ? COLLATE NOCASE",
        (term.strip(),),
    ).fetchall()
    if matches and any(row[0] != concept_id for row in matches):
        raise ValueError(
            f"alias {term!r} already maps to a different concept"
        )
    with connection:
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO synonyms (concept_id, term)
            VALUES (?, ?)
            """,
            (concept_id, term.strip()),
        )
        event_id = journal.record_approval(
            "alias",
            concept=concept_name,
            term=term.strip(),
            created=cursor.rowcount == 1,
            human_approved=True,
        )
    return {
        "status": "alias_approved",
        "concept": concept_name,
        "term": term,
        "event_id": event_id,
    }


def _approve_claim(
    connection: sqlite3.Connection,
    journal: CurationJournal,
    concept_name: str,
    claim: str,
    source_citation: str,
    *,
    page: str | None,
    chapter: str | None,
    section: str | None,
) -> dict[str, Any]:
    _concept_id(connection, concept_name)
    source = connection.execute(
        "SELECT url FROM sources WHERE citation = ? COLLATE NOCASE",
        (source_citation,),
    ).fetchone()
    if source is None:
        raise LookupError(f"source citation {source_citation!r} was not found")
    event_id = journal.record_claim(
        subject=concept_name,
        text=claim,
        source_citation=source_citation,
        source_url=source[0],
        page=page,
        chapter=chapter,
        section=section,
    )
    return {
        "status": "claim_quarantined",
        "concept": concept_name,
        "verification_status": "unverified",
        "source": source_citation,
        "event_id": event_id,
    }


def _approve_edge(
    connection: sqlite3.Connection,
    journal: CurationJournal,
    concept_name: str,
    related_concept_name: str,
    relationship: str,
    source_citation: str,
    description: str | None,
) -> dict[str, Any]:
    concept_id = _concept_id(connection, concept_name)
    related_id = _concept_id(connection, related_concept_name)
    if concept_id == related_id:
        raise ValueError("a concept cannot have a relationship to itself")
    source = connection.execute(
        "SELECT source_id FROM sources WHERE citation = ? COLLATE NOCASE",
        (source_citation,),
    ).fetchone()
    if source is None:
        raise LookupError(f"source citation {source_citation!r} was not found")
    existing = connection.execute(
        """
        SELECT 1 FROM concept_relationships
        WHERE concept_id = ? AND related_concept_id = ?
          AND relationship_type = ? COLLATE NOCASE AND source_id = ?
        """,
        (concept_id, related_id, relationship.strip(), source[0]),
    ).fetchone()
    with connection:
        if existing is None:
            connection.execute(
                """
                INSERT INTO concept_relationships (
                    concept_id, related_concept_id, relationship_type,
                    source_id, description
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    concept_id,
                    related_id,
                    relationship.strip(),
                    source[0],
                    description,
                ),
            )
        event_id = journal.record_approval(
            "edge",
            concept=concept_name,
            related_concept=related_concept_name,
            relationship=relationship.strip(),
            source_citation=source_citation,
            description=description,
            human_approved=True,
            created=existing is None,
        )
    return {
        "status": "edge_approved",
        "concept": concept_name,
        "related_concept": related_concept_name,
        "relationship": relationship.strip(),
        "source": source_citation,
        "event_id": event_id,
    }


def _reject_edge(
    connection: sqlite3.Connection,
    journal: CurationJournal,
    concept_name: str,
    related_concept_name: str,
    relationship: str,
    source_citation: str,
    note: str,
) -> dict[str, Any]:
    concept_id = _concept_id(connection, concept_name)
    related_id = _concept_id(connection, related_concept_name)
    if concept_id == related_id:
        raise ValueError("a concept cannot have a relationship to itself")
    source = connection.execute(
        "SELECT source_id FROM sources WHERE citation = ? COLLATE NOCASE",
        (source_citation,),
    ).fetchall()
    if len(source) != 1:
        raise LookupError(f"source citation {source_citation!r} was not found uniquely")
    event_id = journal.reject_edge(
        concept=concept_name,
        related_concept=related_concept_name,
        relationship=relationship,
        source_citation=source_citation,
        note=note,
    )
    return {
        "status": "edge_rejected",
        "concept": concept_name,
        "related_concept": related_concept_name,
        "relationship": relationship,
        "source": source_citation,
        "event_id": event_id,
    }


def _undo_curation(
    connection: sqlite3.Connection,
    journal: CurationJournal,
    event_id: str,
    note: str,
) -> dict[str, Any]:
    if not note.strip():
        raise ValueError("undo note must not be empty")
    target = journal.get_event(event_id)
    events = journal.audit_events()
    if any(
        event.get("event") == "undo"
        and event.get("target_event_id") == event_id
        for event in events
    ):
        raise ValueError(f"curation event {event_id!r} is already undone")
    result = journal.undo_event(event_id, note)
    if (
        target.get("event") == "approved_curation"
        and target.get("action") in {"alias", "edge"}
    ):
        synchronize_curation_actions(connection, journal)
    return result


def _concept_id(connection: sqlite3.Connection, concept_name: str) -> int:
    rows = connection.execute(
        "SELECT concept_id FROM concepts WHERE name = ? COLLATE NOCASE",
        (concept_name,),
    ).fetchall()
    if len(rows) != 1:
        raise LookupError(f"concept {concept_name!r} was not found uniquely")
    return rows[0][0]


def _load_known_values(
    raw_values: str | None,
    parser: argparse.ArgumentParser,
) -> dict[str, Any]:
    if raw_values is None:
        return {}
    try:
        values = json.loads(raw_values)
    except json.JSONDecodeError as error:
        parser.error(f"--values must be valid JSON: {error.msg}")
    if not isinstance(values, dict) or not all(
        isinstance(symbol, str) for symbol in values
    ):
        parser.error("--values must be a JSON object keyed by variable symbol")
    for symbol, quantity in values.items():
        if isinstance(quantity, str):
            continue
        if (
            isinstance(quantity, dict)
            and set(quantity) <= {"value", "unit"}
            and isinstance(quantity.get("value"), str)
            and (
                "unit" not in quantity
                or isinstance(quantity["unit"], str)
            )
        ):
            continue
        parser.error(
            f"--values[{symbol!r}] must be a decimal string or an object "
            'with a string "value" and optional string "unit"'
        )
    return values


def _default_seed_directory() -> Path:
    repository_seed = Path(__file__).resolve().parents[2] / "data" / "seed"
    if repository_seed.is_dir():
        return repository_seed
    installed_seed = (
        Path(sysconfig.get_path("data"))
        / "share"
        / "astrosolver"
        / "seed"
    )
    if installed_seed.is_dir():
        return installed_seed
    raise FileNotFoundError(
        "packaged seed data are not installed; pass a seed directory explicitly"
    )


def _default_source_manifest() -> Path:
    repository_manifest = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "sources"
        / "manifest.json"
    )
    if repository_manifest.is_file():
        return repository_manifest
    installed_manifest = (
        Path(sysconfig.get_path("data"))
        / "share"
        / "astrosolver"
        / "sources"
        / "manifest.json"
    )
    if installed_manifest.is_file():
        return installed_manifest
    raise FileNotFoundError(
        "source manifest is not installed; pass its path explicitly"
    )
