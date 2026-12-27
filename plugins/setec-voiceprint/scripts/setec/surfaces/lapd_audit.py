#!/usr/bin/env python3
"""LAPD alignment imprint, clean-room from Wu et al., arXiv:2604.16923v2 §§3.1–3.2.

Use the full base distribution at each observed prefix in place of sampling.
Only per-position scalars survive a window. All logarithms are natural.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import Any, NamedTuple

if find_spec("setec") is None:  # Direct nested launch from a detached directory.
    SCRIPTS = Path(sys.path[0]).resolve().parents[1]
    sys.path.insert(0, str(SCRIPTS))

from setec.contract.claim_license import ClaimLicense
from setec.contract.output_schema import build_error_output, build_output
from setec.core.hermetic import stub_active
from setec.core.script_console import enable_utf8_stdio
from setec.core.surprisal_backend import (
    HERMETIC_REFUSAL, VALID_DTYPES, SurprisalBackend, SurprisalBackendError,
)
from setec.core.textprims import count_words_alpha_lower


TASK_SURFACE = "lapd_alignment_discrepancy"
TOOL_NAME = "lapd_audit"
SCRIPT_VERSION = "0.1.0"
DEFAULT_MAX_TOKENS = 1024
MIN_STABLE_TOKENS = 50
VARIANCE_FLOOR = 1e-12
LOAD_MODES = ("auto", "sequential", "simultaneous")
DEFAULT_PAIR = "olmo2_1b"
LAPD_MODEL_PAIRS = {
    "smollm2_360m": ("HuggingFaceTB/SmolLM2-360M", "HuggingFaceTB/SmolLM2-360M-Instruct"),
    "qwen25_0_5b": ("Qwen/Qwen2.5-0.5B", "Qwen/Qwen2.5-0.5B-Instruct"),
    "olmo2_1b": ("allenai/OLMo-2-0425-1B", "allenai/OLMo-2-0425-1B-Instruct"),
    "qwen25_1_5b": ("Qwen/Qwen2.5-1.5B", "Qwen/Qwen2.5-1.5B-Instruct"),
    "smollm2_1_7b": ("HuggingFaceTB/SmolLM2-1.7B", "HuggingFaceTB/SmolLM2-1.7B-Instruct"),
}

FORBIDDEN_RESULT_KEYS = frozenset({
    "verdict", "verdict_band", "is_ai", "is_human", "ai_probability",
    "human_probability", "classification", "label", "decision", "author",
    "authorship", "winner", "selection", "threshold", "thresholds",
    "ai_likely", "human_likely", "likely_ai", "likely_human",
})
FORBIDDEN_KEY_SUBSTRINGS = (
    "verdict", "is_ai", "is_human", "ai_prob", "human_prob", "authorship",
    "ai_likely", "human_likely", "threshold",
)
FORBIDDEN_VALUES = frozenset({
    "ai", "human", "ai_generated", "human_written", "ai_likely",
    "human_likely", "machine_generated",
})


class PolicyRefusalError(ValueError):
    """A result would violate the descriptive-only contract."""


class TextTooShortError(ValueError):
    """No next-token prediction is possible."""


def assert_no_verdict(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            name = str(key).casefold()
            if name in FORBIDDEN_RESULT_KEYS or any(s in name for s in FORBIDDEN_KEY_SUBSTRINGS):
                raise PolicyRefusalError(f"Prohibited result key: {key}")
            assert_no_verdict(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            assert_no_verdict(item)
    elif isinstance(value, str) and value.casefold() in FORBIDDEN_VALUES:
        raise PolicyRefusalError("Prohibited classification value in results")


class _Position(NamedTuple):
    delta: float
    aligned_nll: float
    base_nll: float
    imprint: float
    mean: float
    variance: float
    max_abs_delta: float


def _summarize(rows: list[_Position], per_position: bool, same_checkpoint: bool = False) -> dict:
    n = len(rows)
    if not n or any(not math.isfinite(x) for row in rows for x in row):
        raise ValueError("Expected finite measurements for at least one position")
    rai = math.fsum(r.delta for r in rows)
    observed = math.fsum(r.imprint for r in rows)
    expected = math.fsum(r.mean for r in rows)
    variance = math.fsum(r.variance for r in rows)
    sd = math.sqrt(variance)
    caveats = ["no_calibrated_thresholds_supplied"]
    if n < MIN_STABLE_TOKENS:
        caveats.append("target_too_short_for_stable_estimate")
    if same_checkpoint or max(r.max_abs_delta for r in rows) <= 1e-12:
        caveats.append("aligned_equals_base")
    score = None
    if variance <= VARIANCE_FLOOR:
        caveats.append("reference_variance_near_zero")
    else:
        score = (observed - expected) / sd
    results = {
        "score_version": "lapd_analytical_v1",
        "n_positions_scored": n,
        "rai_sum_nats": rai,
        "rai_mean_nats": rai / n,
        "weighted_imprint_sum": observed,
        "expected_weighted_imprint": expected,
        "weighted_imprint_variance": variance,
        "weighted_imprint_sd": sd,
        "lapd_score": score,
        "aligned_mean_self_information_nats": math.fsum(r.aligned_nll for r in rows) / n,
        "base_mean_self_information_nats": math.fsum(r.base_nll for r in rows) / n,
        "caveats": caveats,
    }
    if per_position:
        results["per_position"] = [
            {
                "position": i,
                "rai_nats": r.delta,
                "aligned_self_information_nats": r.aligned_nll,
                "weighted_imprint": r.imprint,
                "expected_weighted_imprint": r.mean,
                "weighted_imprint_variance": r.variance,
                "standardized_contribution": (r.imprint - r.mean) / sd if score is not None else None,
            }
            for i, r in enumerate(rows, 1)
        ]
    return results


def _validate_targets(targets, vocab_size: int) -> None:
    if any(type(t) is not int or not 0 <= t < vocab_size for t in targets):
        raise ValueError("Target IDs must be integers in the logit vocabulary")


def _oracle_rows(aligned, base, targets) -> list[_Position]:
    if not len(targets) or len(aligned) != len(targets) or len(base) != len(targets):
        raise ValueError("Expected equal non-empty position counts")
    width = len(base[0])
    _validate_targets(targets, width)
    rows = []
    for a, b, tid in zip(aligned, base, targets):
        for row in (a, b):
            if len(row) != width:
                raise ValueError("Ragged or mismatched vocabulary dimensions")
            if any(isinstance(x, bool) or not math.isfinite(x) or x > 0 for x in row):
                raise ValueError("Expected finite log probabilities")
            if abs(math.fsum(map(math.exp, row)) - 1) > 1e-3:
                raise ValueError("Unnormalized log probabilities")
        delta = [x - y for x, y in zip(a, b)]
        imprint = [-x * d for x, d in zip(a, delta)]
        weights = list(map(math.exp, b))
        mean = math.fsum(p * f for p, f in zip(weights, imprint))
        variance = math.fsum(p * (f - mean) ** 2 for p, f in zip(weights, imprint))
        rows.append(_Position(delta[tid], -a[tid], -b[tid], imprint[tid],
                              mean, variance, max(map(abs, delta))))
    return rows


def lapd_from_distributions(aligned_log_probs, base_log_probs, target_token_ids,
                            *, per_position: bool = True) -> dict:
    """Model-free analytical oracle. Supply one target per pair of log-P rows."""
    try:
        rows = _oracle_rows(aligned_log_probs, base_log_probs, target_token_ids)
        return _summarize(rows, per_position)
    except (TypeError, OverflowError) as exc:
        raise ValueError("Invalid distribution or unrepresentable LAPD moment") from exc


def _tensor_rows(aligned, base, targets) -> list[_Position]:
    """Reduce fp32 [position, vocabulary] matrices in 64-position tiles."""
    import torch

    if aligned.shape != base.shape or base.ndim != 2 or base.shape[0] != len(targets):
        raise ValueError("Mismatched logit vocabulary or position counts")
    _validate_targets(targets, base.shape[1])
    rows = []
    for i in range(0, len(targets), 64):
        a = aligned[i:i + 64].float()
        b = base[i:i + 64].to(device=a.device, dtype=torch.float32)
        weights = b.exp()
        # Combine scalar checks on-device to synchronize only once per tile.
        valid = (
            torch.isfinite(a).all() & torch.isfinite(b).all()
            & (a <= 1e-6).all() & (b <= 1e-6).all()
            & ((a.exp().sum(dim=1) - 1.0).abs().max() <= 1e-3)
            & ((weights.sum(dim=1) - 1.0).abs().max() <= 1e-3)
        )
        if not valid:
            raise ValueError("Expected finite normalized log probabilities")
        ids = torch.tensor(targets[i:i + 64], device=a.device).unsqueeze(1)
        delta = a - b
        imprint = -a * delta
        mean = (weights * imprint).sum(dim=1)
        variance = (weights * (imprint - mean[:, None]).square()).sum(dim=1)
        # Only the reduced scalars cross the device/Python boundary.
        d, x, y, f = (m.gather(1, ids).squeeze(1) for m in (delta, a, b, imprint))
        reduced = torch.stack([d, -x, -y, f, mean, variance, delta.abs().amax(dim=1)], dim=1)
        rows.extend(_Position(*row) for row in reduced.tolist())
    return rows


def _preflight(text: str, base, aligned, max_tokens: int) -> tuple[list[int], int]:
    if not text.strip():
        raise TextTooShortError("LAPD requires non-empty text with at least two tokens")
    left = base.inspect_tokenizer_and_config()
    right = aligned.inspect_tokenizer_and_config()
    fingerprint = left["tokenizer_identity"].get("vocab_sha256")
    if not fingerprint or fingerprint != right["tokenizer_identity"].get("vocab_sha256"):
        raise ValueError("Missing or mismatched tokenizer vocabulary fingerprint")
    limits = (left["max_position_embeddings"], right["max_position_embeddings"], max_tokens)
    if any(type(limit) is not int or limit < 2 for limit in limits):
        raise ValueError("Both contexts and --max-tokens must allow at least two tokens")
    # Check the entire sequence, including any suffix outside the scoring cap.
    ids, other = [
        info["tokenizer"](text, add_special_tokens=False, truncation=False)["input_ids"]
        for info in (left, right)
    ]
    if not isinstance(ids, list) or not isinstance(other, list):
        raise ValueError("Expected tokenizers to return lists of token IDs")
    if ids != other or any(type(t) is not int or t < 0 for seq in (ids, other) for t in seq):
        raise ValueError("Tokenizers produced invalid or different token IDs")
    if len(ids) < 2:
        raise TextTooShortError("LAPD requires at least two raw tokens")
    return ids, min(limits)


def _score_window(base, aligned, ids, start, end, sequential):
    """Keep both log-P matrices local so neither survives into the next window."""
    try:
        b = base.score_token_ids_window_log_probs(ids, start=start, end=end)
        if sequential and not isinstance(b, list):
            b = b.cpu()
    finally:
        if sequential:
            base.unload()
    try:
        a = aligned.score_token_ids_window_log_probs(ids, start=start, end=end)
        targets = ids[start + 1:end]
        if isinstance(b, list) and isinstance(a, list):  # Injected model-free distributions.
            return _oracle_rows(a, b, targets), len(b[0]), "injected"
        return _tensor_rows(a, b, targets), b.shape[1], None
    finally:
        if sequential:
            aligned.unload()


def _provenance(backend) -> dict:
    return {"model_id": backend.model_id, "revision": backend.revision,
            "identifier_block": backend.identifier_block()}


def audit(text: str, *, base, aligned, pair_alias: str | None = None,
          max_tokens: int = DEFAULT_MAX_TOKENS, load_mode: str = "auto",
          per_position: bool = False) -> dict:
    if load_mode not in LOAD_MODES:
        raise ValueError("Invalid load mode")
    if pair_alias is not None and LAPD_MODEL_PAIRS.get(pair_alias) != (base.model_id, aligned.model_id):
        raise ValueError("Checkpoint IDs do not match the curated pair")
    raw, window = _preflight(text, base, aligned, max_tokens)
    ids = raw[:max_tokens]
    # Avoid assuming a second set of weights fits, even on an accelerator.
    sequential = load_mode != "simultaneous"
    mode = "sequential" if sequential else "simultaneous"
    rows = []
    width = None
    try:
        for resets, start in enumerate(range(0, len(ids) - 1, window - 1)):
            end = min(start + window, len(ids))
            batch, current_width, injected = _score_window(base, aligned, ids, start, end, sequential)
            if width is not None and current_width != width:
                raise ValueError("Logit vocabulary dimension changed across windows")
            width = current_width
            mode = injected or mode
            rows.extend(batch)
    except IndexError as exc:
        raise ValueError("Checkpoint cannot index the supplied tokens") from exc
    except SurprisalBackendError:
        raise
    except RuntimeError as exc:
        raise SurprisalBackendError(f"LAPD inference failed: {exc}") from exc
    finally:
        if not sequential:
            base.unload()
            aligned.unload()
    if len(rows) != len(ids) - 1:
        raise ValueError("Incomplete next-token coverage")
    same = (base.model_id, base.revision) == (aligned.model_id, aligned.revision)
    results = _summarize(rows, per_position, same)
    results.update(
        pair_alias=pair_alias,
        pair_lineage="curated_pair" if pair_alias else "unverified_custom_pair",
        base=_provenance(base), aligned=_provenance(aligned),
        n_tokens_total=len(raw), n_tokens_evaluated=len(ids),
        truncated=len(raw) > len(ids), max_tokens=max_tokens,
        window_size_tokens=window, context_resets=resets,
        load_mode=mode, tokenizers_compatible=True,
    )
    if not pair_alias:
        results["caveats"].append("custom_model_pair_lineage_unverified")
    if results["truncated"]:
        results["caveats"].append("target_truncated_to_max_tokens")
    if resets:
        results["caveats"].append("chunk_context_reset")
    return results


def compose_envelope(*, target_path: Path | None, target_words: int, results: dict) -> dict:
    assert_no_verdict(results)
    # Build a fresh license from fixed text for each report. No caller overrides.
    license_block = ClaimLicense(
        task_surface=TASK_SURFACE,
        licenses=(
            "RAI measures the observed change in log-likelihood (in nats) from the base to the "
            "aligned checkpoint. LAPD measures how far the observed information-weighted change "
            "lies above or below its conditional expectation under the base model's next-token "
            "distributions, in reference standard deviations. Both measurements are model-pair "
            "dependent, descriptive, and uncalibrated."
        ),
        does_not_license=(
            "Does not license a binary AI/human authorship verdict, probability of machine "
            "generation, or thresholded classification band. A positive LAPD score does not "
            "necessarily imply that the aligned checkpoint assigned higher likelihood to the "
            "observed tokens than the base checkpoint. Ships with no framework-calibrated "
            "threshold or operating point; any operational cutpoint must be calibrated locally "
            "by the operator for the specific model pair, domain, and register. Sensitive to "
            "model-family mismatch, domain/register shift, memorization in either checkpoint's "
            "training data, and alignment-style differences (e.g., human prose in an instructional "
            "or checklist register). For custom pairs, vocabulary equality alone does not verify "
            "shared training lineage."
        ),
        comparison_set={key: results[key]["model_id"] for key in ("base", "aligned")},
        additional_caveats=list(results["caveats"]),
        references=["Wu et al. (2026), Alignment Imprint, arXiv:2604.16923v2 §§3.1–3.2"],
    )
    return build_output(
        task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
        target_path=target_path, target_words=target_words, baseline=None,
        results=results, claim_license=license_block, warnings=results["caveats"],
    )


def render_markdown(envelope: dict) -> str:
    r = envelope["results"]
    score = r["lapd_score"]
    display = f"{score:.6g}" if score is not None else "undefined (near-zero reference variance)"
    return "\n".join([
        "# LAPD alignment imprint", "",
        f"**Base** `{r['base']['model_id']}` → **aligned** `{r['aligned']['model_id']}`",
        "",
        f"Evaluated {r['n_tokens_evaluated']} of {r['n_tokens_total']} tokens "
        f"({r['n_positions_scored']} predictions, {r['context_resets']} context resets).",
        "",
        f"- RAI sum in nats: {r['rai_sum_nats']:.6g}",
        f"- Mean RAI in nats: {r['rai_mean_nats']:.6g}",
        f"- Observed weighted imprint in nats²: {r['weighted_imprint_sum']:.6g}",
        f"- Base expectation in nats²: {r['expected_weighted_imprint']:.6g}",
        f"- Reference standard deviation in nats²: {r['weighted_imprint_sd']:.6g}",
        f"- LAPD score: {display}", "", envelope["claim_license_rendered"], "",
    ])


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parse_args(argv):
    parser_type = _Parser if "--json" in argv else argparse.ArgumentParser
    parser = parser_type(description=__doc__, allow_abbrev=False)
    parser.add_argument("target", type=Path)
    parser.add_argument("--pair", choices=LAPD_MODEL_PAIRS)
    parser.add_argument("--base")
    parser.add_argument("--aligned")
    parser.add_argument("--base-revision")
    parser.add_argument("--aligned-revision")
    # fp32 by default: "auto" picks bf16 on CUDA/ROCm, which shifts lapd_score
    # away from CPU and MPS results (specs/vp-offline-app.md, Hardware).
    parser.add_argument("--surprisal-dtype", choices=VALID_DTYPES, default="fp32",
                        help="fp32 by default; lower precision shifts the score")
    parser.add_argument("--device")
    parser.add_argument("--local-files-only", action="store_true",
                        help="Use only local files or cached checkpoints (SETEC_LOCAL_FILES_ONLY=1)")
    parser.add_argument("--load-mode", choices=LOAD_MODES, default="auto",
                        help="auto loads one checkpoint at a time")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--per-position", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--out-md", type=Path)
    args = parser.parse_args(argv)
    if args.max_tokens < 2:
        parser.error("--max-tokens must be at least 2")
    for value in (args.base, args.aligned, args.base_revision, args.aligned_revision, args.device):
        if value is not None and not value.strip():
            parser.error("Model, revision and device arguments cannot be blank")
    if args.base is None and args.aligned is None:
        args.pair = args.pair or DEFAULT_PAIR
        args.base, args.aligned = LAPD_MODEL_PAIRS[args.pair]
    elif args.pair or not args.base or not args.aligned:
        parser.error("Use --pair alone or supply both --base and --aligned")
    elif args.base in LAPD_MODEL_PAIRS or args.aligned in LAPD_MODEL_PAIRS:
        parser.error("Pair aliases are reserved for --pair")
    if not args.json:
        args.out = args.out or Path(f"{args.target}.lapd.json")
        args.out_md = args.out_md or Path(f"{args.target}.lapd.md")
    paths = [args.target]
    for out in (args.out, args.out_md):
        if out is None:
            continue
        try:
            for prior in paths:
                try:
                    # Stat existing paths first. Non-strict resolve can hide a
                    # symlink loop on Python 3.13+, and hard links share an inode.
                    collision = out.samefile(prior)
                except FileNotFoundError:
                    collision = out.resolve() == prior.resolve()
                if collision:
                    parser.error("Target, JSON and Markdown paths must be distinct")
        except (OSError, RuntimeError) as exc:
            parser.error(f"Cannot resolve output paths: {exc}")
        paths.append(out)
    return args


def _run(args) -> dict:
    if stub_active():
        raise SurprisalBackendError(HERMETIC_REFUSAL)
    text = args.target.read_text(encoding="utf-8")
    options = {"dtype": args.surprisal_dtype, "device": args.device,
               "local_files_only": args.local_files_only}
    results = audit(
        text,
        base=SurprisalBackend(args.base, revision=args.base_revision, **options),
        aligned=SurprisalBackend(args.aligned, revision=args.aligned_revision, **options),
        pair_alias=args.pair, max_tokens=args.max_tokens,
        load_mode=args.load_mode, per_position=args.per_position,
    )
    return compose_envelope(target_path=args.target, target_words=count_words_alpha_lower(text),
                            results=results)


def main(argv: list[str] | None = None) -> int:
    enable_utf8_stdio()
    argv = sys.argv[1:] if argv is None else argv
    args = None
    try:
        args = _parse_args(argv)
        envelope = _run(args)
        payload = json.dumps(envelope, indent=2, allow_nan=False)
        if args.out:
            args.out.write_text(payload, encoding="utf-8")
            print(f"Wrote {args.out}", file=sys.stderr)
        if args.out_md:
            args.out_md.write_text(render_markdown(envelope), encoding="utf-8")
            print(f"Wrote {args.out_md}", file=sys.stderr)
        if args.json:
            print(payload)
        return 0
    except (ValueError, OSError, SurprisalBackendError, ImportError) as exc:
        if isinstance(exc, PolicyRefusalError):
            category = "policy_refused"
        elif isinstance(exc, TextTooShortError):
            category = "text_too_short"
        elif isinstance(exc, (SurprisalBackendError, ImportError)):
            category = "missing_dependency"
        else:
            category = "bad_input"
        if "--json" in argv:
            print(json.dumps(build_error_output(
                task_surface=TASK_SURFACE, tool=TOOL_NAME, version=SCRIPT_VERSION,
                target_path=args.target if args else None, reason=str(exc), reason_category=category,
            ), indent=2, allow_nan=False))
        else:
            print(f"{TOOL_NAME}: error: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
