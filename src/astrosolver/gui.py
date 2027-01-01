"""Offline Tkinter interface for asking AstroSolver questions."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace
from typing import Any

from astrosolver.application import AstroSolverService, generate_comparison_matrix
from astrosolver.curation import CurationJournal, journal_path_for_connection
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine import unit_engine
from astrosolver.presentation import (
    clean_status_text,
    format_equation,
    format_equation_details,
    humanize_status,
)
from astrosolver.source_documents import register_source_manifest


def launch_gui(database: str | Path, seed_directory: str | Path) -> None:
    """Open the local desktop question window; no network services are used."""
    try:
        import tkinter as tk
        from tkinter import messagebox, ttk
    except ImportError as error:
        raise RuntimeError(
            "This Python installation does not include Tkinter. "
            "Use a Python build with Tk support to open the desktop window."
        ) from error

    try:
        root = tk.Tk()
    except tk.TclError as error:
        raise RuntimeError(f"Could not open the Tk desktop window: {error}") from error

    try:
        _prepare_database(database, seed_directory)
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        root.withdraw()
        messagebox.showerror("AstroSolver could not start", str(error))
        root.destroy()
        return

    _AstroSolverWindow(root, tk, ttk, database)
    root.mainloop()


def _prepare_database(
    database: str | Path,
    seed_directory: str | Path,
) -> None:
    with closing(connect(database)) as connection:
        initialize(connection)
        report = load_seed_directory(connection, seed_directory)
        if report.rolled_back or report.invalid_records:
            details = "; ".join(report.invalid_records) or "seed import rolled back"
            raise RuntimeError(f"Could not load AstroSolver seed data: {details}")
        source_manifest = Path(seed_directory).parent / "sources" / "manifest.json"
        if source_manifest.is_file():
            register_source_manifest(connection, source_manifest)


class _AstroSolverWindow:
    def __init__(
        self,
        root: Any,
        tk: Any,
        ttk: Any,
        database: str | Path,
    ) -> None:
        self._root = root
        self._tk = tk
        self._ttk = ttk
        self._database = database
        self._last_question: str | None = None
        self._last_response: Any = None
        self._last_markdown = ""

        root.title("AstroSolver - Offline Astronomy")
        root.minsize(720, 520)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)

        content = ttk.Frame(root, padding=16)
        content.grid(row=0, column=0, sticky="nsew")
        content.columnconfigure(0, weight=1)
        content.rowconfigure(3, weight=1)

        heading = ttk.Label(
            content,
            text="Ask an astronomy question",
            font=("", 18, "bold"),
        )
        heading.grid(row=0, column=0, sticky="w")
        ttk.Label(
            content,
            text=(
                "Questions and comparisons run locally using the AstroSolver "
                "database. No network or AI service is used."
            ),
            wraplength=680,
        ).grid(row=1, column=0, sticky="w", pady=(5, 12))

        question_frame = ttk.Frame(content)
        question_frame.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        question_frame.columnconfigure(0, weight=1)
        self._question = tk.Text(question_frame, height=3, wrap="word")
        self._question.grid(row=0, column=0, sticky="ew")
        self._question.bind("<Control-Return>", self._ask)
        self._ask_button = ttk.Button(
            question_frame,
            text="Ask",
            command=self._ask,
        )
        self._ask_button.grid(row=0, column=1, sticky="ns", padx=(8, 0))

        results = ttk.Frame(content)
        results.grid(row=3, column=0, sticky="nsew")
        results.columnconfigure(0, weight=1)
        results.rowconfigure(0, weight=1)

        self._answer_frame = ttk.Frame(results)
        self._answer_frame.grid(row=0, column=0, sticky="nsew")
        self._answer_frame.columnconfigure(0, weight=1)
        self._answer_frame.rowconfigure(0, weight=1)
        self._answer = tk.Text(
            self._answer_frame,
            wrap="word",
            height=12,
            state="disabled",
        )
        self._answer.grid(row=0, column=0, sticky="nsew")
        answer_scroll = ttk.Scrollbar(
            self._answer_frame,
            orient="vertical",
            command=self._answer.yview,
        )
        answer_scroll.grid(row=0, column=1, sticky="ns")
        self._answer.configure(yscrollcommand=answer_scroll.set)
        self._fallback_frame = ttk.Frame(self._answer_frame)
        self._fallback_frame.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        self._fallback_frame.columnconfigure(0, weight=1)
        self._fallback_label = ttk.Label(
            self._fallback_frame,
            text="",
            wraplength=680,
            justify="left",
        )
        self._fallback_label.grid(row=0, column=0, sticky="w")
        self._fallback_pivots = ttk.Frame(self._fallback_frame)
        self._fallback_pivots.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self._pivot_buttons: list[Any] = []
        self._fallback_frame.grid_remove()
        self._reasoning_button = ttk.Button(
            self._answer_frame,
            text="Show Reasoning Path",
            command=lambda: self._toggle_section("reasoning"),
        )
        self._reasoning_button.grid(row=2, column=0, sticky="w", pady=(6, 0))
        self._reasoning_text = tk.Text(
            self._answer_frame,
            wrap="word",
            height=5,
            state="disabled",
        )
        self._reasoning_text.grid(row=3, column=0, sticky="ew")
        self._reasoning_text.grid_remove()
        self._related_button = ttk.Button(
            self._answer_frame,
            text="Show Related Leads",
            command=lambda: self._toggle_section("related"),
        )
        self._related_button.grid(row=4, column=0, sticky="w", pady=(4, 0))
        self._related_text = tk.Text(
            self._answer_frame,
            wrap="word",
            height=5,
            state="disabled",
        )
        self._related_text.grid(row=5, column=0, sticky="ew")
        self._related_text.grid_remove()
        self._details_button = ttk.Button(
            self._answer_frame,
            text="Show Details",
            command=lambda: self._toggle_section("details"),
        )
        self._details_button.grid(row=6, column=0, sticky="w", pady=(4, 0))
        self._details_text = tk.Text(
            self._answer_frame,
            wrap="word",
            height=5,
            state="disabled",
        )
        self._details_text.grid(row=7, column=0, sticky="ew")
        self._details_text.grid_remove()

        self._comparison_frame = ttk.Frame(results)
        self._comparison_frame.grid(row=0, column=0, sticky="nsew")
        self._comparison_frame.columnconfigure(0, weight=1)
        self._comparison_frame.rowconfigure(1, weight=1)

        self._comparison_notes = tk.Text(
            self._comparison_frame,
            wrap="word",
            height=7,
            state="disabled",
        )
        self._comparison_notes.grid(row=0, column=0, sticky="nsew")
        notes_scroll = ttk.Scrollbar(
            self._comparison_frame,
            orient="vertical",
            command=self._comparison_notes.yview,
        )
        notes_scroll.grid(row=0, column=1, sticky="ns")
        self._comparison_notes.configure(yscrollcommand=notes_scroll.set)

        self._table_frame = ttk.Frame(self._comparison_frame)
        self._table_frame.grid(row=1, column=0, sticky="nsew")
        self._table_frame.columnconfigure(0, weight=1)
        self._table_frame.rowconfigure(0, weight=1)
        self._table = ttk.Treeview(self._table_frame, show="headings")
        self._table.grid(row=0, column=0, sticky="nsew")
        table_y_scroll = ttk.Scrollbar(
            self._table_frame,
            orient="vertical",
            command=self._table.yview,
        )
        table_y_scroll.grid(row=0, column=1, sticky="ns")
        table_x_scroll = ttk.Scrollbar(
            self._table_frame,
            orient="horizontal",
            command=self._table.xview,
        )
        table_x_scroll.grid(row=1, column=0, sticky="ew")
        self._table.configure(
            yscrollcommand=table_y_scroll.set,
            xscrollcommand=table_x_scroll.set,
        )
        self._comparison_frame.grid_remove()

        self._status = tk.StringVar(
            value="Ready - seed data is loaded locally."
        )
        feedback = ttk.Frame(content)
        feedback.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(
            feedback,
            text="Helpful",
            command=lambda: self._record_feedback(True),
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            feedback,
            text="Not helpful",
            command=lambda: self._record_feedback(False),
        ).grid(row=0, column=1, sticky="w", padx=(6, 0))
        ttk.Button(
            feedback,
            text="Review unanswered",
            command=self._review_gaps,
        ).grid(row=0, column=2, sticky="w", padx=(6, 0))
        actions = ttk.Frame(content)
        actions.grid(row=5, column=0, sticky="ew", pady=(6, 0))
        self._capture_gap_button = ttk.Button(
            actions,
            text="Capture to Gap Queue",
            command=self._capture_gap,
            state="disabled",
        )
        self._capture_gap_button.grid(row=0, column=0, sticky="w")
        self._export_button = ttk.Button(
            actions,
            text="Export as Markdown",
            command=self._choose_markdown_export,
            state="disabled",
        )
        self._export_button.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self._solver_button = ttk.Button(
            actions,
            text="Open quantitative solver",
            command=self._open_solver_suggestion,
            state="disabled",
        )
        self._solver_button.grid(row=0, column=2, sticky="w", padx=(6, 0))
        ttk.Label(content, textvariable=self._status).grid(
            row=6,
            column=0,
            sticky="w",
            pady=(10, 0),
        )
        self._question.focus_set()

    def _ask(self, _event: Any = None) -> str:
        question = self._question.get("1.0", "end").strip()
        if not question:
            self._status.set("Type a question first.")
            return "break"

        self._ask_button.configure(state="disabled")
        self._status.set("Searching the local database...")
        self._root.update_idletasks()
        try:
            with closing(connect(self._database)) as connection:
                initialize(connection)
                response = AstroSolverService(connection).answer(question)
            self._last_question = question
            self._last_response = response
            if response.status == "comparison":
                self._show_comparison(response)
            else:
                self._show_answer(self._response_text(response), response)
            self._capture_gap_button.configure(
                state=(
                    "normal"
                    if self._response_is_weak(response)
                    else "disabled"
                )
            )
            self._export_button.configure(state="normal")
            self._configure_solver_action(response)
            self._question.delete("1.0", "end")
            self._question.focus_set()
            self._status.set(
                "Finished - results came from local database records. "
                "Type another question whenever you're ready."
            )
        except (sqlite3.Error, ValueError, RuntimeError) as error:
            self._show_answer(f"Could not answer the question: {error}")
            self._status.set("The request failed; see the message above.")
        finally:
            self._ask_button.configure(state="normal")
        return "break"

    def _record_feedback(self, relevant: bool) -> None:
        if self._last_question is None or self._last_response is None:
            self._status.set("Ask a question before rating an answer.")
            return
        parsed = self._last_response.knowledge.parsed_question
        candidates = (
            ("concept", parsed.concept_matches, "name"),
            ("object", parsed.object_matches, "primary_name"),
            ("equation", parsed.equation_matches, "name"),
        )
        selected = next(
            (
                (entity_type, getattr(matches[0], attribute))
                for entity_type, matches, attribute in candidates
                if matches
            ),
            None,
        )
        if selected is None:
            self._status.set("This answer has no ranked record to rate.")
            return
        entity_type, entity_name = selected
        with closing(connect(self._database)) as connection:
            initialize(connection)
            path = journal_path_for_connection(connection)
            if path is None:
                self._status.set(
                    "Feedback requires a file-backed local database."
                )
                return
            CurationJournal(path).record_feedback(
                self._last_question,
                entity_type,
                entity_name,
                relevant,
            )
        rating = "helpful" if relevant else "not helpful"
        self._status.set(f"Recorded local relevance feedback: {rating}.")

    def _review_gaps(self) -> None:
        from tkinter import messagebox

        with closing(connect(self._database)) as connection:
            path = journal_path_for_connection(connection)
            gaps = CurationJournal(path).list_gaps() if path is not None else ()
        if not gaps:
            messagebox.showinfo(
                "Unanswered questions",
                "There are no unresolved unanswered questions.",
                parent=self._root,
            )
            return
        summary = "\n".join(f"{gap.count}x: {gap.query}" for gap in gaps)
        messagebox.showinfo(
            "Unanswered questions",
            summary,
            parent=self._root,
        )

    def _show_answer(self, text: str, response: Any = None) -> None:
        self._comparison_frame.grid_remove()
        self._answer_frame.grid()
        self._render_abstention(response)
        self._answer.configure(state="normal")
        self._answer.delete("1.0", "end")
        decorated = self._insert_linked_text(self._answer, text, response)
        self._answer.configure(state="disabled")
        self._last_markdown = decorated
        self._populate_reasoning_sections(response)

    def _render_abstention(self, response: Any = None) -> None:
        context = getattr(response, "abstention_context", None)
        if context is None:
            for button in self._pivot_buttons:
                button.destroy()
            self._pivot_buttons.clear()
            self._fallback_frame.grid_remove()
            return

        missing = ", ".join(context.missing_pieces) or "the requested details"
        recognized = (
            ", ".join(context.recognized_pieces) or "no matching concepts"
        )
        self._fallback_label.configure(
            text=(
                f"I am missing verified data on {missing}, but I do have "
                f"information on {recognized}."
            )
        )
        for button in self._pivot_buttons:
            button.destroy()
        self._pivot_buttons.clear()
        for index, concept in enumerate(context.graph_pivots):
            button = self._ttk.Button(
                self._fallback_pivots,
                text=concept,
                command=lambda selected=concept: self._submit_graph_pivot(
                    selected
                ),
            )
            button.grid(row=0, column=index, padx=(0, 5), sticky="w")
            self._pivot_buttons.append(button)
        self._fallback_frame.grid()

    def _configure_solver_action(self, response: Any) -> None:
        handoff = getattr(
            getattr(response, "abstention_context", None),
            "solver_handoff",
            None,
        )
        solver_suggestion = getattr(response, "solver_suggestion", None)
        self._solver_button.configure(
            text=(
                f"Calculate {handoff.name} instead"
                if handoff is not None
                else "Open quantitative solver"
            ),
            state=(
                "normal"
                if handoff is not None or solver_suggestion is not None
                else "disabled"
            )
        )

    def _submit_graph_pivot(self, concept: str) -> None:
        self._question.delete("1.0", "end")
        self._question.insert("1.0", f"Explain {concept}.")
        self._ask()

    def _show_comparison(self, response: Any) -> None:
        objects = response.knowledge.objects
        if len(objects) < 2:
            self._show_answer(
                "No verifiable comparison: name at least two recognized "
                "astronomical objects.",
                response,
            )
            return
        intent = response.knowledge.parsed_question.fact_lookup_intent
        matrix = generate_comparison_matrix(
            objects,
            unit_engine,
            property_name=(
                None if intent.property_name == "generic" else intent.property_name
            ),
        )
        names = matrix["Property"]
        property_rows = [
            (name, values)
            for name, values in matrix.items()
            if name != "Property"
        ]
        if not property_rows:
            property_rows = [
                ("No sourced measurements", ["N/A"] * len(names))
            ]

        columns = ("Property", *names)
        self._table.configure(columns=columns)
        self._table.heading("Property", text="Property")
        self._table.column("Property", width=170, anchor="w", stretch=False)
        for name in names:
            self._table.heading(name, text=name)
            self._table.column(name, width=260, anchor="w", stretch=True)
        for row in self._table.get_children():
            self._table.delete(row)
        for name, values in property_rows:
            self._table.insert("", "end", values=(name, *values))
        notes = getattr(response, "qualitative_answer", None)
        notes = notes or "No sourced qualitative notes are available."
        self._comparison_notes.configure(state="normal")
        self._comparison_notes.delete("1.0", "end")
        decorated_notes = self._insert_linked_text(
            self._comparison_notes,
            notes,
            response,
        )
        self._comparison_notes.configure(state="disabled")
        markdown_rows = [
            "| Property | " + " | ".join(names) + " |",
            "| --- | " + " | ".join("---" for _ in names) + " |",
        ]
        markdown_rows.extend(
            "| "
            + name
            + " | "
            + " | ".join(values)
            + " |"
            for name, values in property_rows
        )
        self._last_markdown = (
            f"# {self._last_question or 'AstroSolver comparison'}\n\n"
            f"{decorated_notes}\n\n"
            + "\n".join(markdown_rows)
        )
        self._populate_reasoning_sections(response)
        self._answer_frame.grid_remove()
        self._comparison_frame.grid()

    def _source_references(self, response: Any) -> dict[int, Any]:
        if response is None:
            return {}
        knowledge = getattr(response, "knowledge", None)
        if knowledge is None:
            return {}
        references: dict[int, Any] = {}

        def add(source: Any) -> None:
            if source is not None and getattr(source, "source_id", None) is not None:
                references[source.source_id] = source

        for record in (
            *getattr(knowledge, "concepts", ()),
            *getattr(knowledge, "equations", ()),
            *getattr(knowledge, "objects", ()),
        ):
            for source in getattr(record, "sources", ()):
                add(source)
            for relationship in getattr(record, "relationships", ()):
                add(getattr(relationship, "source", None))
            for association in getattr(record, "concept_associations", ()):
                add(getattr(association, "source", None))
        for edge in (
            *getattr(knowledge, "related_edges", ()),
            *getattr(knowledge, "reported_disagreements", ()),
        ):
            add(getattr(edge, "source", None))
        for inference in getattr(knowledge, "derived_inferences", ()):
            for premise in inference.premises:
                add(premise.source)
        citations = list(getattr(
            getattr(response, "calculation", None),
            "source_citations",
            (),
        ))
        citations.extend(
            claim.source_citation
            for claim in getattr(knowledge, "curated_claims", ())
        )
        citations.extend(
            getattr(source, "citation", "")
            for source in references.values()
        )
        if citations:
            with closing(connect(self._database)) as connection:
                for citation in dict.fromkeys(citations):
                    if any(
                        source.citation == citation
                        for source in references.values()
                    ):
                        continue
                    row = connection.execute(
                        "SELECT source_id, citation, doi, url "
                        "FROM sources WHERE citation = ?",
                        (citation,),
                    ).fetchone()
                    if row is not None:
                        references[row[0]] = SimpleNamespace(
                            source_id=row[0],
                            citation=row[1],
                            doi=row[2],
                            url=row[3],
                        )
        return references

    def _insert_linked_text(
        self,
        widget: Any,
        text: str,
        response: Any,
    ) -> str:
        references = self._source_references(response)
        decorated = text
        for source_id, reference in sorted(
            references.items(),
            key=lambda item: (-len(item[1].citation), item[0]),
        ):
            citation = re.escape(reference.citation)
            decorated = re.sub(
                citation,
                lambda match, item_id=source_id: (
                    f"{match.group(0)} [S{item_id}]"
                ),
                decorated,
            )
        widget.insert("1.0", decorated)
        for source_id in references:
            tag = f"source-id-{source_id}"
            for match in re.finditer(rf"\[S{source_id}\]", decorated):
                start = f"1.0+{match.start()}c"
                end = f"1.0+{match.end()}c"
                widget.tag_add(tag, start, end)
            widget.tag_configure(tag, foreground="#1769aa", underline=True)
            widget.tag_bind(
                tag,
                "<Button-1>",
                lambda _event, item_id=source_id: self._open_source_card(
                    item_id
                ),
            )
        return decorated

    def _source_card_text(self, source_id: int) -> str:
        with closing(connect(self._database)) as connection:
            initialize(connection)
            source = connection.execute(
                """
                SELECT citation, doi, url, published_year
                FROM sources WHERE source_id = ?
                """,
                (source_id,),
            ).fetchone()
            if source is None:
                raise LookupError(f"source ID {source_id} was not found")
            documents = connection.execute(
                """
                SELECT title, filename, canonical_url, license_id,
                       reuse_status, reuse_notes, locators_json
                FROM source_documents
                WHERE source_id = ?
                ORDER BY document_key
                """,
                (source_id,),
            ).fetchall()
        details = [
            f"Citation: {source[0]}",
            f"DOI: {source[1] or 'N/A'}",
            f"URL: {source[2] or 'N/A'}",
            f"Published year: {source[3] or 'N/A'}",
        ]
        statuses = self._source_verification_statuses(source_id)
        details.append(
            "Referenced record verification: "
            + (", ".join(statuses) if statuses else "not specified")
        )
        if not documents:
            details.append("Registered document/license metadata: N/A")
        for (
            title,
            filename,
            url,
            license_id,
            reuse_status,
            notes,
            raw_locators,
        ) in documents:
            details.extend(
                (
                    "",
                    f"Document: {title} ({filename})",
                    f"Document URL: {url or 'N/A'}",
                    f"License: {license_id or 'N/A'}",
                    f"Reuse status: {reuse_status}",
                    f"Reuse notes: {notes or 'N/A'}",
                )
            )
            try:
                locators = json.loads(raw_locators)
            except json.JSONDecodeError:
                locators = "Invalid locator metadata; run the integrity audit."
            details.append(
                "Locators: "
                + (
                    self._format_locators(locators)
                    if isinstance(locators, list)
                    else str(locators)
                )
            )
        return "\n".join(details)

    @staticmethod
    def _format_locators(locators: list[Any]) -> str:
        formatted = []
        for locator in locators:
            if isinstance(locator, dict):
                formatted.append(
                    ", ".join(
                        f"{key}: {value}"
                        for key, value in sorted(locator.items())
                    )
                )
            else:
                formatted.append(str(locator))
        return "; ".join(formatted) or "No locators registered."

    def _source_verification_statuses(self, source_id: int) -> tuple[str, ...]:
        response = self._last_response
        knowledge = getattr(response, "knowledge", None)
        if knowledge is None:
            return ()
        statuses = []
        for record in (
            *getattr(knowledge, "concepts", ()),
            *getattr(knowledge, "equations", ()),
        ):
            if any(
                source.source_id == source_id
                for source in getattr(record, "sources", ())
            ):
                statuses.append(
                    f"{record.name}: "
                    f"{humanize_status(record.verification_status)}"
                )
        for astronomical_object in getattr(knowledge, "objects", ()):
            for association in getattr(
                astronomical_object,
                "concept_associations",
                (),
            ):
                if (
                    association.source is not None
                    and association.source.source_id == source_id
                ):
                    statuses.append(
                        f"{association.concept.name}: "
                        f"{humanize_status(association.concept.verification_status)}"
                    )
        return tuple(dict.fromkeys(statuses))

    def _open_source_card(self, source_id: int) -> None:
        try:
            source_text = self._source_card_text(source_id)
        except (LookupError, sqlite3.Error, ValueError) as error:
            self._status.set(f"Could not open source card: {error}")
            return
        drawer = self._tk.Toplevel(self._root)
        drawer.title("AstroSolver - Source card")
        drawer.transient(self._root)
        drawer.columnconfigure(0, weight=1)
        drawer.rowconfigure(0, weight=1)
        text = self._tk.Text(drawer, wrap="word", width=64, height=28)
        text.grid(row=0, column=0, sticky="nsew", padx=12, pady=12)
        text.insert("1.0", source_text)
        text.configure(state="disabled")
        self._ttk.Button(drawer, text="Close", command=drawer.destroy).grid(
            row=1,
            column=0,
            sticky="e",
            padx=12,
            pady=(0, 12),
        )

    def _populate_reasoning_sections(self, response: Any) -> None:
        knowledge = getattr(response, "knowledge", None)
        reasoning = []
        related = []
        details = []
        if knowledge is not None:
            parsed = knowledge.parsed_question
            reasoning.extend(
                f"Matched concept: {match.name}"
                for match in parsed.concept_matches[:5]
            )
            reasoning.extend(
                f"Matched equation: {match.name}"
                for match in parsed.equation_matches[:3]
            )
            reasoning.extend(
                f"Rule {item.rule_name}: {item.subject} "
                f"--{item.relationship_type}--> {item.object}; premises: "
                + "; ".join(premise.source.citation for premise in item.premises)
                for item in getattr(knowledge, "derived_inferences", ())
            )
            related.extend(
                f"{edge.source_concept} --{edge.relationship_type}--> "
                f"{edge.target_concept} "
                f"({edge.hop_count} hop(s); {edge.source.citation})"
                for edge in getattr(knowledge, "related_edges", ())
            )
            related.extend(
                f"Reported disagreement: {edge.source_concept} "
                f"--{edge.relationship_type}--> {edge.target_concept}; "
                f"{edge.source.citation}"
                for edge in getattr(
                    knowledge,
                    "reported_disagreements",
                    (),
                )
            )
            suggestion = getattr(response, "solver_suggestion", None)
            if suggestion is not None:
                details.append(
                    format_equation_details(
                        assumptions=getattr(suggestion, "assumptions", None),
                        validity_conditions=getattr(
                            suggestion,
                            "validity_conditions",
                            None,
                        ),
                        description=getattr(suggestion, "description", None),
                    )
                )
            else:
                details.extend(
                    format_equation_details(
                        assumptions=equation.assumptions,
                        validity_conditions=equation.validity_conditions,
                        description=equation.description,
                    )
                    for equation in getattr(knowledge, "equations", ())
                )
        details = [detail for detail in details if detail]
        self._set_collapsible_text(
            self._reasoning_text,
            self._reasoning_button,
            "Reasoning Path",
            "\n".join(reasoning) or "No explicit reasoning steps were recorded.",
            response,
        )
        self._set_collapsible_text(
            self._related_text,
            self._related_button,
            "Related Leads",
            "\n".join(related) or "No related sourced leads were found.",
            response,
        )
        self._set_collapsible_text(
            self._details_text,
            self._details_button,
            "Details",
            "\n\n".join(details) or "No additional equation details are available.",
            response,
        )

    def _set_collapsible_text(
        self,
        widget: Any,
        button: Any,
        title: str,
        text: str,
        response: Any,
    ) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        self._insert_linked_text(widget, text, response)
        widget.configure(state="disabled")
        widget.grid_remove()
        button.configure(text=f"Show {title}")

    def _toggle_section(self, section: str) -> None:
        sections = {
            "reasoning": (
                self._reasoning_text,
                self._reasoning_button,
                "Reasoning Path",
            ),
            "related": (
                self._related_text,
                self._related_button,
                "Related Leads",
            ),
            "details": (self._details_text, self._details_button, "Details"),
        }
        widget, button, title = sections[section]
        if widget.winfo_ismapped():
            widget.grid_remove()
            button.configure(text=f"Show {title}")
        else:
            widget.grid()
            button.configure(text=f"Hide {title}")

    @staticmethod
    def _response_is_weak(response: Any) -> bool:
        if response.status in {
            "abstain",
            "clarification_required",
            "missing_information",
        }:
            return True
        fact_answer = getattr(response, "fact_lookup_answer", None)
        if fact_answer and fact_answer.startswith("No verifiable data"):
            return True
        qualitative = getattr(response, "qualitative_answer", None)
        if qualitative and qualitative.startswith(
            "No source-backed qualitative explanation"
        ):
            return True
        return not any(
            getattr(response.knowledge, attribute, ())
            for attribute in ("concepts", "objects", "equations")
        )

    def _capture_gap(self) -> None:
        if self._last_question is None or self._last_response is None:
            self._status.set("Ask a question before capturing a gap.")
            return
        try:
            with closing(connect(self._database)) as connection:
                journal = CurationJournal(
                    journal_path_for_connection(connection)
                ) if journal_path_for_connection(connection) else None
                if journal is None:
                    raise RuntimeError(
                        "Gap capture requires a file-backed database."
                    )
                journal.record_gap(
                    self._last_question,
                    "Manually captured weak answer for source review.",
                )
        except (OSError, RuntimeError, sqlite3.Error, ValueError) as error:
            self._status.set(f"Could not capture gap: {error}")
            return
        self._status.set("Captured this question in the local gap queue.")

    def _choose_markdown_export(self) -> None:
        from tkinter import filedialog

        output_path = filedialog.asksaveasfilename(
            parent=self._root,
            title="Export AstroSolver answer",
            defaultextension=".md",
            filetypes=(("Markdown", "*.md"),),
        )
        if output_path:
            self._export_markdown_to(output_path)

    def _export_markdown_to(self, output_path: str | Path) -> None:
        if not self._last_markdown:
            self._status.set("There is no answer to export yet.")
            return
        references = self._source_references(self._last_response)
        sources = "\n".join(
            f"[S{source_id}]: {reference.url or reference.citation}"
            for source_id, reference in sorted(references.items())
        )
        contents = self._last_markdown
        if sources:
            contents += "\n\n## Sources\n\n" + sources
        try:
            Path(output_path).write_text(contents + "\n", encoding="utf-8")
        except OSError as error:
            self._status.set(f"Could not export Markdown: {error}")
            return
        self._status.set(f"Exported Markdown to {output_path}.")

    def _open_solver_suggestion(self) -> None:
        suggestion = getattr(self._last_response, "solver_suggestion", None)
        if suggestion is None:
            self._status.set("No unambiguous equation suggestion is available.")
            return
        dialog = self._tk.Toplevel(self._root)
        dialog.title(f"Quantitative solver - {suggestion.equation_name}")
        dialog.transient(self._root)
        dialog.columnconfigure(0, weight=1)
        self._ttk.Label(
            dialog,
            text=format_equation(
                suggestion.equation_name,
                suggestion.formula,
                getattr(suggestion, "variables", ()),
            ),
            wraplength=500,
        ).grid(row=0, column=0, sticky="w", padx=12, pady=8)
        self._ttk.Label(dialog, text="Target variable").grid(
            row=1,
            column=0,
            sticky="w",
            padx=12,
        )
        target = self._tk.StringVar(value="")
        self._ttk.Combobox(
            dialog,
            textvariable=target,
            values=suggestion.target_symbols,
            state="readonly",
        ).grid(row=2, column=0, sticky="ew", padx=12)
        input_entries = {}
        row = 3
        target_symbols = set(suggestion.target_symbols)
        for variable in getattr(suggestion, "variables", ()):
            symbol = str(variable["symbol"])
            unit = variable.get("unit")
            if symbol in target_symbols or not unit:
                continue
            self._ttk.Label(
                dialog,
                text=f"{variable['name']} ({symbol}, {unit})",
            ).grid(row=row, column=0, sticky="w", padx=12, pady=(6, 0))
            entry = self._tk.Entry(dialog)
            entry.grid(row=row + 1, column=0, sticky="ew", padx=12)
            known_value = suggestion.known_values.get(symbol, {})
            if known_value:
                entry.insert(0, known_value["value"])
            input_entries[symbol] = (entry, unit)
            row += 2
        if not input_entries:
            self._ttk.Label(
                dialog,
                text="No explicit input values are available to prefill.",
                wraplength=500,
            ).grid(row=row, column=0, sticky="w", padx=12, pady=8)
            row += 1
        if suggestion.notes:
            self._ttk.Label(
                dialog,
                text="\n".join(suggestion.notes),
                wraplength=500,
            ).grid(row=row, column=0, sticky="w", padx=12)
            row += 1
        self._ttk.Button(
            dialog,
            text="Calculate",
            command=lambda: self._run_suggested_calculation(
                dialog,
                suggestion,
                target.get(),
                {
                    symbol: {
                        "value": entry.get().strip(),
                        "unit": unit,
                    }
                    for symbol, (entry, unit) in input_entries.items()
                    if entry.get().strip()
                },
            ),
        ).grid(row=row, column=0, sticky="e", padx=12, pady=12)

    def _run_suggested_calculation(
        self,
        dialog: Any,
        suggestion: Any,
        target_symbol: str,
        known_values: dict[str, dict[str, str]],
    ) -> None:
        if not isinstance(known_values, dict):
            self._status.set("Enter numeric values for the equation variables.")
            return
        if target_symbol not in suggestion.target_symbols:
            self._status.set("Choose a valid target variable.")
            return
        try:
            with closing(connect(self._database)) as connection:
                initialize(connection)
                response = AstroSolverService(connection).answer(
                    f"Calculate {suggestion.equation_name}.",
                    known_values=known_values,
                    target_variable=target_symbol,
                    equation_id=suggestion.equation_id,
                )
        except (sqlite3.Error, ValueError, RuntimeError) as error:
            self._status.set(f"Calculation was not run: {error}")
            return
        self._last_response = response
        self._show_answer(self._response_text(response), response)
        dialog.destroy()
        self._status.set(
            "Computed result is separate from cited historical source facts."
        )

    @staticmethod
    def _response_text(response: Any) -> str:
        if response.fact_lookup_answer is not None:
            return clean_status_text(response.fact_lookup_answer)
        qualitative_answer = getattr(response, "qualitative_answer", None)
        if qualitative_answer is not None:
            suggestion = getattr(response, "solver_suggestion", None)
            if suggestion is None:
                return qualitative_answer
            equation = format_equation(
                suggestion.equation_name,
                suggestion.formula,
                getattr(suggestion, "variables", ()),
            )
            return (
                f"{qualitative_answer}\n\n"
                f"This looks like a calculation for the "
                f"{suggestion.equation_name}.\n"
                f"{equation}\n"
                "Choose Open quantitative solver to review explicit inputs."
            )
        if response.clarification_prompt:
            return response.clarification_prompt
        if response.calculation is not None:
            calculation = response.calculation
            if calculation.status == "success":
                result = (
                    "Computed result:\n"
                    f"{calculation.target_variable_name}: "
                    f"{calculation.final_numerical_result}"
                )
                if calculation.final_unit:
                    result += f" {calculation.final_unit}"
            elif calculation.missing_variables:
                result = (
                    "Please provide values for: "
                    + ", ".join(calculation.missing_variables)
                )
            else:
                result = (
                    "This calculation could not be completed with the current "
                    "inputs. Check the equation details or provide missing values."
                )
            if calculation.source_citations:
                result += "\n\nSources:\n" + "\n".join(
                    calculation.source_citations
                )
            if calculation.warnings:
                result += "\n\nNotes:\n" + "\n".join(calculation.warnings)
            return result

        knowledge = response.knowledge
        answers = []
        for concept in knowledge.concepts:
            description = concept.description or concept.detailed_explanation
            if description:
                answers.append(description)
            answers.extend(source.citation for source in concept.sources)
        for astronomical_object in knowledge.objects:
            description = astronomical_object.attributes.get("description")
            if description:
                answers.append(description)
            answers.extend(source.citation for source in astronomical_object.sources)
        for equation in knowledge.equations:
            answers.append(
                format_equation(
                    equation.name,
                    equation.formula,
                    equation.variables,
                )
            )
            answers.extend(source.citation for source in equation.sources)
        if not answers:
            return (
                "No directly matched, source-backed answer was found in the "
                "local database."
            )
        result = "\n\n".join(dict.fromkeys(answers))
        suggestion = getattr(response, "solver_suggestion", None)
        if suggestion is not None:
            equation = format_equation(
                suggestion.equation_name,
                suggestion.formula,
                getattr(suggestion, "variables", ()),
            )
            result += (
                "\n\nThis looks like a calculation for the "
                f"{suggestion.equation_name}.\n"
                f"{equation}\n"
                "Choose Open quantitative solver to review explicit inputs."
            )
        return result
