# 84 — LAPD Alignment-Imprint Audit (`lapd_audit`)

> Zero-shot, uncalibrated base-vs-aligned causal-LM log-likelihood preference discrepancy (RAI + LAPD) measuring how far a text's information-weighted alignment log-likelihood shift lies from its conditional expectation under the base checkpoint.

- **Status:** Ready (spec review folded — 0 P0, 5/5 P1 and 6/6 P2 resolved; M1 build on `feat/lapd-audit-20261212`)
- **Tier:** near-term (required alpha capability per `specs/vp-offline-app.md`)
- **GPU required:** inference-optional (CPU works for bounded 1B–1.7B pairs with sequential loading; MPS/CUDA accelerates real-model M2 scoring; M1 CI runs model-free with deterministic stubs and optional torch synthetic-logit parity tests)
- **Upstream / prior art:**
  - Junxi Wu, Kailin Huang, Dongjian Hu, Bin Chen, Hao Wu, Shu-Tao Xia, Changliang Zou (2026), *"Alignment Imprint: Zero-Shot AI-Generated Text Detection via Provable Preference Discrepancy"*, NeurIPS 2026, [arXiv:2604.16923v2](https://arxiv.org/abs/2604.16923v2).
  - Official reference repository: `https://github.com/creator-xi/LAPD` (**no license file / `license: null` — all rights reserved**).
- **License decision:** **Clean-room the mathematical method directly from `arXiv:2604.16923v2` §3.1–3.2.** Zero code is copied or derived from `creator-xi/LAPD`. Default weights use verified ungated **Apache-2.0** base+aligned HuggingFace model pairs (`allenai/OLMo-2-0425-1B` + `allenai/OLMo-2-0425-1B-Instruct`, verified ungated and Apache-2.0 on HuggingFace with byte-identical `tokenizer.json`, `vocab.json`, and `merges.txt`).

## Motivation

`specs/vp-offline-app.md` names three minimum alpha model-backed capabilities: LuAR (`voice_fingerprint`), surprisal (`surprisal_audit`), and **LAPD** (`lapd_audit`), and blocks disconnected real-model alpha acceptance until LAPD has a committed spec, registered capability, clean-room implementation, and verified Apache-2.0 weights and hardware measurements.

**Orthogonality:** Existing zero-shot causal-LM surfaces in SETEC measure different distributional properties:

- `surprisal_audit` (DivEye-style) measures distributional moments of a single base model's per-token surprisal series (mean, SD, lag-1 autocorrelation).
- `fast_detect_curvature` (Bao et al. 2024) measures whether a text sits at a local peak of a single model's conditional probability surface (curvature z-score under one model).
- `binoculars_audit` (Hans et al. 2024) measures the ratio of scorer log-perplexity to cross-perplexity against an observer model.
- **`lapd_audit` (Wu et al. 2026)** measures the **alignment imprint**: the token-by-token log-likelihood ratio between a post-trained/aligned model $P_\phi$ and its pre-trained base model $P_\theta$, weighted by aligned self-information $\mathcal{I}_\phi(x_t)$ and standardized analytically against the base model's conditional next-token distribution $P_\theta(\cdot \mid x_{<t})$.

By contrasting a matched base/aligned pair sharing an identical vocabulary, LAPD isolates the distributional shift introduced by SFT and preference optimization rather than raw prose predictability alone.

## Method (Clean-Room from `arXiv:2604.16923v2` §3.1–3.2)

Given a UTF-8 target text $x$, a pre-trained **base** causal LM $P_\theta$, and a matched **aligned** (SFT + preference-tuned / Instruct) causal LM $P_\phi$:

### 1. Strict Tokenization, Truncation, & Synchronized Overlapping Windows (Fail-Closed)

Because LAPD computes per-position vocabulary expectations over $P_\theta(\cdot \mid x_{<t})$ and $P_\phi(\cdot \mid x_{<t})$ simultaneously, both models **must** share an aligned vocabulary and identical tokenization:

1. **Tokenizer & config preflight (without loading model weights):**
   - `SurprisalBackend` exposes a lightweight tokenizer/config inspection path (e.g., `inspect_tokenizer_and_config()` or `tokenizer_identity(load_model=False)`) so preflight checks do **not** load both models' weights into memory simultaneously. (Existing `tokenizer_identity()` behavior remains backward-compatible.)
   - Compare `base` and `aligned` `vocab_sha256` fingerprints. Both must be non-`None` and identical. Mismatch or missing fingerprint **fails closed** with a structured `bad_input` refusal — never silently falls back to an unaligned proxy.
2. **Token sequence gate:** Tokenize the full target text with both tokenizers (no chat-template wrapping) and assert `aligned_token_ids == base_token_ids`. Any divergence fails closed (`bad_input`).
3. **Document truncation (separated from inference window size):**
   - `--max-tokens` (default `1024`, matching `arXiv:2604.16923v2` Appendix C.1) truncates the raw token sequence to its first `max_tokens` token IDs (`token_ids[:max_tokens]`), yielding at most `max_tokens - 1` scored next-token predictions.
   - `--max-tokens` must be an integer `>= 2`. Values `< 2` (including `0` and negatives) fail closed with `bad_input`. Unlimited full-document scoring (`--max-tokens 0`) is explicitly deferred to M2 so M1 avoids unbounded multi-minute uncheckpointed CPU runs (`AGENTS.md` long-running progress/checkpoint rule).
   - When `n_tokens_total > max_tokens`, set `truncated = True` and append caveat `"target_truncated_to_max_tokens"`.
4. **Synchronized overlapping inference windows (no silent alignment drift):**
   - Let $N = \text{n\_tokens\_evaluated} \ge 2$ be the post-truncation token count, and let the synchronized inference window length be:
     $$W = \min\big(L_{\max}(\theta),\; L_{\max}(\phi),\; W_{\text{cap}}\big)$$
     where $L_{\max}$ is each model's `max_position_embeddings` (falling back to `n_positions` / `n_ctx` / `1024`, matching `SurprisalBackend`), and $W_{\text{cap}} = \text{max\_tokens}$ (default `1024`). $W$ must be `>= 2` (else `bad_input`).
   - If $N \le W$, score the single window `[0 : N]` yielding predictions for global token offsets `1 .. N-1`.
   - If $N > W$ (for example, an operator passes `--max-tokens 4096` against a `1024`-context model, or two models with unequal contexts such as `Qwen2.5-1.5B` `131072` vs `Qwen2.5-1.5B-Instruct` `32768`), slide synchronized windows with **1-token overlap** (`stride = W - 1`):
     - Window $k$ covers raw tokens `[start : end]` where `start = k * (W - 1)`, `end = min(start + W, N)`, continuing while `start < N - 1`.
     - Every window has length at least `2` (a singleton tail is impossible because the previous window ended at `start + 1`, so any remaining token gives at least `[N-2, N-1]`).
     - Each window predicts global token positions `start + 1 .. end - 1` using logits `0 .. (end - start - 2)` against targets `token_ids[start + 1 : end]`.
     - Every global token position $t \in \{1, \dots, N-1\}$ is scored **exactly once**, guaranteeing `n_positions_scored == n_tokens_evaluated - 1` identically across all window boundaries!
     - Record `context_resets = max(0, num_windows - 1)` and, when `context_resets > 0`, append caveat `"chunk_context_reset"`.
5. **Logit vocabulary dimension gate:** Assert the output logit dimension $V$ matches between aligned and base models at every window (`aligned_vocab == base_vocab`). Any mismatch fails closed (`bad_input`).
6. **Short / empty input handling:** Texts producing fewer than 2 tokens ($N < 2$, i.e. $0$ scored positions) refuse cleanly with `reason_category: "text_too_short"`. Texts with $1 \le T < \text{MIN\_STABLE\_TOKENS}$ (`50` scored positions, matching `binoculars_audit` and `fast_detect_curvature`) still compute finite values and attach the caveat `"target_too_short_for_stable_estimate"`.

### 2. Core Equations (All Logs in Natural Log / Nats)

For each scored token position $t \in \{1, \dots, T\}$ (where $T = N - 1$ and observed token $x_t$ is predicted from its window left context):

- Let $\ell_\theta(v \mid \text{ctx}_t) = \log P_\theta(v \mid \text{ctx}_t)$ and $\ell_\phi(v \mid \text{ctx}_t) = \log P_\phi(v \mid \text{ctx}_t)$ be the fp32 log-softmax next-token log-probabilities in **nats** over vocabulary index $v \in \{0, \dots, V-1\}$.
- Let $p_\theta(v \mid \text{ctx}_t) = \exp(\ell_\theta(v \mid \text{ctx}_t))$ be the base conditional probability distribution.

1. **Per-token Raw Alignment Imprint (RAI, Eq. 6; units: nats):**
   $$\Delta_t(v) = \ell_\phi(v \mid \text{ctx}_t) - \ell_\theta(v \mid \text{ctx}_t)$$
   Observed sequence RAI sum and length-normalized mean (summed with `math.fsum` in pure Python):
   $$\Delta(x) = \sum_{t=1}^{T} \Delta_t(x_t), \qquad \bar{\Delta}(x) = \frac{1}{T}\sum_{t=1}^{T} \Delta_t(x_t)$$

2. **Per-token Aligned Self-Information (units: nats):**
   $$\mathcal{I}_\phi(v \mid \text{ctx}_t) = -\ell_\phi(v \mid \text{ctx}_t) \ge 0$$

3. **Per-token Information-Weighted Alignment Imprint (Eq. 7; units: $\text{nats}^2$):**
   $$f_t(v) = \mathcal{I}_\phi(v \mid \text{ctx}_t) \cdot \Delta_t(v) = \big(-\ell_\phi(v \mid \text{ctx}_t)\big)\big(\ell_\phi(v \mid \text{ctx}_t) - \ell_\theta(v \mid \text{ctx}_t)\big)$$
   Observed information-weighted sum:
   $$\mathcal{S}(x) = \sum_{t=1}^{T} f_t(x_t)$$

4. **Analytical Conditional-Independence Standardization under $P_\theta$ (Eq. 8):**
   Instead of noisy Monte Carlo sampling from $P_\theta(\cdot \mid \text{ctx}_t)$ (paper Appendix C.1 uses $N = 10{,}000$ draws), SETEC computes the **exact analytical expectation and variance** over the full vocabulary distribution $P_\theta(\cdot \mid \text{ctx}_t)$ (zero sampling variance, deterministic per device/dtype, exact $N \to \infty$ limit; does not imply bitwise cross-hardware identity across CPU/MPS/CUDA):
   $$\mu_t = \mathbb{E}_{v \sim P_\theta(\cdot \mid \text{ctx}_t)}\big[f_t(v)\big] = \sum_{v=0}^{V-1} p_\theta(v \mid \text{ctx}_t)\, f_t(v) \quad (\text{nats}^2)$$
   $$\sigma_t^2 = \text{Var}_{v \sim P_\theta(\cdot \mid \text{ctx}_t)}\big[f_t(v)\big] = \sum_{v=0}^{V-1} p_\theta(v \mid \text{ctx}_t)\,\big(f_t(v) - \mu_t\big)^2 \quad (\text{nats}^4)$$
   (using the centered two-pass variance formula so $\sigma_t^2 \ge 0$ is guaranteed numerically).
   Aggregating across positions under conditional independence (`math.fsum` in pure Python):
   $$\tilde{\mu}_x = \sum_{t=1}^{T} \mu_t, \qquad \tilde{\sigma}_x^2 = \sum_{t=1}^{T} \sigma_t^2, \qquad \tilde{\sigma}_x = \sqrt{\tilde{\sigma}_x^2}$$
   $$\mathcal{S}_{\text{LAPD}}(x) = \frac{\mathcal{S}(x) - \tilde{\mu}_x}{\tilde{\sigma}_x} \quad (\text{dimensionless})$$

5. **Numerical Domain Validation & Degenerate Variance Guard:**
   - Pure-Python oracle `lapd_from_distributions(aligned_log_probs, base_log_probs, target_token_ids)` validates:
     - matching non-empty sequence lengths (`len(aligned_log_probs) == len(base_log_probs) == len(target_token_ids) >= 1`),
     - non-ragged, matching vocabulary lengths `V >= 1` at every position,
     - every `target_token_id` is an `int` (not `bool`) with `0 <= tid < V`,
     - every log-probability is finite (no `NaN`, `+inf`, or `-inf`; exact zero-probability point masses with `-inf` are rejected rather than producing `0 * (-inf) = NaN`),
     - every row is a normalized log-probability distribution ($\big|\sum_v \exp(\ell_v) - 1\big| \le 10^{-3}$).
     Invalid inputs raise `ValueError` (mapped to `bad_input` at CLI boundary).
   - Degenerate variance guard: if $\tilde{\sigma}_x^2 \le 10^{-12}$ (for example, when $P_\phi \equiv P_\theta$ so $f_t(v) \equiv 0$, or variance collapses near zero), `lapd_score` is emitted as `None` (never `NaN`/`inf`) with explicit caveat `"reference_variance_near_zero"` (and `"aligned_equals_base"` when model IDs + revisions match or max $|\Delta_t| \le 10^{-12}$).

6. **Backend Helper & Sequential Memory-Bounded Real-Model Execution:**
   - **Backend seam (`surprisal_backend.py`):** Preserve `MODEL_ALIASES` and all existing scoring methods unchanged. Add three small, lazy helpers on `SurprisalBackend`:
     1. `inspect_tokenizer_and_config()` — loads tokenizer and model `AutoConfig` only (no model weights), returning `tokenizer_identity` (including `vocab_sha256`), `max_position_embeddings`, and the tokenizer object for preflight tokenization.
     2. `score_token_ids_window_log_probs(token_ids, *, start, end)` — runs a single teacher-forced forward pass on `token_ids[start:end]` and returns fp32 `log_softmax` tensor `(end - start - 1, V)` in nats on CPU/device without materializing Python lists.
     3. `unload()` — drops cached `_model` reference (and calls `gc.collect()` plus `torch.cuda.empty_cache()` / `torch.mps.empty_cache()` when available) so sequential loading frees RAM/VRAM before loading the second model.
   - **Sequential loading default (`--load-mode auto|sequential|simultaneous`):**
     - Published OLMo-2-1B checkpoints are ~5.94 GB (base) and ~2.97 GB (instruct), totaling ~11.1 GiB loaded simultaneously in fp32 on CPU/MPS (where `SurprisalBackend` selects fp32 automatically). By contrast, one bounded `1024 × 100,352` fp32 log-prob matrix is ~392 MiB.
     - Under `--load-mode auto` (default), CPU and MPS use **sequential** loading for bounded windows (`<= 2048` tokens): run preflight tokenizer/config check (no weights), load base model → compute fp32 log-prob tensor for the bounded window → `base.unload()` → load aligned model → compute aligned log-probs and reduce vocabulary rows in bounded tiles (e.g., 64 positions per tile) directly into per-position scalars (`delta_obs`, `aligned_nll`, `base_nll`, `f_obs`, `mu_t`, `var_t`) → `aligned.unload()`.
     - `--load-mode simultaneous` keeps both models loaded (useful on multi-GPU / 24 GB+ CUDA boxes when evaluating multi-window sequences without caching large matrices).

### 3. Curated Apache-2.0 Base+Aligned Pairs

`surprisal_backend.MODEL_ALIASES` enforces a base-only policy (`SPEC_surprisal_model_choice.md` §3.7) and is **not** modified to hold instruct models. Instead, `lapd_audit` defines its own curated Apache-2.0 pair table `LAPD_MODEL_PAIRS`:

| Pair alias (`--pair`) | Base model (`P_θ`) | Aligned model (`P_φ`) | License | Verified HF vocab / max_pos & notes |
|---|---|---|---|---|
| `olmo2_1b` **(default)** | `allenai/OLMo-2-0425-1B` | `allenai/OLMo-2-0425-1B-Instruct` | Apache-2.0 (ungated) | `100352` / `4096`; identical `tokenizer.json` (`5fe172127988`), `vocab.json` (`51135344eec0`), `merges.txt` (`354558edcdbd`); `tokenizer_config.json` differs in chat-template metadata. Checkpoint disk ~5.94 GB + ~2.97 GB. **Requires `transformers >= 4.48`.** |
| `qwen25_1_5b` | `Qwen/Qwen2.5-1.5B` | `Qwen/Qwen2.5-1.5B-Instruct` | Apache-2.0 (ungated) | `151936` / `min(131072, 32768)=32768`; identical `tokenizer.json` (`443909a61d42`), `vocab.json`, `merges.txt`. |
| `smollm2_1_7b` | `HuggingFaceTB/SmolLM2-1.7B` | `HuggingFaceTB/SmolLM2-1.7B-Instruct` | Apache-2.0 (ungated) | `49152` / `8192`; identical `tokenizer.json` (`f922b1797f0c`), `vocab.json`, `merges.txt`. |

**Pair override rules (fail-closed):**
- `--pair` selects one of the curated aliases in `LAPD_MODEL_PAIRS` (default `olmo2_1b` when neither `--pair` nor `--base`/`--aligned` is supplied).
- Custom pairs require **both** `--base` and `--aligned` (HuggingFace IDs or local model paths; pair aliases like `olmo2_1b` are reserved for `--pair` and not expanded via `--base`/`--aligned` so an operator cannot confuse a pair name with a single checkpoint).
- Supplying `--pair` explicitly alongside `--base` or `--aligned`, or supplying only one of `--base` or `--aligned`, fails closed with `bad_input`.
- Curated pairs record `pair_lineage: "curated_pair"`; custom pairs record `pair_lineage: "unverified_custom_pair"` and attach caveat `"custom_model_pair_lineage_unverified"` (vocabulary equality alone does not prove shared training lineage).

## Contract (Testable Interface)

- **Module & packaging path (zero new `__file__` anchors):**
  - Implementation lives directly at `plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py`.
  - `capabilities.d/lapd_audit.yaml` sets `script_path: plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py` (following the post-migration pattern established by `gmail_author_pipeline.py`).
  - No top-level legacy launcher under `scripts/` and **zero** new rows in `packaging_migration_exemptions.yaml`.
  - Direct-launch bootstrap (when `setec` is not yet importable on `sys.path`, e.g., detached invocation with empty `PYTHONPATH` and outside-repo CWD) resolves `SCRIPTS = Path(sys.path[0]).resolve().parents[1]` (zero `__file__` references!) and inserts `str(SCRIPTS)` onto `sys.path`, then uses canonical `from setec.contract...` and `from setec.core...` imports.
  - Must work cleanly under: direct execution (`python3 plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py ...` with empty `PYTHONPATH` and outside-repo CWD), module execution (`python3 -m setec.surfaces.lapd_audit ...` with `scripts/` importable), normalized dispatch (`python3 plugins/setec-voiceprint/scripts/setec_run.py lapd_audit ... --json`), and pytest import (`from setec.surfaces import lapd_audit`).
- **Dispatcher fix (narrow M1 companion fix in `setec_run.py`):**
  - `_run_stdout_surface()` currently checks `if proc.returncode != 0:` before parsing stdout, causing valid child exit-3 (`EXIT_CONTRACT`) R3 refusal envelopes (`bad_input`, `text_too_short`, `missing_dependency`, `policy_refused`) to be clobbered into exit-1 `internal_error`.
  - Narrow fix: when `proc.returncode == EXIT_CONTRACT`, parse stdout via `_extract_envelope()`; if it is a valid `schema_version: "1.0"` envelope with `available is False` and a `reason_category` whose `_CATEGORY_DEFAULT_EXIT` equals `EXIT_CONTRACT`, re-emit it via `_emit_surface_envelope()`. Retain existing `_wrap_script_failure` behavior for malformed JSON, contradictory `available: True`, unrecognized categories, or any other nonzero exit code.
  - Register `"lapd_audit": ("lapd_audit.py", "stdout")` in `plugins/setec-voiceprint/scripts/tests/test_setec_run.py:EXPECTED_SURFACES` and add regression tests for launched-child exit-3 refusal preservation.
- **task_surface:** `lapd_alignment_discrepancy`
  - Registered via drop-in fragment `plugins/setec-voiceprint/scripts/claim_license_surfaces/lapd_alignment_discrepancy.txt`:
    `LAPD base-vs-aligned log-likelihood preference discrepancy (Wu et al. 2026)`
- **CLI:**
  ```
  python3 plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py TARGET \
      [--pair olmo2_1b|qwen25_1_5b|smollm2_1_7b] \
      [--base MODEL_ID_OR_PATH] [--aligned MODEL_ID_OR_PATH] \
      [--base-revision SHA] [--aligned-revision SHA] \
      [--surprisal-dtype auto|fp32|fp16|bf16] [--device DEVICE] \
      [--load-mode auto|sequential|simultaneous] \
      [--max-tokens N] [--per-position] \
      [--json] [--out PATH] [--out-md PATH]
  ```
  - **Immutable claim license:** No `--licenses` or `--does-not-license` CLI overrides — the mandatory no-verdict claim license cannot be weakened or bypassed from the CLI.
  - **Structured argparse errors under `--json`:** Custom `ArgumentParser` subclass (or `exit_on_error=False`) converts CLI usage/validation errors into a valid `schema_version: "1.0"` `bad_input` envelope (exit `3`) whenever `--json` is present in `argv`, and standard stderr usage error (exit `2` or `3`) otherwise.
  - `--json`: emits the `schema_version: "1.0"` envelope on stdout (both success and structured R3 refusal envelopes). Skips default side-file writes; honors explicit `--out` / `--out-md` (writing notices to stderr so stdout stays pure JSON).
  - Without `--json`: writes `<target>.lapd.json` and `<target>.lapd.md` (or `--out` / `--out-md` overrides).
- **Structured R3 error exits:**
  - Exit `0`: valid `available: true` envelope.
  - Exit `3` (`bad_input` / `text_too_short` / `missing_dependency` / `policy_refused`): emits a valid `schema_version: "1.0"` error envelope (`build_error_output`) on stdout when `--json` is passed (and diagnostic to stderr without `--json`).
  - Under `setec_hermetic_backend=stub`, `setec_run.py` refuses before launching with `reason_category: "missing_dependency"` (`transformers`, `torch`); direct invocation also fails closed before importing `torch`/`transformers` with `reason_category: "missing_dependency"`.
- **JSON envelope (`results` keys):**
  Built via `output_schema.build_output()` after passing the mechanical no-verdict firewall `assert_no_verdict(results)`:
  - `score_version`: `"lapd_analytical_v1"`
  - `pair_alias`: `str | None` (`"olmo2_1b"` etc., or `None` when custom `--base`/`--aligned` were supplied)
  - `pair_lineage`: `"curated_pair"` | `"unverified_custom_pair"`
  - `base`: `{"model_id": str, "revision": str | None, "identifier_block": dict}`
  - `aligned`: `{"model_id": str, "revision": str | None, "identifier_block": dict}`
  - `n_tokens_total`: `int` (total raw tokenized length prior to truncation)
  - `n_tokens_evaluated`: `int` (tokenized length after `--max-tokens` truncation)
  - `n_positions_scored`: `int` ($T = \text{n\_tokens\_evaluated} - 1$)
  - `truncated`: `bool`
  - `max_tokens`: `int`
  - `window_size_tokens`: `int | None` (effective synchronized window limit $W$)
  - `context_resets`: `int` (`0` when scored in a single window; `num_windows - 1` when overlapping windows were required)
  - `load_mode`: `"sequential"` | `"simultaneous"` | `"injected"`
  - `tokenizers_compatible`: `bool` (always `True` on success; mismatch refuses)
  - `rai_sum_nats`: `float` ($\Delta(x) = \sum_{t=1}^T \Delta_t(x_t)$)
  - `rai_mean_nats`: `float` ($\bar{\Delta}(x) = \Delta(x) / T$)
  - `weighted_imprint_sum`: `float` ($\mathcal{S}(x) = \sum_{t=1}^T \mathcal{I}_\phi(x_t)\Delta_t(x_t)$)
  - `expected_weighted_imprint`: `float` ($\tilde{\mu}_x = \sum_{t=1}^T \mu_t$)
  - `weighted_imprint_variance`: `float` ($\tilde{\sigma}_x^2 = \sum_{t=1}^T \sigma_t^2 \ge 0$)
  - `weighted_imprint_sd`: `float` ($\tilde{\sigma}_x = \sqrt{\tilde{\sigma}_x^2} \ge 0$)
  - `lapd_score`: `float | None` ($\mathcal{S}_{\text{LAPD}}(x) = (\mathcal{S}(x) - \tilde{\mu}_x) / \tilde{\sigma}_x$, or `None` when variance is degenerate)
  - `aligned_mean_self_information_nats`: `float` ($\frac{1}{T}\sum_{t=1}^T (-\ell_\phi(x_t)) \ge 0$)
  - `base_mean_self_information_nats`: `float` ($\frac{1}{T}\sum_{t=1}^T (-\ell_\theta(x_t)) \ge 0$)
  - `caveats`: `list[str]` (always includes `"no_calibrated_thresholds_supplied"`)
  - Optional (only when `--per-position` is set): `per_position`: `list[dict[str, float | int | None]]` with 1-based global `position`, `rai_nats`, `aligned_self_information_nats`, `weighted_imprint`, `expected_weighted_imprint`, `weighted_imprint_variance`, and `standardized_contribution` (`(f_obs - mu_t) / sigma_document`, or `None` when `sigma_document` is degenerate; summing `standardized_contribution` across all $T$ positions equals `lapd_score` identically).
- **No-verdict posture & scalar-policy reconciliation:**
  - Consistent with existing Surface-5 scientific measurements (`fast_detect_curvature.curvature_score`, `binoculars_audit.perplexity_ratio`) and `specs/vp-offline-app.md`'s explicit requirement for LAPD, `lapd_audit` exposes the named, contextualized scientific measurements (`lapd_score` alongside its unstandardized components `rai_sum_nats`, `rai_mean_nats`, `weighted_imprint_sum`, `expected_weighted_imprint`, `weighted_imprint_sd`), accompanied by mandatory immutable provenance, caveats, and **zero** thresholds, bands, probabilities, or classification labels.
  - Mechanical firewall (`FORBIDDEN_RESULT_KEYS` + `FORBIDDEN_KEY_SUBSTRINGS` + recursive `assert_no_verdict()`, following `argument_certainty_calibration.py`):
    - Exact prohibited key names (case-folded): `verdict`, `verdict_band`, `is_ai`, `is_human`, `ai_probability`, `human_probability`, `classification`, `label`, `decision`, `author`, `authorship`, `winner`, `selection`, `threshold`, `thresholds`, `ai_likely`, `human_likely`, `likely_ai`, `likely_human`.
    - Prohibited key substrings (**applied to dict keys only**, never free-text caveat strings, so `"no_calibrated_thresholds_supplied"` does not self-trip): `("verdict", "is_ai", "is_human", "ai_prob", "human_prob", "authorship", "ai_likely", "human_likely", "threshold")`.
    - Exact prohibited string values (case-folded): `frozenset({"ai", "human", "ai_generated", "human_written", "ai_likely", "human_likely", "machine_generated"})`.
    - Violation raises `PolicyRefusalError` (mapped to `reason_category: "policy_refused"`).
- **Claim license (immutable, mathematically exact):**
  - **Licenses:** `"RAI measures the observed change in log-likelihood (in nats) from the base to the aligned checkpoint. LAPD measures how far the observed information-weighted change lies above or below its conditional expectation under the base model's next-token distributions, in reference standard deviations. Both measurements are model-pair dependent, descriptive, and uncalibrated."`
  - **Does not license:** `"Does not license a binary AI/human authorship verdict, probability of machine generation, or thresholded classification band. A positive LAPD score does not necessarily imply that the aligned checkpoint assigned higher likelihood to the observed tokens than the base checkpoint. Ships with no framework-calibrated threshold or operating point; any operational cutpoint must be calibrated locally by the operator for the specific model pair, domain, and register. Sensitive to model-family mismatch, domain/register shift, memorization in either checkpoint's training data, and alignment-style differences (e.g., human prose in an instructional or checklist register). For custom pairs, vocabulary equality alone does not verify shared training lineage."`
- **`capabilities.d/lapd_audit.yaml` entry (R1-complete, drift-clean):**
  - Top-level singleton `entries:` list with `id: lapd_audit`
  - `script_path: plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py`
  - `surface: lapd_alignment_discrepancy`
  - `status: literature_anchored`
  - `handoff: experimental`
  - `consumers: []`
  - `min_setec_version: "1.133.0"`
  - `json_delivery: stdout`
  - `family: lapd`
  - Non-empty `use_when` and `do_not_use_when` (including `transformers >= 4.48` note for `olmo2_1b`)
  - Structured R1 `inputs` list (required `target` path + typed optional flags `--pair` enum, `--base`, `--aligned`, `--base-revision`, `--aligned-revision`, `--surprisal-dtype` enum, `--device`, `--load-mode` enum, `--max-tokens` int, `--per-position` bool, `--json` bool, `--out` path, `--out-md` path)
  - `outputs: {schema_version: '1.0', artifacts: ['.lapd.json', '.lapd.md']}`
  - `compute`: `tier: surprisal`, `length_floor_words: null` (length caveat is in scored tokens, not words), explicit `hardware` and `cost_note` documenting OLMo-2-1B disk footprint (~5.94 GB base + ~2.97 GB instruct), sequential fp32 loading vs ~11.1 GiB simultaneous residency, and `transformers >= 4.48`
  - `dependencies: {python: [transformers, torch], python_optional: []}`
  - Valid `{description, cmd}` `examples` and `references`
  - Matching drop-in golden at `plugins/setec-voiceprint/scripts/tests/_golden_capabilities/lapd_audit.json`.

## M1 Deliverable File List

1. `specs/84-lapd-alignment-imprint-audit.md` (this spec)
2. `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py` (minimal lazy tokenizer/config inspection, windowed log-prob tensor helper, `unload()` — backward-compatible)
3. `plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py` (clean-room implementation + CLI + firewall + Markdown renderer)
4. `plugins/setec-voiceprint/scripts/claim_license_surfaces/lapd_alignment_discrepancy.txt`
5. `plugins/setec-voiceprint/capabilities.d/lapd_audit.yaml`
6. `plugins/setec-voiceprint/scripts/tests/_golden_capabilities/lapd_audit.json`
7. `plugins/setec-voiceprint/scripts/setec_run.py` (narrow exit-3 contract-refusal preservation)
8. `plugins/setec-voiceprint/scripts/tests/test_setec_run.py` (add `lapd_audit` to `EXPECTED_SURFACES` + exit-3 refusal regression tests)
9. `plugins/setec-voiceprint/scripts/tests/test_lapd_audit.py` (comprehensive M1 suite)
10. `plugins/setec-voiceprint/scripts/tests/test_surprisal_backend.py` (tests for new backend helpers without altering existing contracts)
11. `plugins/setec-voiceprint/references/calibration-readiness.md` (regenerated via `tools/gen_calibration_readiness.py`)
12. `plugins/setec-voiceprint/references/signals-glossary.md` (document `lapd_audit` in Related references)
13. `changelog.d/lapd-audit.md` (`### Added`, explicitly naming `lapd_audit`)
14. `ROADMAP.md` (dated reconciliation note for `lapd_audit` M1)

## Test Contract (`plugins/setec-voiceprint/scripts/tests/test_lapd_audit.py`)

All M1 core tests run model-free and offline in CI with zero `torch`/`transformers` requirement; optional torch synthetic-logit parity tests use `pytest.importorskip("torch")`:

1. **Exact hand-computed mathematical pin (`test_exact_lapd_math_hand_computed`):** 2-position, 3-token vocabulary with exact log-prob distributions; assert all scalar outputs (`rai_sum_nats`, `rai_mean_nats`, `weighted_imprint_sum`, `expected_weighted_imprint`, `weighted_imprint_variance`, `weighted_imprint_sd`, `lapd_score`) match independently derived closed-form hand arithmetic within `1e-12`, and verify `sum(per_position[*].standardized_contribution) == lapd_score` within `1e-12`.
2. **Sign counterexample pin (`test_positive_lapd_can_cooccur_with_negative_rai`):** Reproduce the 3-token distribution `(0.50, 0.40, 0.10)` vs `(0.40, 0.59, 0.01)` on token `0`: assert `rai_sum_nats < 0` AND `lapd_score > 0`, pinning that the claim license never conflates positive LAPD with positive likelihood gain.
3. **Identity & near-zero variance invariants (`test_identical_aligned_and_base_yields_zero_rai_and_none_lapd`, `test_near_zero_nonidentical_variance_yields_none_lapd`):** Verify `lapd_score is None` and explicit caveats when $P_\phi \equiv P_\theta$ or when non-identical distributions have $\tilde{\sigma}_x^2 \le 10^{-12}$.
4. **Alignment-shift directionality & self-information weighting (`test_aligned_favored_sequence_scores_higher_than_disfavored`, `test_self_information_weighting_scales_by_aligned_surprisal`):** Verify expected directionality and exact weighting behavior.
5. **Numerical domain rejection (`test_invalid_distribution_inputs_rejected`):** Non-finite log-probs (`NaN`, `-inf`), unnormalized rows, ragged vocabularies, unequal lengths, negative or out-of-range target IDs, and bool target IDs all raise `ValueError`.
6. **Synchronized overlapping window alignment (`test_overlapping_windows_score_every_position_once`):** Exercise unequal model contexts (`L_base != L_aligned`), `N = L + 1`, `N = 2L + 1`, and singleton-tail shapes; verify `n_positions_scored == n_tokens_evaluated - 1`, exact global offsets, `context_resets > 0`, and `"chunk_context_reset"` caveat.
7. **Token-count boundary cases (`test_empty_and_single_token_refuse_text_too_short`, `test_position_floor_boundaries_1_49_50`):** 0/1 raw tokens refuse with `text_too_short`; `1` and `49` scored positions succeed with `"target_too_short_for_stable_estimate"`; `50` scored positions succeed without that caveat.
8. **Tokenizer & vocab mismatch fail-closed (`test_tokenizer_fingerprint_mismatch_refuses`, `test_missing_tokenizer_fingerprint_refuses`, `test_token_id_sequence_mismatch_refuses`, `test_vocab_dimension_mismatch_refuses`):** All four fail closed (`bad_input`).
9. **CLI validation & pair-override fail-closed (`test_max_tokens_validation_0_1_negative`, `test_pair_and_custom_override_validation`, `test_argparse_error_under_json_emits_structured_envelope`):** Verify `--max-tokens` `< 2` (0, 1, -5), partial `--base`/`--aligned`, `--pair` + `--base`, and invalid flags emit structured `bad_input` envelopes under `--json`.
10. **Envelope shape, R4 bounds, immutable ClaimLicense, & mechanical firewall (`test_envelope_schema_and_immutable_claim_license`, `test_no_verdict_firewall_blocks_forbidden_keys_and_values`):** Verify valid `schema_version: "1.0"`, `task_surface == "lapd_alignment_discrepancy"`, no `--licenses`/`--does-not-license` CLI flags, `"no_calibrated_thresholds_supplied"` passes firewall, and injected forbidden keys/values raise `PolicyRefusalError`.
11. **Hermetic stub & real subprocess dispatch (`test_hermetic_stub_refuses_direct_and_setec_run`, `test_direct_outside_cwd_empty_pythonpath`):** Real subprocess execution from outside CWD with empty `PYTHONPATH` and `setec_hermetic_backend=stub` for both direct invocation and `setec_run.py lapd_audit`, verifying exit `3` and valid `missing_dependency` envelope without importing `torch`/`transformers`.
12. **Optional torch tensor-path parity (`test_torch_tiled_reducer_matches_pure_python_oracle`):** Behind `pytest.importorskip("torch")`, assert the tiled fp32 torch reducer (both sequential and simultaneous paths) matches `lapd_from_distributions` within fp32 tolerance (`1e-5`) including overlapping windows and `per_position` sums.

## Calibration Posture & M1/M2 Split

- **M1 (this spec + implementation PR):** Clean-room math, backend helpers, synchronized overlapping windows, sequential memory-bounded loading, narrow `setec_run.py` exit-3 fix, capability/surface/glossary/readiness/changelog registration, and full zero-model CI suite. Ships uncalibrated (`status: literature_anchored`, `handoff: experimental`, zero thresholds). **Alpha remains blocked until M2 completes.**
- **M2 (in progress: Code-Mac measured 2026-12-12, Code-PC 2026-12-13 to 2026-12-15; runtime pin and disconnected acceptance still gated):**
  1. **Done (Code-Mac, lean pair `qwen25_0_5b`):** Added `--local-files-only` / `SETEC_LOCAL_FILES_ONLY=1` offline enforcement in `SurprisalBackend` and `lapd_audit`, expanded `LAPD_MODEL_PAIRS` with lean Apache-2.0 pairs (`smollm2_360m` ~1.44 GB, `qwen25_0_5b` ~1.98 GB) alongside `olmo2_1b` / `qwen25_1_5b` / `smollm2_1_7b`, added `--phase lapd` to `tools/vp_hw_measure/measure.py`, and verified `Qwen/Qwen2.5-0.5B` (`060db6499f32faf8b98477b0a26969ef7d8b9987`, `sha256:88c142557820ccad55bb59756bfcfcf891de9cc6202816bd346445188a0ed342`) + `Qwen/Qwen2.5-0.5B-Instruct` (`7ae557604adf67be50417f59c2c2f167def9a775`, `sha256:fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe`) Apache-2.0 licenses and 3-repeat offline CPU + MPS runs on Apple M3 (30/30 passed; peak RSS 3.34–3.86 GiB; CPU median 10.2–22.3 s, MPS median 11.0–17.9 s; bit-exact within device; CPU-vs-MPS `|Δ lapd_score| = 0.000649`).
  2. **Done (Code-PC, same pair):** `--phase lapd` on CPU and ROCm GPU, 30/30 passed in each of three runs. At the fp32 default it agrees with Code-Mac within 0.0007 on one 1,024-token input (`specs/vp-offline-app.md`, Hardware).
  3. **Still gated:** Relax `transformers<5` and `tokenizers<0.22` together in `requirements-surprisal.txt`, or make them per-platform. Windows ROCm cannot import transformers 4.x, so GPU runs there need 5.x (`specs/vp-offline-app.md`, Hardware). Then record normalized disconnected acceptance envelopes across both machines per `specs/vp-offline-app.md`, and optionally measure heavier pairs (`olmo2_1b`, `qwen25_1_5b`, or Colab GPU pairs such as `thinkingmachines/Inkling-2-Mini-Base` / `Inkling-2-Mini` under `VP-COLAB-1`).
  4. Optional unlimited full-document mode (`--max-tokens 0`) with progress/checkpointing (`AGENTS.md:234–249`).
  5. Optional local operator calibration on labeled corpora produces a `PROVENANCE` record; no thresholds are ever committed as framework defaults.

## Out of Scope / Non-Goals

- No binary AI/human verdict, probability calibration, or shipped threshold.
- No code copied from `creator-xi/LAPD` (unlicensed upstream repo).
- No chat-template wrapping of input prose.
- No downloading or bundling of model weights in M1 CI.
- No edits to `surprisal_backend.MODEL_ALIASES` (preserves its §3.7 base-only policy).
- Does not claim alpha acceptance is complete. M2 weights verification and hardware measurement are done (above).
