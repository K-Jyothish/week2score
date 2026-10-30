"""A fresh process must create every table on startup (regression: tables were
created before the models were imported, so a new deployment had an empty database)."""
import os
import subprocess
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_fresh_process_creates_tables(tmp_path):
    db_path = tmp_path / "fresh.db"
    code = textwrap.dedent(f"""
        import os, sys, sqlite3
        os.environ["DATABASE_URL"] = "sqlite:///{db_path}"
        sys.path.insert(0, {ROOT!r})
        from app import create_app
        create_app()
        names = {{r[0] for r in sqlite3.connect({str(db_path)!r}).execute("select name from sqlite_master")}}
        assert {{"upload_sessions", "questions", "options", "quiz_sessions", "quiz_items", "assets"}} <= names, names
        print("ok")
    """)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(tmp_path))
    assert out.returncode == 0 and "ok" in out.stdout, out.stderr
