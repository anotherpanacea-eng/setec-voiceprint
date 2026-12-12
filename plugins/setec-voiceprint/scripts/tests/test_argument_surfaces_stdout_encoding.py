"""`setec run` captures a stdout surface's envelope with the locale encoding
(cp1252 on native Windows). The two argument surfaces promoted to consumer
surfaces in the R1 bundle must still emit a parseable envelope when stdout
cannot encode non-ASCII text, including when the document itself is
non-ASCII."""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import capabilities  # type: ignore
import setec_run  # type: ignore

SCRIPTS = Path(__file__).resolve().parent.parent

_PARA = (
    "The city “must” act now — rents rose sharply because the data "
    "shows costs climbing, and the study found that housing policy therefore "
    "matters; perhaps the evidence suggests more, but it certainly proves this."
)


def _doc(tmp_path: Path, name: str) -> Path:
    path = tmp_path / name
    # A per-file sentence keeps pool documents distinct (duplicates are dropped).
    tail = f"This piece, {name}, concludes that the council élite should listen."
    path.write_text("\n\n".join([_PARA] * 3 + [tail]) + "\n", encoding="utf-8")
    return path


def _run(argv: list[str]) -> dict:
    env = dict(os.environ, PYTHONIOENCODING="ascii")
    env.pop("PYTHONUTF8", None)
    proc = subprocess.run(
        [sys.executable, *argv, "--judge", "mock", "--json"],
        capture_output=True,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    return json.loads(proc.stdout.decode("ascii"))


def test_certainty_calibration_stdout_survives_an_ascii_console(tmp_path):
    env = _run([str(SCRIPTS / "argument_certainty_calibration.py"), str(_doc(tmp_path, "t.txt"))])
    assert env["schema_version"] == "1.0"


def test_cross_doc_consistency_stdout_survives_an_ascii_console(tmp_path):
    pool = tmp_path / "pool"
    pool.mkdir()
    _doc(pool, "a.txt")
    _doc(pool, "b.txt")
    env = _run([
        str(SCRIPTS / "cross_doc_argument_consistency.py"),
        "--focal", str(_doc(tmp_path, "focal.txt")),
        "--reference-dir", str(pool),
    ])
    assert env["schema_version"] == "1.0"


def _dispatch(surface: str, args: list[str]) -> tuple[int, dict]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = setec_run.dispatch(
            surface, args, manifest=capabilities.load_manifest(), observed_version="1.134.0",
        )
    return rc, json.loads(buf.getvalue())


def test_setec_run_dispatches_both_argument_surfaces_at_their_floor(tmp_path):
    rc, env = _dispatch(
        "argument_certainty_calibration", [str(_doc(tmp_path, "t.txt")), "--judge", "mock"],
    )
    assert rc == 0 and env["available"] is True

    pool = tmp_path / "pool"
    pool.mkdir()
    _doc(pool, "a.txt")
    _doc(pool, "b.txt")
    rc, env = _dispatch(
        "cross_doc_argument_consistency",
        ["--focal", str(_doc(tmp_path, "focal.txt")), "--reference-dir", str(pool), "--judge", "mock"],
    )
    assert rc == 0 and env["available"] is True
