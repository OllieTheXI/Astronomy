from contextlib import closing
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from astrosolver import gui
from astrosolver.cli import main
from astrosolver.curation import CurationJournal
from astrosolver.db.setup import connect
from astrosolver.retrieval.knowledge import SourceReference

SEED_DIRECTORY = Path(__file__).parents[1] / "data" / "seed"


def test_gui_launch_initializes_and_idempotently_seeds_database(tmp_path):
    database = tmp_path / "gui.db"

    gui._prepare_database(database, SEED_DIRECTORY)
    gui._prepare_database(database, SEED_DIRECTORY)

    with closing(connect(database)) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM astronomical_objects"
        ).fetchone()[0] > 0
        assert connection.execute(
            "SELECT COUNT(*) FROM object_measurements"
        ).fetchone()[0] > 0
        assert connection.execute(
            "SELECT COUNT(*) FROM source_documents"
        ).fetchone()[0] == 13
        assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_cli_no_command_and_gui_subcommand_launch_desktop(
    monkeypatch,
    tmp_path,
):
    calls = []
    monkeypatch.setattr(
        gui,
        "launch_gui",
        lambda database, seed_directory: calls.append(
            (database, seed_directory)
        ),
    )
    database = str(tmp_path / "gui.db")

    assert main(["--database", database]) == 0
    assert main(["--database", database, "gui"]) == 0

    assert len(calls) == 2
    assert all(call[0] == database for call in calls)
    assert calls[0][1] == calls[1][1]


def test_gui_database_setup_errors_are_not_silently_ignored(tmp_path):
    missing_seed_directory = tmp_path / "missing-seed"

    with pytest.raises(FileNotFoundError, match="seed directory does not exist"):
        gui._prepare_database(tmp_path / "gui.db", missing_seed_directory)


def test_gui_displays_qualitative_answer_instead_of_diagnostics():
    response = SimpleNamespace(
        fact_lookup_answer=None,
        qualitative_answer="Source-backed explanation: cited answer.",
    )

    assert gui._AstroSolverWindow._response_text(response) == (
        "Source-backed explanation: cited answer."
    )


def test_gui_displays_qualitative_notes_with_comparison_matrix(monkeypatch):
    class Frame:
        visible = False

        def grid(self):
            self.visible = True

        def grid_remove(self):
            self.visible = False

    class Notes:
        text = ""
        visible = True

        def configure(self, **_kwargs):
            pass

        def delete(self, _start, _end):
            self.text = ""

        def insert(self, _index, value):
            self.text = value

        def grid_remove(self):
            self.visible = False

        def grid(self):
            self.visible = True

    class Table:
        rows = []

        def configure(self, **_kwargs):
            pass

        def heading(self, *_args, **_kwargs):
            pass

        def column(self, *_args, **_kwargs):
            pass

        def get_children(self):
            return ()

        def insert(self, _parent, _index, *, values):
            self.rows.append(values)

    class Button:
        text = ""

        def configure(self, **kwargs):
            self.text = kwargs.get("text", self.text)

    window = object.__new__(gui._AstroSolverWindow)
    window._answer_frame = Frame()
    window._comparison_frame = Frame()
    window._comparison_notes = Notes()
    window._table = Table()
    window._reasoning_text = Notes()
    window._related_text = Notes()
    window._reasoning_button = Button()
    window._related_button = Button()
    window._last_question = "Compare M31 and M82."
    response = SimpleNamespace(
        knowledge=SimpleNamespace(
            objects=(object(), object()),
            parsed_question=SimpleNamespace(
                fact_lookup_intent=SimpleNamespace(property_name="generic"),
                concept_matches=(),
                equation_matches=(),
            ),
        ),
        qualitative_answer="Sourced notes for both objects.",
    )
    monkeypatch.setattr(
        gui,
        "generate_comparison_matrix",
        lambda *_args, **_kwargs: {
            "Property": ["M31", "M82"],
            "Distance": ["2.5 Mpc", "3.6 Mpc"],
        },
    )

    window._show_comparison(response)

    assert window._comparison_notes.text == "Sourced notes for both objects."
    assert window._comparison_frame.visible
    assert not window._answer_frame.visible
    assert window._table.rows == [
        ("Distance", "2.5 Mpc", "3.6 Mpc"),
    ]


def test_gui_clears_question_and_focuses_input_after_answer(monkeypatch):
    class Question:
        value = "How far away is the Sun?"
        focused = False

        def get(self, _start, _end):
            return self.value

        def delete(self, _start, _end):
            self.value = ""

        def focus_set(self):
            self.focused = True

    class Status:
        def set(self, value):
            self.value = value

    class Button:
        state = "normal"

        def configure(self, **kwargs):
            self.state = kwargs.get("state", self.state)

    window = object.__new__(gui._AstroSolverWindow)
    window._question = Question()
    window._ask_button = Button()
    window._status = Status()
    window._capture_gap_button = Button()
    window._export_button = Button()
    window._solver_button = Button()
    window._root = SimpleNamespace(update_idletasks=lambda: None)
    window._database = ":memory:"
    window._show_answer = lambda text, *_args: setattr(
        window,
        "shown_answer",
        text,
    )

    response = SimpleNamespace(
        status="fact_lookup",
        fact_lookup_answer="The answer is in the database.",
        clarification_prompt=None,
        calculation=None,
        knowledge=SimpleNamespace(
            concepts=(),
            objects=(),
            equations=(),
        ),
    )
    monkeypatch.setattr(
        gui,
        "connect",
        lambda _database: sqlite3.connect(":memory:"),
    )
    monkeypatch.setattr(gui, "initialize", lambda _connection: None)
    monkeypatch.setattr(
        gui,
        "AstroSolverService",
        lambda _connection: SimpleNamespace(answer=lambda _question: response),
    )

    assert window._ask() == "break"

    assert window.shown_answer == "The answer is in the database."
    assert window._question.value == ""
    assert window._question.focused
    assert "another question" in window._status.value


def test_gui_citation_ids_open_a_source_card_drawer(tmp_path):
    database = tmp_path / "source-card.db"
    connection = connect(database)
    try:
        from astrosolver.db.setup import initialize

        initialize(connection)
        source_id = connection.execute(
            "INSERT INTO sources (citation, doi, url) VALUES (?, ?, ?)",
            ("Synthetic clickable source", "10.0000/example", "https://example.invalid"),
        ).lastrowid
        connection.commit()
    finally:
        connection.close()

    reference = SourceReference(
        source_id=source_id,
        citation="Synthetic clickable source",
        doi="10.0000/example",
        url="https://example.invalid",
        role="definition",
    )
    response = SimpleNamespace(
        knowledge=SimpleNamespace(
            concepts=(
                SimpleNamespace(
                    name="Synthetic concept",
                    verification_status="partially_verified",
                    sources=(reference,),
                    relationships=(),
                    concept_associations=(),
                ),
            ),
            equations=(),
            objects=(),
            related_edges=(),
            reported_disagreements=(),
            derived_inferences=(),
            curated_claims=(),
        ),
        calculation=None,
    )

    class Text:
        tags = {}
        inserted = ""

        def __init__(self, *_args, **_kwargs):
            self.tags = {}
            self.inserted = ""

        def insert(self, _index, text):
            self.inserted = text

        def tag_add(self, tag, _start, _end):
            self.tags.setdefault(tag, {})

        def tag_configure(self, tag, **_kwargs):
            self.tags.setdefault(tag, {})

        def tag_bind(self, tag, _sequence, callback):
            self.tags.setdefault(tag, {})["callback"] = callback

        def grid(self, **_kwargs):
            pass

        def configure(self, **_kwargs):
            pass

    class Drawer:
        title_text = ""

        def title(self, value):
            self.title_text = value

        def transient(self, _root):
            pass

        def columnconfigure(self, *_args, **_kwargs):
            pass

        def rowconfigure(self, *_args, **_kwargs):
            pass

        def destroy(self):
            pass

    class FakeTk:
        def __init__(self):
            self.drawer = Drawer()
            self.text = None

        def Toplevel(self, _root):
            return self.drawer

        def Text(self, *args, **kwargs):
            self.text = Text(*args, **kwargs)
            return self.text

    class FakeButton:
        def __init__(self, _drawer, **kwargs):
            self.command = kwargs["command"]

        def grid(self, **_kwargs):
            pass

    class FakeTtk:
        Button = FakeButton

    opened = []
    window = object.__new__(gui._AstroSolverWindow)
    window._database = database
    window._last_response = response
    window._root = object()
    window._tk = FakeTk()
    window._ttk = FakeTtk()
    window._status = SimpleNamespace(set=lambda message: opened.append(message))
    widget = Text()

    rendered = window._insert_linked_text(
        widget,
        "A source-backed statement. Synthetic clickable source.",
        response,
    )
    widget.tags[f"source-id-{source_id}"]["callback"](None)

    assert f"[S{source_id}]" in rendered
    assert window._tk.drawer.title_text == "AstroSolver - Source card"
    assert "Synthetic clickable source" in window._tk.text.inserted
    assert "Synthetic clickable source" in window._source_card_text(source_id)
    assert "partially_verified" in window._source_card_text(source_id)


def test_gui_capture_gap_and_markdown_export_preserve_citations(tmp_path):
    database = tmp_path / "capture.db"
    connection = connect(database)
    try:
        from astrosolver.db.setup import initialize

        initialize(connection)
        source_id = connection.execute(
            "INSERT INTO sources (citation, url) VALUES (?, ?)",
            ("Synthetic citation", "https://example.invalid/source"),
        ).lastrowid
        connection.commit()
    finally:
        connection.close()

    reference = SourceReference(
        source_id=source_id,
        citation="Synthetic citation",
        doi=None,
        url="https://example.invalid/source",
        role="definition",
    )
    response = SimpleNamespace(
        knowledge=SimpleNamespace(
            concepts=(
                SimpleNamespace(sources=(reference,)),
            ),
            equations=(),
            objects=(),
            related_edges=(),
            reported_disagreements=(),
            derived_inferences=(),
            curated_claims=(),
        ),
        calculation=None,
    )
    window = object.__new__(gui._AstroSolverWindow)
    window._database = database
    window._last_question = "Why is this unsupported?"
    window._last_response = response
    window._last_markdown = f"An answer with [S{source_id}]."
    window._status = SimpleNamespace(set=lambda _message: None)
    window._capture_gap()
    output = tmp_path / "answer.md"
    window._export_markdown_to(output)

    assert CurationJournal(
        tmp_path / "capture.db.curation.jsonl"
    ).list_gaps()[0].query == "Why is this unsupported?"
    contents = output.read_text(encoding="utf-8")
    assert f"[S{source_id}]" in contents
    assert f"[S{source_id}]: https://example.invalid/source" in contents


def test_gui_feedback_is_saved_to_the_local_curation_journal(tmp_path):
    database = tmp_path / "feedback.db"
    connection = connect(database)
    try:
        from astrosolver.db.setup import initialize

        initialize(connection)
    finally:
        connection.close()

    class Status:
        value = ""

        def set(self, value):
            self.value = value

    window = object.__new__(gui._AstroSolverWindow)
    window._database = database
    window._last_question = "Explain stellar parallax."
    window._last_response = SimpleNamespace(
        knowledge=SimpleNamespace(
            parsed_question=SimpleNamespace(
                concept_matches=(
                    SimpleNamespace(name="Stellar parallax"),
                ),
                object_matches=(),
                equation_matches=(),
            )
        )
    )
    window._status = Status()

    window._record_feedback(True)

    journal = CurationJournal(tmp_path / "feedback.db.curation.jsonl")
    assert journal.feedback_adjustment(
        "Explain stellar parallax.",
        "concept",
        "Stellar parallax",
    ) == 1.0
    assert "Recorded local relevance feedback" in window._status.value
