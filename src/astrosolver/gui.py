"""Offline Tkinter interface for asking AstroSolver questions."""

from contextlib import closing
from pathlib import Path
import sqlite3
from typing import Any

from astrosolver.application import AstroSolverService, generate_comparison_matrix
from astrosolver.db.setup import connect, initialize
from astrosolver.ingestion.seed_loader import load_seed_directory
from astrosolver.math_engine import unit_engine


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
            height=16,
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

        self._table_frame = ttk.Frame(results)
        self._table_frame.grid(row=0, column=0, sticky="nsew")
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
        self._table_frame.grid_remove()

        self._status = tk.StringVar(
            value="Ready - seed data is loaded locally."
        )
        ttk.Label(content, textvariable=self._status).grid(
            row=4,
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
            if response.status == "comparison":
                self._show_comparison(response)
            else:
                self._show_answer(self._response_text(response))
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

    def _show_answer(self, text: str) -> None:
        self._table_frame.grid_remove()
        self._answer_frame.grid()
        self._answer.configure(state="normal")
        self._answer.delete("1.0", "end")
        self._answer.insert("1.0", text)
        self._answer.configure(state="disabled")

    def _show_comparison(self, response: Any) -> None:
        objects = response.knowledge.objects
        if len(objects) < 2:
            self._show_answer(
                "No verifiable comparison: name at least two recognized "
                "astronomical objects."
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
        self._answer_frame.grid_remove()
        self._table_frame.grid()

    @staticmethod
    def _response_text(response: Any) -> str:
        if response.fact_lookup_answer is not None:
            return response.fact_lookup_answer
        if response.clarification_prompt:
            return response.clarification_prompt
        if response.calculation is not None:
            calculation = response.calculation
            if calculation.status == "success":
                result = (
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
                    "Calculation status: "
                    + calculation.status.replace("_", " ")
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
            answers.append(f"{equation.name}: {equation.formula}")
            answers.extend(source.citation for source in equation.sources)
        if not answers:
            return (
                "No directly matched, source-backed answer was found in the "
                "local database."
            )
        return "\n\n".join(dict.fromkeys(answers))
