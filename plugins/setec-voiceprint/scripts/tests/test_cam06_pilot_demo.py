"""The CAM-06 synthetic demonstration runs from one command, without site-packages."""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys

_DEMO = Path(__file__).resolve().parents[4] / "tools" / "cam06_pilot_demo.py"


def test_demonstration_command_holds_every_case_and_repeats(tmp_path):
    outputs = []
    for name in ("one", "two"):
        out = tmp_path / name
        out.mkdir()
        done = subprocess.run([sys.executable, "-S", str(_DEMO), "--out", str(out)], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, done.stdout + done.stderr
        outputs.append({path.name: path.read_bytes() for path in out.iterdir()})
    assert outputs[0] == outputs[1] and len(outputs[0]) == 3
