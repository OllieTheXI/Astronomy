"""Offline command-line interface for database, seed, and question workflows."""

import argparse
from contextlib import closing
from dataclasses import asdict
import json
from pathlib import Path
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
from astrosolver.application import AstroSolverService, ServiceResponse
from astrosolver.application.service import generate_comparison_matrix
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine import unit_engine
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
            result = {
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
                    print_comparison_table(matrix)
                    return 0
            else:
                result = (
                    asdict(response)
                    if arguments.verbose
                    else _concise_response(response)
                )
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
