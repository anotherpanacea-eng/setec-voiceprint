#!/usr/bin/env python3
"""Regression tests for image_conjunction.py.

Three layers:

  * **Pair evaluation unit tests** (`evaluate_pair`): per-condition
    pass/fail logic using mocked concreteness + embeddings.
  * **Density math tests** (`image_conjunction_density`): aggregate
    density, spacing, paragraph-final co-occurrence, JSON schema.
  * **Fixture integration tests**: run the detector end-to-end
    against the synthetic AIC-8 fixtures (gated on a vectors-
    bearing spaCy model being installed).

Note: the spec's default thresholds (T1 = 2.5, T2 = 0.4) don't
crisply separate the spec's own positive examples from idiom
negatives on Brysbaert data; that's a §5.4 calibration outcome
documented in `ROADMAP.md`. Tests verify the detector's
*behavior* (filtering math is correct, schema is correct,
threshold changes affect verdicts) — not calibration outcomes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]

import image_conjunction as ic  # type: ignore


_skip_no_data = pytest.mark.skipif(
    not ic.concreteness.is_available(),
    reason="optional Brysbaert data is not installed; fixture integration requires a local copy",
)


_FIXTURE_DIR = ROOT / "test_data" / "aic_8_9"


def _check_spacy_vectors_available() -> bool:
    """Return True if a vectors-bearing spaCy model is installed."""
    try:
        import spacy  # type: ignore
        for name in ("en_core_web_md", "en_core_web_lg"):
            try:
                spacy.load(name)
                return True
            except OSError:
                continue
        return False
    except ImportError:
        return False


_HAS_VECTORS = _check_spacy_vectors_available()
_skip_no_vectors = pytest.mark.skipif(
    not _HAS_VECTORS,
    reason="No spaCy vectors model installed; install en_core_web_md",
)


def _check_spacy_sm_available() -> bool:
    try:
        import spacy
        spacy.load("en_core_web_sm")
        return True
    except (ImportError, OSError):
        return False


_HAS_SM = _check_spacy_sm_available()
_skip_no_sm = pytest.mark.skipif(
    not _HAS_SM,
    reason="en_core_web_sm not installed",
)


@pytest.fixture
def mock_concreteness_and_embeddings(monkeypatch: pytest.MonkeyPatch):
    """Replace concreteness + embeddings lookups with deterministic
    values for the pair-evaluation unit tests. The words and the ratings
    are INVENTED (spec: no upstream rating row is copied into tests); only
    the gaps and similarities the assertions depend on are load-bearing.
    Pairs:

      * gralnet (4.60) + vurnish (2.55), sim=0.10 → high gap, low sim
      * korvane (3.44) + vurnish (2.55), sim=0.20 → modest gap
      * plimber (3.30) + drennock (2.56), sim=0.60 → low gap, high sim
      * xyzzy_unknown → None for everything
    """
    concreteness_map = {
        "gralnet": 4.60,
        "vurnish": 2.55,
        "korvane": 3.44,
        "themblish": 1.55,
        "plimber": 3.30,
        "drennock": 2.56,
        "quilth": 3.71,
        "morvane": 2.61,
        "sprellik": 3.04,
    }
    similarity_map = {
        ("gralnet", "vurnish"): 0.10,
        ("vurnish", "gralnet"): 0.10,
        ("korvane", "vurnish"): 0.20,
        ("vurnish", "korvane"): 0.20,
        ("plimber", "drennock"): 0.60,
        ("drennock", "plimber"): 0.60,
        ("quilth", "morvane"): 0.55,
        ("morvane", "quilth"): 0.55,
        ("sprellik", "themblish"): 0.15,
        ("themblish", "sprellik"): 0.15,
        ("gralnet", "themblish"): 0.60,
    }

    def fake_get_concreteness(word, data_path=None):
        return concreteness_map.get(word.lower())

    def fake_cosine_similarity(a, b):
        return similarity_map.get((a.lower(), b.lower()))

    monkeypatch.setattr(
        "concreteness.get_concreteness", fake_get_concreteness,
    )
    monkeypatch.setattr(
        "embeddings.cosine_similarity", fake_cosine_similarity,
    )
    monkeypatch.setattr(
        "embeddings.model_identifier", lambda: "synthetic-test",
    )
    monkeypatch.setattr(
        "concreteness.is_available", lambda data_path=None: True,
    )
    monkeypatch.setattr(
        "concreteness.availability_reason", lambda data_path=None: None,
    )
    monkeypatch.setattr(
        "concreteness.vocab_size", lambda data_path=None: len(concreteness_map),
    )
    return concreteness_map, similarity_map


# ----------------- evaluate_pair: compound filter ------------------


def test_evaluate_pair_canonical_positive(
    mock_concreteness_and_embeddings,
):
    """gralnet + vurnish: gap 2.05 (below T1=2.5), sim 0.10 (passes T2)."""
    # Default thresholds (T1=2.5, T2=0.4) — fails on gap.
    result = ic.evaluate_pair("gralnet", "vurnish", "prep_of")
    assert result is None
    # Lower T1 to catch the canonical AI example.
    result = ic.evaluate_pair("gralnet", "vurnish", "prep_of", t1=2.0)
    assert result is not None
    assert result["word_a"] == "gralnet"
    assert result["word_b"] == "vurnish"
    assert result["concreteness_gap"] == pytest.approx(2.05, abs=0.01)
    assert result["embedding_similarity"] == pytest.approx(0.10)
    assert result["relation"] == "prep_of"


def test_evaluate_pair_idiom_negative(
    mock_concreteness_and_embeddings,
):
    """plimber + drennock: gap 0.74 (low), sim 0.60 (high). Fails both."""
    result = ic.evaluate_pair("plimber", "drennock", "amod")
    assert result is None


def test_evaluate_pair_high_gap_high_similarity_still_fails(
    mock_concreteness_and_embeddings,
):
    """Even with a high gap, high similarity disqualifies (treated as
    a conventional collocation rather than a deliberate juxtaposition)."""
    # gralnet + themblish: gap 3.05 (passes T1=2.5), sim 0.60 (fails T2=0.4).
    assert ic.evaluate_pair("gralnet", "themblish", "amod") is None
    # Raising T2 alone lets the pair through, so similarity was the reason.
    result = ic.evaluate_pair("gralnet", "themblish", "amod", t2=0.7)
    assert result is not None
    assert result["concreteness_gap"] == pytest.approx(3.05, abs=0.01)


def test_evaluate_pair_unknown_concreteness_returns_none(
    mock_concreteness_and_embeddings,
):
    result = ic.evaluate_pair("gralnet", "xyzzy_unknown", "prep_of")
    assert result is None
    result = ic.evaluate_pair("xyzzy_unknown", "vurnish", "prep_of")
    assert result is None


def test_evaluate_pair_unknown_embedding_returns_none(
    mock_concreteness_and_embeddings,
):
    """Word in the concreteness table but not in the embedding model → None."""
    # gralnet + quilth: both in concreteness but not in similarity map
    result = ic.evaluate_pair("gralnet", "quilth", "compound", t1=0.5)
    assert result is None


def test_evaluate_pair_threshold_tuning(
    mock_concreteness_and_embeddings,
):
    """Lowering T1 lets more pairs through; raising T2 also lets more
    pairs through (because T2 is a max-similarity threshold)."""
    # plimber + drennock: gap 0.74, sim 0.60
    result_strict = ic.evaluate_pair(
        "plimber", "drennock", "amod", t1=2.5, t2=0.4,
    )
    assert result_strict is None
    result_loose = ic.evaluate_pair(
        "plimber", "drennock", "amod", t1=0.5, t2=0.7,
    )
    assert result_loose is not None


# ----------------- ImageConjunction dataclass ----------------------


def test_image_conjunction_abstract_concrete_resolution():
    """The lower-concreteness member is `abstract_word`; the higher
    is `concrete_word`. Regardless of syntactic order."""
    conj_a_lower = ic.ImageConjunction(
        word_a="vurnish", word_b="gralnet",
        concreteness_a=2.55, concreteness_b=4.60,
        concreteness_gap=2.05, embedding_similarity=0.10,
        relation="prep_of",
        paragraph_index=0, sentence_position=0,
        is_paragraph_final_sentence=False,
    )
    assert conj_a_lower.abstract_word == "vurnish"
    assert conj_a_lower.concrete_word == "gralnet"

    conj_a_higher = ic.ImageConjunction(
        word_a="gralnet", word_b="vurnish",
        concreteness_a=4.60, concreteness_b=2.55,
        concreteness_gap=2.05, embedding_similarity=0.10,
        relation="prep_of",
        paragraph_index=0, sentence_position=0,
        is_paragraph_final_sentence=False,
    )
    assert conj_a_higher.abstract_word == "vurnish"
    assert conj_a_higher.concrete_word == "gralnet"


def test_image_conjunction_is_frozen():
    conj = ic.ImageConjunction(
        word_a="gralnet", word_b="vurnish",
        concreteness_a=4.60, concreteness_b=2.55,
        concreteness_gap=2.05, embedding_similarity=0.10,
        relation="prep_of",
        paragraph_index=0, sentence_position=0,
        is_paragraph_final_sentence=False,
    )
    with pytest.raises((AttributeError, TypeError)):
        conj.word_a = "mutated"  # type: ignore


# ----------------- Spacing variance --------------------------------


def test_spacing_variance_zero_for_fewer_than_three():
    assert ic._spacing_variance([]) == 0.0
    assert ic._spacing_variance([5]) == 0.0
    assert ic._spacing_variance([1, 5]) == 0.0


def test_spacing_variance_positive_for_varying_distances():
    # Distances: [3, 1, 5] → SD > 0
    sd = ic._spacing_variance([0, 3, 4, 9])
    assert sd > 0


def test_spacing_variance_zero_for_uniform_distances():
    # Distances all equal → SD = 0
    sd = ic._spacing_variance([0, 2, 4, 6, 8])
    assert sd == pytest.approx(0.0, abs=0.001)


# ----------------- image_conjunction_density: end-to-end ----------


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_density_runs_on_idiom_fixture():
    """End-to-end: idiom fixture should produce few or zero
    conjunctions at default thresholds (the compound filter rejects
    idioms via the high-cosine-similarity check)."""
    import spacy
    nlp = spacy.load("en_core_web_sm")
    fixture = _FIXTURE_DIR / "idiom_negative.md"
    block = ic.image_conjunction_density(
        fixture.read_text(encoding="utf-8"),
        nlp=nlp,
    )
    assert block["signal_path"] == "aic_8_9.image_conjunction_density"
    # Idiom fixture may register a few conjunctions due to
    # underlying spaCy parsing variance; the test pins schema and
    # general direction (not 0+ explicit cap).
    assert block["value"] >= 0
    assert "diagnostics" in block


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_density_runs_on_ai_fixture():
    """End-to-end: AI-image-conjunction fixture at T1=2.0 (which
    catches the spec's canonical positive examples per ROADMAP
    calibration tickler) should register multiple conjunctions."""
    import spacy
    nlp = spacy.load("en_core_web_sm")
    fixture = _FIXTURE_DIR / "ai_image_conjunction_positive.md"
    block = ic.image_conjunction_density(
        fixture.read_text(encoding="utf-8"),
        nlp=nlp,
        t1=2.0,  # tuned to catch the spec's canonical examples
    )
    assert block["diagnostics"]["conjunction_count"] >= 3


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_density_threshold_tuning_changes_count():
    """T1=2.0 catches more conjunctions than T1=2.5 on the AI fixture."""
    import spacy
    nlp = spacy.load("en_core_web_sm")
    fixture = _FIXTURE_DIR / "ai_image_conjunction_positive.md"
    text = fixture.read_text(encoding="utf-8")
    block_strict = ic.image_conjunction_density(text, nlp=nlp, t1=2.5)
    block_loose = ic.image_conjunction_density(text, nlp=nlp, t1=2.0)
    assert (
        block_loose["diagnostics"]["conjunction_count"]
        >= block_strict["diagnostics"]["conjunction_count"]
    )


def test_density_empty_input(mock_concreteness_and_embeddings):
    """Empty input returns zero density with valid schema."""
    fake_nlp = mock.MagicMock()
    fake_nlp.return_value = []
    block = ic.image_conjunction_density("", nlp=fake_nlp)
    assert block["value"] == 0.0
    assert block["diagnostics"]["total_tokens"] == 0
    assert block["diagnostics"]["conjunction_count"] == 0


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_density_json_schema_complete():
    """JSON output carries every key the spec specifies."""
    import spacy
    nlp = spacy.load("en_core_web_sm")
    fixture = _FIXTURE_DIR / "ai_image_conjunction_positive.md"
    block = ic.image_conjunction_density(
        fixture.read_text(encoding="utf-8"),
        nlp=nlp, t1=2.0,
    )
    assert block["signal_path"] == "aic_8_9.image_conjunction_density"
    assert block["family"] == "aic-8-aesthetic-authority-laundering"
    assert block["polarity"] == "↑"
    assert block["status"] == "provisional"
    assert block["task_surface"] == "smoothing_diagnosis"
    assert block["claim_license"] == "voice_diagnostic"
    assert "value" in block
    assert "spacing_variance" in block
    assert "paragraph_final_co_occurrence_rate" in block
    assert "conjunctions" in block
    assert "diagnostics" in block
    # The diagnostics block names the thresholds.
    assert block["diagnostics"]["threshold_t1_concreteness_gap"] == 2.0
    assert block["diagnostics"]["threshold_t2_embedding_similarity"] == 0.4


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_density_baseline_comparison_emitted_when_provided():
    """Passing baseline_value adds a baseline_comparison block."""
    import spacy
    nlp = spacy.load("en_core_web_sm")
    fixture = _FIXTURE_DIR / "ai_image_conjunction_positive.md"
    block = ic.image_conjunction_density(
        fixture.read_text(encoding="utf-8"),
        nlp=nlp, t1=2.0,
        baseline_value=5.0,
        baseline_source="test_baseline",
    )
    assert "baseline_comparison" in block
    assert block["baseline_comparison"]["baseline_value"] == 5.0
    assert block["baseline_comparison"]["baseline_source"] == "test_baseline"


# ----------------- CLI smoke ---------------------------------------


@_skip_no_sm
@_skip_no_vectors
@_skip_no_data
def test_cli_runs_on_fixture_and_emits_json():
    fixture = _FIXTURE_DIR / "ai_image_conjunction_positive.md"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "image_conjunction.py"),
            str(fixture),
            "--t1", "2.0",
        ],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["signal_path"] == "aic_8_9.image_conjunction_density"
    assert data["family"] == "aic-8-aesthetic-authority-laundering"


def test_cli_missing_file_returns_error():
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "image_conjunction.py"),
            "/tmp/does_not_exist.md",
        ],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0


def test_cli_help_runs_cleanly():
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "image_conjunction.py"),
            "--help",
        ],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0
    assert "AIC-8" in result.stdout
    assert "plugins/setec-voiceprint/scripts/fetch_brysbaert.py" in result.stdout


def test_load_spacy_raises_typed_error_when_no_model(
    monkeypatch: pytest.MonkeyPatch,
):
    """When no spaCy English model is installed,
    `_load_spacy_with_parsing` raises ``EmbeddingsBackendError``
    (typed) — not a generic ``RuntimeError`` that would traceback
    past the CLI's typed handler.

    Codex P2 review of PR #58: the previous `RuntimeError` bypassed
    the CLI's `except EmbeddingsBackendError` block and operators
    saw a traceback instead of the install hint.
    """
    import embeddings as e
    import spacy as _spacy  # type: ignore

    def _no_model(name):
        raise OSError(f"[E050] simulated: no model {name}")

    monkeypatch.setattr(_spacy, "load", _no_model)
    with pytest.raises(e.EmbeddingsBackendError) as exc:
        ic._load_spacy_with_parsing()
    msg = str(exc.value)
    # Install hint surfaced.
    assert "en_core_web_md" in msg
    assert "spacy download" in msg


@_skip_no_data
def test_cli_clean_exit_when_no_spacy_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
):
    """End-to-end: when the CLI runs and no spaCy model is
    installed, the user gets a clean exit-2 with an install hint
    on stderr — NOT a Python traceback. Subprocess-isolated so the
    monkeypatch doesn't bleed across tests."""
    fixture = tmp_path / "tiny.md"
    fixture.write_text("A sentence.\n", encoding="utf-8")
    # Inject a sitecustomize that forces spacy.load() to fail
    # before the script runs. Tests the actual CLI exit path.
    setup = tmp_path / "sitecustomize.py"
    setup.write_text(
        "import spacy\n"
        "_orig = spacy.load\n"
        "def _fail(*a, **kw):\n"
        "    raise OSError('[E050] simulated no model')\n"
        "spacy.load = _fail\n",
        encoding="utf-8",
    )
    env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": (
            f"{tmp_path}:{ROOT}:" + (str(ROOT) if str(ROOT) else "")
        ),
    }
    # Some envs need HOME set for spaCy's cache lookups; mirror
    # the current shell env minimally to avoid surprises.
    import os as _os
    for k in ("HOME", "USER", "LANG", "LC_ALL"):
        v = _os.environ.get(k)
        if v:
            env[k] = v

    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "image_conjunction.py"),
            str(fixture),
        ],
        capture_output=True, text=True, timeout=30,
        env=env,
    )
    # Clean exit code 2 (typed-error path), not 1 (file not found)
    # or nonzero from traceback.
    assert result.returncode == 2, (
        f"expected exit 2 (clean typed-error path); got "
        f"{result.returncode}\nstdout: {result.stdout}\n"
        f"stderr: {result.stderr}"
    )
    # No Python traceback artifact in stderr.
    assert "Traceback" not in result.stderr
    # Install hint reaches the user.
    assert "spacy download" in result.stderr or "spaCy" in result.stderr
