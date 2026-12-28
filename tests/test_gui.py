from contextlib import closing
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from astrosolver import gui
from astrosolver.cli import main
from astrosolver.db.setup import connect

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

    class Button:
        def configure(self, **_kwargs):
            pass

    class Status:
        def set(self, value):
            self.value = value

    window = object.__new__(gui._AstroSolverWindow)
    window._question = Question()
    window._ask_button = Button()
    window._status = Status()
    window._root = SimpleNamespace(update_idletasks=lambda: None)
    window._database = ":memory:"
    window._show_answer = lambda text: setattr(window, "shown_answer", text)

    response = SimpleNamespace(
        status="fact_lookup",
        fact_lookup_answer="The answer is in the database.",
        clarification_prompt=None,
        calculation=None,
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
