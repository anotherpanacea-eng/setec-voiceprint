"""CB-13: the shared hermetic check and the voice_fingerprint (LuAR) route.

Spec: specs/svp-hermetic-construction-sites.md (S1, acceptance checks 1 and 2).

Under ``setec_hermetic_backend=stub`` the style-encoder path must refuse before it
imports a model library, reuses a cached model or reads weights, and must not put
anything in place of the encoder's output. With the mode off nothing changes.

The subprocess cases run the real launchers from a foreign cwd with ``PYTHONPATH``
pointing at poison packages (``torch``, ``transformers``, ``sentence_transformers``).
Importing a poison package writes a marker file and raises ``ImportError``, so a
site that swallows the error is still caught. A positive control proves the poison
shadows any real install in the same environment, and the mode-off rows prove the
launchers still reach the import, so the mode-on rows are not passing vacuously.
All text is synthetic. No model is loaded.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

import voice_fingerprint as vf  # type: ignore
from setec.core import hermetic

SCRIPTS = Path(__file__).resolve().parents[1]
MODE = hermetic.MODE_ENV
POISONED = ("torch", "transformers", "sentence_transformers")
ENCODER_CLASSES = (
    vf._LUAREncoder,
    vf._WegmannEncoder,
    vf._StyleDistanceEncoder,
    vf._MUAREncoder,
    vf._STAREncoder,
)
_NOUNS = ("gull ferry ledger harbor bell lighthouse keeper fog pear wall island "
          "morning").split()


def _synthetic_doc(seed: int) -> str:
    """Invented filler prose, long enough (about 580 words) to clear the surfaces'
    word floors, so the parser-free paths compute for real."""
    import random

    def para(k: int) -> str:
        r = random.Random(seed * 100 + k)
        return " ".join(
            f"The {r.choice(_NOUNS)} near the {r.choice(_NOUNS)} was "
            f"{r.choice(['quiet', 'late', 'grey', 'small', 'early'])} again."
            for _ in range(12))

    return "\n\n".join(para(k) for k in range(6)) + "\n"


# ---------- the predicate ----------------------------------------------------


@pytest.mark.parametrize("value, expected", [
    (None, False), ("", False), ("off", False), ("STUB", False), ("stub ", False),
    ("stub", True),
])
def test_stub_active_is_exact_and_read_at_call_time(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv(MODE, raising=False)
    else:
        monkeypatch.setenv(MODE, value)
    assert hermetic.stub_active() is expected
    monkeypatch.setenv(MODE, "stub" if not expected else "off")
    assert hermetic.stub_active() is (not expected)


# ---------- in-process: refusal before import and before the cache -----------


class _PoisonModule(types.ModuleType):
    def __getattr__(self, name):
        raise AssertionError(f"tripwire: {self.__name__}.{name} touched")


@pytest.fixture
def poisoned_modules(monkeypatch):
    for name in POISONED:
        monkeypatch.setitem(sys.modules, name, _PoisonModule(name))


@pytest.mark.parametrize("alias", ["luar", "wegmann", "styledistance", "muar", "star",
                                   "some-org/any-checkpoint"])
def test_load_encoder_refuses_before_any_import(monkeypatch, poisoned_modules, alias):
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(vf.VoiceFingerprintError, match=f"^{MODE}=stub: .*style encoder"):
        vf._load_encoder(alias)


@pytest.mark.parametrize("cls", ENCODER_CLASSES, ids=lambda c: c.__name__)
@pytest.mark.parametrize("cached", [False, True])
def test_encoder_built_before_the_mode_refuses_at_encode(monkeypatch, poisoned_modules,
                                                         cls, cached):
    """An encoder constructed with the mode off, then used after the mode is set,
    refuses at its lazy load: before the import and before a cached model."""
    monkeypatch.delenv(MODE, raising=False)
    encoder = cls("synthetic/encoder-id")
    sentinel = object()
    if cached:
        encoder._model = sentinel
    monkeypatch.setenv(MODE, "stub")
    with pytest.raises(vf.VoiceFingerprintError, match=f"^{MODE}=stub"):
        encoder.encode(["a synthetic sentence"])
    assert encoder._model is (sentinel if cached else None)


@pytest.mark.parametrize("cls", ENCODER_CLASSES, ids=lambda c: c.__name__)
def test_encoder_mode_off_still_reaches_the_model_import(monkeypatch, poisoned_modules, cls):
    monkeypatch.delenv(MODE, raising=False)
    with pytest.raises(AssertionError, match="tripwire"):
        cls("synthetic/encoder-id")._load()


@pytest.mark.parametrize("cls", ENCODER_CLASSES, ids=lambda c: c.__name__)
def test_encoder_mode_off_reuses_its_cached_model(monkeypatch, poisoned_modules, cls):
    monkeypatch.delenv(MODE, raising=False)
    encoder = cls("synthetic/encoder-id")
    sentinel = object()
    encoder._model = sentinel
    encoder._load()
    assert encoder._model is sentinel


# ---------- subprocess: real launchers against poison packages ---------------


_POISON_INIT = '''\
import os
_d = os.environ.get("CB13_POISON_MARKERS")
if _d:
    with open(os.path.join(_d, __name__), "w", encoding="utf-8") as _f:
        _f.write(__name__)
raise ImportError("poison: " + __name__ + " imported under the CB-13 harness")
'''


@pytest.fixture
def harness(tmp_path):
    poison = tmp_path / "poison"
    markers = tmp_path / "markers"
    work = tmp_path / "work"
    for d in (poison, markers, work):
        d.mkdir()
    for name in POISONED:
        pkg = poison / name
        pkg.mkdir()
        (pkg / "__init__.py").write_text(_POISON_INIT, encoding="utf-8")
    (work / "target.txt").write_text(_synthetic_doc(1), encoding="utf-8")
    (work / "comparison.txt").write_text(_synthetic_doc(2), encoding="utf-8")
    base = work / "baseline"
    base.mkdir()
    (base / "b1.txt").write_text(_synthetic_doc(3), encoding="utf-8")
    (base / "b2.txt").write_text(_synthetic_doc(4), encoding="utf-8")

    def run(script: str, *args: str, mode: str | None) -> subprocess.CompletedProcess:
        for m in markers.iterdir():
            m.unlink()
        # Windows upper-cases environment keys, so match the mode key case-insensitively.
        env = {k: v for k, v in os.environ.items() if k.upper() != MODE.upper()}
        if mode is not None:
            env[MODE] = mode
        env["PYTHONPATH"] = str(poison)
        env["CB13_POISON_MARKERS"] = str(markers)
        env["PYTHONIOENCODING"] = "utf-8"
        cmd = [sys.executable, script] if script == "-c" else [sys.executable, str(SCRIPTS / script)]
        return subprocess.run([*cmd, *args], cwd=work, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=180)

    run.markers = lambda: sorted(p.name for p in markers.iterdir())
    run.work = work
    return run


def test_poison_harness_positive_control(harness):
    """The poison shadows any installed copy, so an empty marker dir means 'not imported'."""
    for name in POISONED:
        proc = harness("-c", f"import {name}", mode="stub")
        assert proc.returncode != 0
        assert "poison:" in proc.stderr
        assert harness.markers() == [name]


@pytest.mark.parametrize("model", ["luar", "wegmann", "styledistance", "muar", "star"])
def test_voice_fingerprint_direct_launch_refuses_without_import(harness, model):
    proc = harness("voice_fingerprint.py", "target.txt", "--model", model, mode="stub")
    assert proc.returncode == 3, proc.stderr
    assert f"{MODE}=stub" in proc.stderr
    assert "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert harness.markers() == []


def test_voice_fingerprint_two_corpus_refuses_without_import(harness):
    proc = harness("voice_fingerprint.py", "target.txt", "--baseline-dir", "baseline",
                   mode="stub")
    assert proc.returncode == 3, proc.stderr
    assert f"{MODE}=stub" in proc.stderr
    assert harness.markers() == []


def test_voice_fingerprint_mode_off_still_reaches_the_import(harness):
    """Mode off: the existing transformers gate runs (the marker is written) and the
    existing install hint is the error, unchanged."""
    proc = harness("voice_fingerprint.py", "target.txt", mode=None)
    assert proc.returncode == 3, proc.stderr
    assert "transformers" in harness.markers()
    assert MODE not in proc.stderr
    assert vf._TRANSFORMERS_INSTALL_HINT.strip() in proc.stderr


PAIR_LAUNCHERS = ("cosine_explanation.py", "embedding_attribution.py")


def _pair(harness, launcher, mode):
    proc = harness(launcher, "target.txt", "--comparison", "comparison.txt", "--json",
                   mode=mode)
    return proc, json.loads(proc.stdout)


def _reason(env: dict) -> str:
    return json.dumps(env.get("error") or env, sort_keys=True)


@pytest.mark.parametrize("launcher", PAIR_LAUNCHERS)
def test_pair_launcher_reports_missing_dependency_without_import(harness, launcher):
    proc, env = _pair(harness, launcher, "stub")
    assert "missing_dependency" in json.dumps(env), env
    assert f"{MODE}=stub" in _reason(env)
    assert harness.markers() == []


@pytest.mark.parametrize("launcher", PAIR_LAUNCHERS)
def test_pair_launcher_mode_off_still_reaches_the_import(harness, launcher):
    proc, env = _pair(harness, launcher, None)
    assert "missing_dependency" in json.dumps(env), env
    assert MODE not in _reason(env)
    assert "transformers" in harness.markers()


def _crosslingual(harness, mode):
    proc = harness("crosslingual_voice_distance.py", "target.txt", "--baseline-dir",
                   "baseline", "--lang", "en", "--encoder", "muar", "--json", mode=mode)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _encoder_block(env: dict) -> dict:
    found = []

    def walk(node):
        if isinstance(node, dict):
            if "encoder_id" in node and "available" in node:
                found.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(env)
    assert env["available"] is True, env      # the parser-free distance itself ran
    assert len(found) == 1, env
    return found[0]


def test_crosslingual_encoder_block_unavailable_without_import(harness):
    env = _crosslingual(harness, "stub")
    block = _encoder_block(env)
    assert block["available"] is False
    assert f"{MODE}=stub" in block["note"]
    assert harness.markers() == []


def test_crosslingual_mode_on_matches_an_absent_encoder_tier(harness):
    """Apart from the note, the mode-on envelope equals the mode-off run on a machine
    whose encoder tier is absent (the poison makes transformers unimportable). The
    parser-free distance is computed for real in both and is identical."""
    on = _crosslingual(harness, "stub")
    off = _crosslingual(harness, None)
    assert "transformers" in harness.markers()
    note_on = _encoder_block(on).pop("note")
    note_off = _encoder_block(off).pop("note")
    assert MODE in note_on and MODE not in note_off

    def scrub(node):
        # run timestamps and durations differ between two runs; nothing else may
        if isinstance(node, dict):
            return {k: scrub(v) for k, v in node.items()
                    if not any(t in k for t in ("timestamp", "generated_at", "elapsed",
                                                "duration", "runtime"))}
        if isinstance(node, list):
            return [scrub(v) for v in node]
        return node

    assert scrub(on) == scrub(off)


@pytest.mark.parametrize("launcher", ["semantic_trajectory_audit.py", "surprisal_audit.py"])
def test_already_covered_launchers_import_no_model_library(harness, launcher):
    """Spec unit 1: the poison harness also pins the two launchers CB-6 already
    routes (their refusal text is pinned in test_hermetic_backends.py)."""
    proc = harness(launcher, "target.txt", "--json", mode="stub")
    assert proc.returncode == 3, proc.stderr
    assert f"{MODE}=stub" in proc.stderr
    assert harness.markers() == []
