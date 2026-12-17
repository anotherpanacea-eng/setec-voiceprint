"""Offline contract and analytical checks for Spec 84. No weights are loaded."""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys

import pytest

from setec.contract.output_schema import OutputValidityError, validate_results_bounds
from setec.paths import scripts_dir
from setec.surfaces import lapd_audit as lapd


def logs(*probabilities):
    return list(map(math.log, probabilities))


BASE = logs(.5, .25, .25)
ALIGNED = logs(.25, .5, .25)


def test_exact_lapd_math_hand_computed():
    # In units of log(2)^2, each row has imprints -2, 1, 0 with masses
    # 1/2, 1/4, 1/4 (permuted in row two). E = -3/4, Var = 9/4 - 9/16.
    l = math.log(2)
    r = lapd.lapd_from_distributions(
        [ALIGNED, logs(.5, .25, .25)], [BASE, logs(.25, .25, .5)], [0, 1],
    )
    expected = {
        "rai_sum_nats": -l, "rai_mean_nats": -l / 2,
        "weighted_imprint_sum": -2 * l**2, "expected_weighted_imprint": -1.5 * l**2,
        "weighted_imprint_variance": 27 / 8 * l**4,
        "weighted_imprint_sd": math.sqrt(27 / 8) * l**2,
        "lapd_score": -.5 / math.sqrt(27 / 8),
        "aligned_mean_self_information_nats": 2 * l,
        "base_mean_self_information_nats": 1.5 * l,
    }
    for key, value in expected.items():
        assert r[key] == pytest.approx(value, abs=1e-12)
    total = sum(p["standardized_contribution"] for p in r["per_position"])
    assert total == pytest.approx(r["lapd_score"], abs=1e-12)


def test_positive_lapd_can_cooccur_with_negative_rai():
    r = lapd.lapd_from_distributions([logs(.4, .59, .01)], [logs(.5, .4, .1)], [0])
    assert r["rai_sum_nats"] < 0 < r["lapd_score"]


def test_identical_aligned_and_base_yields_zero_rai_and_none_lapd():
    r = lapd.lapd_from_distributions([BASE], [BASE], [0])
    assert r["rai_sum_nats"] == r["weighted_imprint_variance"] == 0
    assert r["lapd_score"] is r["per_position"][0]["standardized_contribution"] is None
    assert {"reference_variance_near_zero", "aligned_equals_base"} <= set(r["caveats"])


def test_near_zero_nonidentical_variance_yields_none_lapd():
    r = lapd.lapd_from_distributions([logs(.5000001, .4999999)], [logs(.5, .5)], [1])
    assert 0 < r["weighted_imprint_variance"] <= 1e-12
    assert r["lapd_score"] is None
    assert "reference_variance_near_zero" in r["caveats"]
    assert "aligned_equals_base" not in r["caveats"]


def test_aligned_favored_sequence_scores_higher_than_disfavored():
    def score(t):
        return lapd.lapd_from_distributions([ALIGNED] * 3, [BASE] * 3, [t] * 3)["lapd_score"]
    assert score(1) > 0 > score(0)


def test_self_information_weighting_scales_by_aligned_surprisal():
    # Both observed tokens double in probability, with different aligned NLLs.
    r = lapd.lapd_from_distributions([logs(.5, .25, .25)] * 2,
                                     [logs(.25, .125, .625)] * 2, [0, 1])
    a, b = r["per_position"]
    assert b["rai_nats"] == pytest.approx(a["rai_nats"])
    assert b["weighted_imprint"] == pytest.approx(2 * a["weighted_imprint"])


@pytest.mark.parametrize(("a", "b", "ids"), [
    ([], [], []), ([[]], [[]], [0]), ([BASE], [BASE, BASE], [0]),
    ([BASE], [BASE], [1, 2]), ([BASE], [logs(.5, .5)], [0]),
    ([BASE, [0]], [BASE, [0]], [0, 0]), ([[0, 0, 0]], [BASE], [0]),
    ([BASE], [[-3, -3, -3]], [1]), ([[None]], [[0]], [0]),
    *[([[0, x]], [logs(.5, .5)], [0]) for x in (math.nan, math.inf, -math.inf)],
    *[([BASE], [BASE], [x]) for x in (-1, 3, False, 1.0)],
])
def test_invalid_distribution_inputs_rejected(a, b, ids):
    with pytest.raises(ValueError):
        lapd.lapd_from_distributions(a, b, ids)


class Backend:
    """Record real window requests and model residency with no ML dependencies."""

    def __init__(self, model_id, ids, distribution, context=128, revision=None):
        self.model_id = model_id
        self.revision = revision
        self.ids = ids
        self.distribution = distribution
        self.context = context
        self.fingerprint = "a" * 64
        self.windows = []
        self.loaded = False

    def inspect_tokenizer_and_config(self):
        def tokenize(text, *, add_special_tokens, truncation):
            assert not add_special_tokens and not truncation
            return {"input_ids": self.ids}
        return {
            "tokenizer": tokenize,
            "tokenizer_identity": {"vocab_sha256": self.fingerprint},
            "max_position_embeddings": self.context,
        }

    def score_token_ids_window_log_probs(self, token_ids, *, start, end):
        assert token_ids == self.ids[:len(token_ids)]
        self.windows.append((start, end))
        self.loaded = True
        return [self.distribution] * (end - start - 1)

    def unload(self):
        self.loaded = False

    def identifier_block(self):
        return {"id": self.model_id, "revision": self.revision}


def pair(n):
    ids = [i % 3 for i in range(n)]
    return Backend("b", ids, BASE), Backend("a", ids, ALIGNED)


@pytest.mark.parametrize("n", [5, 7, 8, 9, 10, 13])
def test_overlapping_windows_score_every_position_once(n):
    b, a = pair(n)
    b.context, a.context = 7, 4
    r = lapd.audit("x", base=b, aligned=a, per_position=True)
    offsets = [i for start, end in b.windows for i in range(start + 1, end)]
    assert a.windows == b.windows
    assert all(2 <= end - start <= 4 for start, end in b.windows)
    assert offsets == [p["position"] for p in r["per_position"]] == list(range(1, n))
    assert r["window_size_tokens"] == 4
    assert r["context_resets"] == len(b.windows) - 1 > 0
    assert r["n_positions_scored"] == r["n_tokens_evaluated"] - 1 == n - 1
    assert "chunk_context_reset" in r["caveats"]
    expected = lapd.lapd_from_distributions([ALIGNED] * (n - 1), [BASE] * (n - 1), b.ids[1:])
    assert r["per_position"] == expected["per_position"]


def run_pair(monkeypatch, tmp_path, capsys, b, a, *flags, success=False, text="Example prose."):
    target = tmp_path / "target.txt"
    target.write_text(text, encoding="utf-8")
    monkeypatch.delenv("setec_hermetic_backend", raising=False)
    def make(model_id, *, revision, **kwargs):
        obj = b if model_id == b.model_id else a
        assert obj.model_id == model_id
        obj.revision = revision
        return obj
    monkeypatch.setattr(lapd, "SurprisalBackend", make)
    rc = lapd.main([str(target), "--base", b.model_id, "--aligned", a.model_id,
                    "--json", *flags])
    assert rc == (0 if success else 3)
    envelope = json.loads(capsys.readouterr().out)
    assert envelope["available"] is success
    return envelope


@pytest.mark.parametrize("n", [0, 1])
def test_empty_and_single_token_refuse_text_too_short(monkeypatch, tmp_path, capsys, n):
    b, a = pair(n)
    env = run_pair(monkeypatch, tmp_path, capsys, b, a)
    assert env["reason_category"] == "text_too_short"
    assert not (a.windows or b.windows)


def test_whitespace_refuses_before_tokenizer_inspection(monkeypatch, tmp_path, capsys):
    b, a = pair(5)

    def unexpected_inspection(self):
        pytest.fail("Whitespace must refuse before inspecting either tokenizer")

    monkeypatch.setattr(Backend, "inspect_tokenizer_and_config", unexpected_inspection)
    env = run_pair(monkeypatch, tmp_path, capsys, b, a, text="   \n\t  ")
    assert env["reason_category"] == "text_too_short"
    assert not (a.windows or b.windows)


@pytest.mark.parametrize("ids", [None, (0, 1)])
def test_non_list_token_ids_refuse_before_scoring(monkeypatch, tmp_path, capsys, ids):
    b, a = pair(2)
    b.ids = a.ids = ids
    env = run_pair(monkeypatch, tmp_path, capsys, b, a)
    assert env["reason_category"] == "bad_input"
    assert not (a.windows or b.windows)


@pytest.mark.parametrize("positions", [1, 49, 50])
def test_position_floor_boundaries_1_49_50(positions):
    b, a = pair(positions + 1)
    r = lapd.audit("x", base=b, aligned=a)
    assert math.isfinite(r["lapd_score"])
    assert ("target_too_short_for_stable_estimate" in r["caveats"]) == (positions < 50)
    assert "per_position" not in r


def test_tokenizer_fingerprint_mismatch_refuses(monkeypatch, tmp_path, capsys):
    b, a = pair(5)
    a.fingerprint = "b" * 64
    assert run_pair(monkeypatch, tmp_path, capsys, b, a)["reason_category"] == "bad_input"
    assert not (a.windows or b.windows)


def test_missing_tokenizer_fingerprint_refuses(monkeypatch, tmp_path, capsys):
    b, a = pair(5)
    a.fingerprint = b.fingerprint = None
    assert run_pair(monkeypatch, tmp_path, capsys, b, a)["reason_category"] == "bad_input"
    assert not (a.windows or b.windows)


def test_token_id_sequence_mismatch_refuses(monkeypatch, tmp_path, capsys):
    b, a = pair(5)
    a.ids = a.ids[:-1] + [2]
    env = run_pair(monkeypatch, tmp_path, capsys, b, a, "--max-tokens", "2")
    assert env["reason_category"] == "bad_input"
    assert not (a.windows or b.windows)


def test_vocab_dimension_mismatch_refuses(monkeypatch, tmp_path, capsys):
    b, a = pair(5)
    a.distribution = logs(.5, .5)
    assert run_pair(monkeypatch, tmp_path, capsys, b, a)["reason_category"] == "bad_input"
    assert not (a.loaded or b.loaded)


def test_invalid_context_refuses_before_scoring(monkeypatch, tmp_path, capsys):
    b, a = pair(5)
    b.context = 1
    assert run_pair(monkeypatch, tmp_path, capsys, b, a)["reason_category"] == "bad_input"
    assert not (a.windows or b.windows)


@pytest.mark.parametrize(("error", "category"), [
    (IndexError("embedding index"), "bad_input"),
    (RuntimeError("device unavailable"), "missing_dependency"),
])
def test_inference_failure_refuses_and_releases_weights(monkeypatch, tmp_path, capsys, error, category):
    b, a = pair(5)

    def fail(*args, **kwargs):
        a.loaded = True
        raise error

    a.score_token_ids_window_log_probs = fail
    env = run_pair(monkeypatch, tmp_path, capsys, b, a, "--load-mode", "simultaneous")
    assert env["reason_category"] == category
    assert not (b.loaded or a.loaded)


def test_output_collision_preserves_input_and_reports(monkeypatch, tmp_path, capsys):
    target = tmp_path / "text"
    target.write_text("Original")
    alias = tmp_path / "alias"
    alias.hardlink_to(target)
    out = tmp_path / "report"
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    for paths in [["--out", str(alias)], ["--out", str(out), "--out-md", str(out)]]:
        assert lapd.main([str(target), "--json", *paths]) == 3
        assert json.loads(capsys.readouterr().out)["reason_category"] == "bad_input"
    with pytest.raises(SystemExit) as refused:
        lapd.main([str(target), "--out", f"{target}.lapd.md"])
    assert refused.value.code == 2 and "usage:" in capsys.readouterr().err
    assert target.read_text() == "Original" and not out.exists()


def test_looping_output_symlink_is_bad_input(monkeypatch, tmp_path, capsys):
    target = tmp_path / "target.txt"
    target.write_text("Example prose.")
    loop = tmp_path / "loop"
    try:
        loop.symlink_to(loop.name)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    assert lapd.main([str(target), "--out", str(loop), "--json"]) == 3
    output = capsys.readouterr().out
    env = json.loads(output)
    assert env["available"] is False and env["reason_category"] == "bad_input"
    assert output == json.dumps(env, indent=2, allow_nan=False) + "\n"


def bad_args(capsys, monkeypatch, flags):
    monkeypatch.setenv("setec_hermetic_backend", "stub")
    assert lapd.main(["target", *flags, "--json"]) == 3
    env = json.loads(capsys.readouterr().out)
    assert env["schema_version"] == "1.0" and env["available"] is False
    assert env["reason_category"] == "bad_input"


@pytest.mark.parametrize("cap", ["0", "1", "-5"])
def test_max_tokens_validation_0_1_negative(monkeypatch, capsys, cap):
    bad_args(capsys, monkeypatch, ["--max-tokens", cap])


@pytest.mark.parametrize("flags", [
    ["--aligned", "a"], ["--base", "b"], ["--pair", "olmo2_1b", "--base", "b"],
    ["--pair", "olmo2_1b", "--base", "b", "--aligned", "a"],
    ["--base", "olmo2_1b", "--aligned", "a"], ["--base", "b", "--aligned", "qwen25_1_5b"],
])
def test_pair_and_custom_override_validation(monkeypatch, capsys, flags):
    bad_args(capsys, monkeypatch, flags)


@pytest.mark.parametrize("flags", [
    ["--licenses", "foo"], ["--does-not-license", "foo"], ["--pair", "unknown"],
    ["--device"], ["--load-mode", "bad"], ["--max-tokens", "2.5"], ["--bad-flag"],
])
def test_argparse_error_under_json_emits_structured_envelope(monkeypatch, capsys, flags):
    bad_args(capsys, monkeypatch, flags)


def test_envelope_schema_and_immutable_claim_license(monkeypatch, tmp_path, capsys):
    b, a = pair(8)
    env = run_pair(monkeypatch, tmp_path, capsys, b, a, "--max-tokens", "5",
                   "--base-revision", "abc", "--aligned-revision", "def", success=True)
    assert env["schema_version"] == "1.0"
    assert env["task_surface"] == "lapd_alignment_discrepancy"
    r = env["results"]
    validate_results_bounds(r)
    assert r["base"]["identifier_block"]["revision"] == "abc"
    assert r["aligned"]["revision"] == "def"
    assert r["pair_lineage"] == "unverified_custom_pair" and r["pair_alias"] is None
    assert r["truncated"] and r["n_tokens_total"] == 8 and r["n_tokens_evaluated"] == 5
    assert r["window_size_tokens"] == 5 and r["context_resets"] == 0
    assert {"custom_model_pair_lineage_unverified", "target_truncated_to_max_tokens",
            "no_calibrated_thresholds_supplied"} <= set(r["caveats"])
    assert "reference standard deviations" in env["claim_license"]["licenses"]
    assert "positive LAPD score does not necessarily" in env["claim_license"]["does_not_license"]
    assert env["claim_license_rendered"] in lapd.render_markdown(env)
    assert not list(tmp_path.glob("*.lapd.*"))
    with pytest.raises(OutputValidityError):
        lapd.compose_envelope(target_path=None, target_words=1, results=r | {"lapd_score": math.nan})


@pytest.mark.parametrize(("alias", "base_id"), [
    ("smollm2_360m", "HuggingFaceTB/SmolLM2-360M"),
    ("qwen25_0_5b", "Qwen/Qwen2.5-0.5B"),
])
def test_lean_pair_local_files_only(monkeypatch, tmp_path, capsys, alias, base_id):
    monkeypatch.delenv("setec_hermetic_backend", raising=False)
    target = tmp_path / "draft.txt"
    target.write_text("Example prose.")
    loaded = []

    def make(model_id, *, local_files_only, **kwargs):
        loaded.append((model_id, local_files_only, kwargs["dtype"]))
        return Backend(model_id, [0, 1], BASE if model_id == base_id else ALIGNED)

    monkeypatch.setattr(lapd, "SurprisalBackend", make)
    assert lapd.main([str(target), "--pair", alias, "--local-files-only", "--json"]) == 0
    assert loaded == [(base_id, True, "fp32"), (base_id + "-Instruct", True, "fp32")]
    assert json.loads(capsys.readouterr().out)["results"]["pair_lineage"] == "curated_pair"


@pytest.mark.parametrize("alias", [None, "qwen25_1_5b", "smollm2_1_7b"])
def test_curated_pair_and_report_files(monkeypatch, tmp_path, capsys, alias):
    monkeypatch.delenv("setec_hermetic_backend", raising=False)
    target = tmp_path / "test.txt"
    target.write_text("Target")
    b, a = pair(4)
    b.model_id, a.model_id = lapd.LAPD_MODEL_PAIRS[alias or "olmo2_1b"]
    backends = {b.model_id: b, a.model_id: a}
    monkeypatch.setattr(lapd, "SurprisalBackend", lambda key, **kw: backends[key])
    args = [str(target), "--per-position"]
    if alias:
        args.extend(["--pair", alias])
    assert lapd.main(args) == 0
    env = json.loads((tmp_path / "test.txt.lapd.json").read_text())
    assert env["results"]["pair_alias"] == (alias or "olmo2_1b")
    assert env["results"]["pair_lineage"] == "curated_pair"
    assert len(env["results"]["per_position"]) == 3
    md = (tmp_path / "test.txt.lapd.md").read_text(encoding="utf-8")
    assert "LAPD score" in md
    capsys.readouterr()
    out, out_md = tmp_path / "out.json", tmp_path / "out.md"
    assert lapd.main([*args, "--json", "--out", str(out), "--out-md", str(out_md)]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out) == json.loads(out.read_text()) == env
    assert out_md.read_text(encoding="utf-8") == md and "Wrote" in captured.err


def test_no_verdict_firewall_blocks_forbidden_keys_and_values(monkeypatch, tmp_path, capsys):
    lapd.assert_no_verdict({"caveats": ["no_calibrated_thresholds_supplied"]})
    for key in ("AuThor", "thresholds", "is_human_guess", "my_ai_prob", "laBel", "winner",
                "selected_verdict", "classification", "selection", "decision", "likely_ai"):
        with pytest.raises(lapd.PolicyRefusalError):
            lapd.assert_no_verdict({"nested": [{"name": {key: False}}]})
    for value in ("AI", "Human", "AI_GENERATED", "human_written", "ai_likely",
                  "human_likely", "machine_generated"):
        with pytest.raises(lapd.PolicyRefusalError):
            lapd.assert_no_verdict({"nested": [{"value": value}]})
    b, a = pair(3)
    a.model_id = "human"
    assert run_pair(monkeypatch, tmp_path, capsys, b, a)["reason_category"] == "policy_refused"


def _launch(tmp_path, *command, pythonpath=""):
    # Verbose import trace verifies the hermetic refusal precedes model imports.
    proc = subprocess.run(
        [sys.executable, "-v", *command, "target.txt", "--json"], cwd=tmp_path,
        capture_output=True, text=True, timeout=30,
        env=dict(os.environ, PYTHONPATH=pythonpath, setec_hermetic_backend="stub"),
    )
    assert proc.returncode == 3, proc.stderr[-2000:]
    assert "import 'torch'" not in proc.stderr and "import 'transformers'" not in proc.stderr
    env = json.loads(proc.stdout)
    assert env["available"] is False and env["schema_version"] == "1.0"
    assert env["reason_category"] == "missing_dependency"
    return env


def test_hermetic_stub_refuses_direct_and_setec_run(tmp_path):
    direct = _launch(tmp_path, "-m", "setec.surfaces.lapd_audit", pythonpath=str(scripts_dir()))
    dispatched = _launch(tmp_path, scripts_dir() / "setec_run.py", "lapd_audit")
    assert direct["tool"] == "lapd_audit" and dispatched["tool"] == "setec_run"
    assert set(dispatched["missing_dependency"]["python"]) == {"transformers", "torch"}


def test_direct_outside_cwd_empty_pythonpath(tmp_path):
    env = _launch(tmp_path, scripts_dir() / "setec/surfaces/lapd_audit.py")
    assert env["tool"] == "lapd_audit"


def test_sequential_offloads_base_before_unload():
    torch = pytest.importorskip("torch")
    b, a = pair(67)
    events = []

    class BaseWindow:
        def cpu(self):
            events.append("offload")
            return torch.tensor([BASE] * 66, device="cpu")

    def aligned_forward(*args, **kwargs):
        events.append("aligned")
        device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cpu" and hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            device = "mps"
        return torch.tensor([ALIGNED] * 66, device=device)

    b.score_token_ids_window_log_probs = lambda *args, **kwargs: BaseWindow()
    b.unload = lambda: events.append("unload")
    a.score_token_ids_window_log_probs = aligned_forward
    result = lapd.audit("x", base=b, aligned=a, load_mode="sequential")
    assert events == ["offload", "unload", "aligned"]
    assert result["n_positions_scored"] == 66


@pytest.mark.parametrize("side", ["base", "aligned"])
@pytest.mark.parametrize("invalid", [
    [math.nan, 0.0], [-math.inf, 0.0], [math.inf, 0.0],
    [0.0, 0.0], [2e-6, -20.0],
])
def test_tensor_reducer_refuses_invalid_log_probabilities(side, invalid):
    torch = pytest.importorskip("torch")
    # Corrupt only the tail tile. A tiny positive log P can pass the mass test.
    base = torch.tensor([logs(.5, .5)] * 65)
    aligned = base.clone()
    bad = base if side == "base" else aligned
    bad[-1] = torch.tensor(invalid)
    with pytest.raises(ValueError, match="Expected finite normalized log probabilities"):
        lapd._tensor_rows(aligned, base, [1] * 65)


@pytest.mark.parametrize("mode", ["auto", "sequential", "simultaneous"])
def test_torch_tiled_reducer_matches_pure_python_oracle(mode):
    torch = pytest.importorskip("torch")
    # More than one tile per full window, with a short final window.
    n = 143
    b, a = pair(n)
    b.context, a.context = 70, 80
    rng = torch.Generator().manual_seed(17)
    base = torch.randn(n - 1, 5, generator=rng).log_softmax(dim=-1)
    aligned = torch.randn(n - 1, 5, generator=rng).log_softmax(dim=-1)

    def forward(backend, other, data):
        def score(ids, *, start, end):
            if mode != "simultaneous":
                assert not other.loaded
            elif backend is a:
                assert other.loaded
            backend.loaded = True
            backend.windows.append((start, end))
            return data[start:end - 1]
        return score

    b.score_token_ids_window_log_probs = forward(b, a, base)
    a.score_token_ids_window_log_probs = forward(a, b, aligned)
    r = lapd.audit("x", base=b, aligned=a, load_mode=mode, per_position=True)
    assert a.windows == b.windows == [(0, 70), (69, 139), (138, 143)]
    assert not (a.loaded or b.loaded)
    assert r["load_mode"] == ("sequential" if mode == "auto" else mode)
    oracle = lapd.lapd_from_distributions(aligned.tolist(), base.tolist(), b.ids[1:])
    for key, value in oracle.items():
        if isinstance(value, (int, float)):
            assert r[key] == pytest.approx(value, rel=1e-5, abs=1e-5)
    for p, expected in zip(r["per_position"], oracle["per_position"], strict=True):
        assert p == pytest.approx(expected, rel=1e-5, abs=1e-5)
    total = math.fsum(p["standardized_contribution"] for p in r["per_position"])
    assert total == pytest.approx(r["lapd_score"], abs=1e-5)
