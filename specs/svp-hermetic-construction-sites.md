# SVP hermetic mode: routing the remaining construction sites

- **Status:** draft spec; built in draft #914 · **Card:** CB-13 (Fleet #1777) · **Repo:** `setec-voiceprint`
- **Builds on:** `specs/svp-hermetic-mode-amendment.md` (CB-6, built). Its §2 lists the
  construction sites stub mode does not cover; this spec closes that list.
- **Linked specs:** VP-APP-1 (`specs/vp-offline-app.md`), VP-HBK-1
  (`specs/vp-offline-handbook.md`), VP-VID-1 (`specs/vp-explainer-videos.md`).
- **Line numbers** are from draft #914's head `1f16c8be` (2026-12-22), unless a line says
  "at the anchor", where they refer to main `029bc444`. The amendment's own lines were
  taken at `606583a6`; the table in §2 below supersedes them.
- **Build:** draft #914, which replaces drafts #878 and #882 (merged onto main and
  reviewed) and adds unit 3. This revision folds the build's amendments A1 to A9, the
  2026-12-17, 12-18 and 12-19 pre-merge reviews and #914's build notes, and records what
  was built where they differ.
- **Gate:** spec, then independent review; the build is #914, under its own review. Model
  runs, paid experiments and private-text egress are not authorized by this card.
  Real-model local execution, model packaging and app usability need separate acceptance
  (VP-APP-1).

## Goal

Under `setec_hermetic_backend=stub`, no SETEC module on a production path constructs a
model, imports a model library or calls a provider. Production path means every launcher,
surface and operator tool in §2's table and the code they reach; the calibration,
measurement and acquisition tooling listed under "Out of the table" is outside the mode,
for the reason given there.

One transitive import is outside the Goal: spaCy imports `thinc`, and `thinc.compat` runs
its own `try: import torch` at import time. Every launcher that loads spaCy (for example
`variance_audit`, `manuscript_audit`, `rank_space_audit`, `voice_distance`,
`dependency_check`'s core tier, and `period_ruler`'s architecture channel through
`dependency_primitives`) therefore imports torch under the
mode when torch is installed. It loads no weights and constructs nothing. Hiding torch from
spaCy under the mode is possible (a helper in `setec.core.hermetic`) but is not part of this
card; an offline app that needs it raises it as its own card.

Today the invariant holds only at the three backend boundaries (judge, embedding,
surprisal), at the dispatcher, and in three surfaces with their own check (`lapd_audit` is
the third, main `e21d86cd`). This spec routes
every other construction site and model-library import through one boundary, so an
offline app's CI, and the zero-install gate, can run any launcher under the mode and get
the same refusal or the same model-free result on every machine.

Hermetic coverage is test isolation. It proves plumbing and refusals. It says nothing
about what a real model would measure.

## 1. The boundary

### 1.1 One predicate

A new stdlib-only module, `setec.core.hermetic` (a `hermetic` module file beside
`judge_backends` in `setec/core/`), holds the mode's single definition:

- `MODE_ENV = "setec_hermetic_backend"`;
- `stub_active() -> bool`, true only when `os.environ.get(MODE_ENV) == "stub"`, read at
  each call (amendment §1 rule 1);
- `MODEL_MODULES`, the frozenset that was `HERMETIC_MODEL_MODULES` in `setec_run`, moved
  here; `setec_run` and S11 import it, with no alias left behind;
- `disabled_message(what)`, the one rule-R refusal text, which reproduces the three
  existing backend messages byte for byte;
- `absent_reason(reason)`, the one rule-A wording (owner decision 1): the existing reason
  plus ` (setec_hermetic_backend=stub)` when the mode is on, unchanged when it is off.

No new error type. Each site keeps raising the type its callers already handle
(amendment §1 rule 2).

The eight places in the plugin scripts that read the variable directly today switch to
`stub_active()`. The first six keep their messages byte for byte. The two added on main
after the anchor also keep theirs, except that `lapd_audit` quotes
`surprisal_backend.HERMETIC_REFUSAL` in place of its own wording ("...disables transformers
and torch"), so every surprisal refusal names the mode the same way; no zero-install case
or test pins the old text.

| Existing read | Line |
|---|---|
| `setec_run.hermetic_disabled_deps` | `plugins/setec-voiceprint/scripts/setec_run.py:143` |
| `make_api_judge` | `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:221` |
| `EmbeddingBackend._load` | `plugins/setec-voiceprint/scripts/setec/core/embedding_backend.py:249` |
| `SurprisalBackend._load` | `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:379` |
| `period_lm_contrast._load_scorer` | `plugins/setec-voiceprint/scripts/setec/surfaces/period_lm_contrast.py:250` |
| `meaning_preservation._load_mis` | `plugins/setec-voiceprint/scripts/setec/surfaces/meaning_preservation.py:155` |
| `SurprisalBackend.inspect_tokenizer_and_config`, ahead of its own `transformers` import | `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:519` |
| `lapd_audit._run`, ahead of building its two `SurprisalBackend`s | `plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py:440` |

After CB-13, no module under `plugins/setec-voiceprint/scripts/` (tests excluded) outside
`setec.core.hermetic` reads the variable. Reviewers check this with a grep; it is not
pinned by a test (it is source layout). Two reads sit outside the plugin scripts.
`tools/setec_remote.py:95` refuses Colab scoring under the mode before its `torch` import
at `:97`; it already imports `setec.core` (`:18`-`:20`), so unit 3 switches it to
`stub_active()`. `desktop/sidecar/vp_sidecar.py:204` skips the LuAR cache check under the
mode; the sidecar is standalone and keeps its own read.

### 1.2 Two routing rules

Every site in §2 is either **required** (the model is what the command was asked to do)
or **optional** (the command has a documented path for when the model's dependency is
absent). The rule follows from that:

- **R, required: refuse.** Under the mode, the site raises its existing error before it
  imports a model library, reads a cached model, or constructs a client. The message
  names `setec_hermetic_backend=stub` and the backend. The CLI reports it through its
  existing error path and exit code. This is how the three backends and the dispatcher
  already behave.
- **A, optional: behave as absent.** Under the mode, the site takes the path it already
  takes when the dependency is not installed, before importing it. The output must match
  that absent-dependency output, including availability flags and method fields. Where
  the absent path emits a human-readable reason, the reason names the mode; every other
  field is identical. This is how `period_lm_contrast._load_scorer` and
  `meaning_preservation._load_mis` already behave.

**Lifetime.** The mode is fixed at launch: the CLIs, the dispatcher and the sidecar set
the environment before they build anything, and no production path sets the mode after
building a model-backed object. Sites therefore check at construction (or, for a lazy
backend, in the `_load` that constructs). The one ordering rule is S2's: its check runs
before the `_ST_MODEL` cache read, which costs no code. The use-time re-checks the
earlier drafts built (S1's encoder `_load`s, the judge's returned `_run`, S3's scorer, S6's
rewrite function, S9's callables) were dropped in #914.

Neither rule may substitute anything. No fake vectors, scores, rewrites, judgments or
bands, and no new fallback that a machine without the dependency would not also take.
With the mode off, behavior is unchanged, except where a row records an intended mode-off
change.

## 2. Construction-site inventory

All sites found on main by two searches of `plugins/setec-voiceprint/scripts/`, tests
excluded. Code outside the plugin scripts (`tools/`, `desktop/`) is not searched; the few
such files named below are named for context only.

1. **Constructions and calls.** `from_pretrained(`, `SentenceTransformer(`, provider
   client construction (`anthropic.Anthropic()`, `OpenAI()`, `genai.Client(`), every
   `subprocess`, `os.system` and `shutil.which` call (to find launches of a model CLI or
   of an operator-supplied command), and every `requests`, `httpx`, `aiohttp`,
   `http.client` and `urllib.request` call (to find HTTP calls to a model API).
2. **Model-library imports.** Every `import` or `from ... import` of `torch`,
   `transformers`, `sentence_transformers`, `anthropic`, `openai`, `google.genai` and
   `mutual_implication_score`, at any indentation, plus `__import__(`,
   `importlib.import_module(` and `find_spec(` calls whose argument can name one of them,
   including a module name taken from the environment or the command line.
   A bare install probe (`import torch` with nothing used) counts. A wider sweep for other
   model or provider libraries (`tensorflow`, `keras`, `onnxruntime`, `ctranslate2`,
   `llama_cpp`, `vllm`, `ollama`, `mlx`, `google.generativeai`, `vertexai`, `cohere`,
   `mistralai`, `groq`, `litellm`, `langchain*`, `safetensors`, `tokenizers`) found one
   production hit: `dependency_check` probes `tokenizers` (`:413`, imported at `:574`). It
   is a tokenization library with no weights, is not in `MODEL_MODULES`, and stays probed
   under the mode as an environment fact (see S11).

An import counts as covered only when it runs after a mode check on every production
path: inside a backend's `_load` or `make_api_judge`, or inside a function that §2 routes.
A launcher that imports a model library before it reaches a covered backend is a site of
its own (S10). The accounting for every search-2 hit is under "Import accounting" below.
Rows marked *new* were not in the amendment's §2.

| # | Site (function) | Constructs | Rule | Route |
|---|---|---|---|---|
| S1 | `plugins/setec-voiceprint/scripts/setec/surfaces/voice_fingerprint.py:473` `_load_encoder` | the five encoders, built lazily in each `_load`: LUAR, StyleDistance, mUAR and STAR in the shared `_TransformersEncoder._load` (`:217`/`:218`), Wegmann `:291` (STAR is *new*; the amendment counted four) | R | Refuse with `VoiceFingerprintError` at the top of `_load_encoder`, before the `transformers` gate and the unreleased-id guard. Every production path to an encoder goes through this function. Built in #914 (main had folded the five `_load`s into `_TransformersEncoder._load` and `_WegmannEncoder._load`). |
| S2 | `plugins/setec-voiceprint/scripts/setec/surfaces/variance_audit.py:503` `_get_st_model` | `SentenceTransformer("all-MiniLM-L6-v2")` at `:512` | A | `HAS_ST` (`:105`-`:109` at the anchor) was set once at import, so a caller that imports the module and then turns the mode on keeps a stale `True`. As built in #914, `HAS_ST` is gone and a plain call-time `_st_available()` takes its place: false when `stub_active()`; with the mode off, a successful `import sentence_transformers` (an `ImportError` gives false), probed when Tier 3 runs, not at import, with `sys.modules` caching a success. `find_spec` is not used: it is true for an installed package whose import fails. Importing `variance_audit` (and so `manuscript_audit`) loads no model library in either mode. `_ST_MODEL = None` stays at module scope, and `_get_st_model` checks `_st_available()` before it reads the cache (at the anchor, the cache return at `:496` came before the check at `:498`). The readers are `_get_st_model`, the legacy cosine path (`:596`, its only caller), and the `tier3.available` flag and gate (`:1151`, `:1162`). Under the mode every `tier3` field equals the absent-dependency run, however the mode was set. `plugins/setec-voiceprint/scripts/tests/test_pipeline_model_wiring.py` patches `_st_available`. |
| S3 | `plugins/setec-voiceprint/scripts/setec/surfaces/edit_magnitude_audit.py:99` `default_load_model` | tokenizer `:139`, regression classifier `:141` from an operator checkpoint | R | Refuse with `EditMagnitudeModelError` before the path check and the `transformers` import at `:127`. The CLI's existing handler prints it and exits 3. The uncalibrated path (no `--model`) is model-free and unaffected. |
| S4 | `plugins/setec-voiceprint/scripts/setec/surfaces/biber_features.py:413` `_try_load_real_tagger` (*new*) | Neurobiber tokenizer and classifier `:375`/`:376` | A | `_try_load_real_tagger` returns `None` under the mode, before the torch import. Its caller builds the fixed absent reason (`:331`-`:335`) through `absent_reason`, so the CLI's `missing_dependency` abstention at `:326` keeps today's reason plus the mode suffix. |
| S5 | `plugins/setec-voiceprint/scripts/period_ruler.py:1302` `_load_scorers` (*new*) | Chronologic date and authenticity models `:1259`/`:1260`, `:1287`/`:1288` | A | `_load_scorers` returns `None` under the mode, before the torch import. Its caller's fixed reason (`:1379`-`:1384`) goes through `absent_reason`, so the CLI's `missing_dependency` error at `:1377` keeps today's reason plus the mode suffix. Rows that carry precomputed scores never reach the loader and still run. |
| S6 | `plugins/setec-voiceprint/scripts/setec/surfaces/rewriting_invariance_audit.py:220` `_api_rewrite_fn` | Anthropic client `:242` | R | Raise `RewriteError` before the SDK import at `:234`. The CLI builds the rewrite function at `:462`, outside its `RewriteError` handler; the unit catches only the hermetic refusal there, so it exits 1 with the existing `Rewrite backend error` prefix, and every other construction failure (a missing SDK, say) still raises as today. |
| S7 | `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:716` `cmd_submit`, `:737` `cmd_collect` | Anthropic batch clients `:723`, `:747` | R | Raise `AtlasError` first, before `check_budget` and `_verified_meta` (`:719`, `:740`) read the run directory and before the SDK import, so an unbuilt run directory still gets the mode's refusal. `main` already reports it as `refused:` and exits 2. |
| S8 | `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:899` `cmd_headless` (*new*) | a `claude` CLI subprocess (`:913` version probe, `:961` per request) | R | Raise `AtlasError` first, before `_verified_meta` (`:903`) and before resolving or running the executable. |
| S9 | `plugins/setec-voiceprint/scripts/replication/stages/a1_prompt_extraction.py:112` `_build_api_call` | Anthropic `:131`, OpenAI `:160`, Gemini `:190` (Gemini is *new*) | R | Raise the module's `JudgeError` before any SDK import. `main` builds the judge at `:253`, outside the per-story handler; the unit catches only the hermetic refusal there and prints one `error:` line naming the mode, exit 2, before any story is read. Other construction failures raise as today. The `mock` judge still runs. |
| S10 | the `import torch` install probe in `main` of three surprisal launchers (*new*): `plugins/setec-voiceprint/scripts/setec/surfaces/fast_detect_curvature.py:686`, `plugins/setec-voiceprint/scripts/setec/surfaces/specdetect_audit.py:886`, `plugins/setec-voiceprint/scripts/setec/surfaces/structural_shuffle_audit.py:715` | an import of `torch`, before `SurprisalBackend` is built (`:702`, `:910`, `:742`); none has `json_delivery`, so a direct launch never meets the dispatcher refusal | R | `SurprisalBackend(...)` does not call `_load` (`__post_init__`, `surprisal_backend.py:297`-`:324`, only validates), so the backend's own check is reached only at scoring. Under the mode each launcher checks `stub_active()` immediately before its probe and refuses on its existing `backend construction failed` line (`:709`, `:917`, `:749`) with exit 3, quoting `surprisal_backend.HERMETIC_REFUSAL`, the text `SurprisalBackend._load` raises. The constant is defined once in `surprisal_backend`. Before the build (on main `18391c1c`) the three exit 2 with the missing-tier hint on a machine without torch and import torch on a machine with it. `structural_shuffle_audit` keeps its torch-free scorer validation first, so an invalid scorer still exits 3 with its own message. Built in #914. The 12-17 review's alternative, skipping the probe under the mode so `_load` refuses through each launcher's scoring handler (`error: scoring failed`, as `surprisal_audit.py` does at `:674`-`:679`), was not taken: it would need an input long enough to reach scoring, and the built form refuses before scoring, whatever the input length (after the target is read; a missing target still exits 1). |
| S11 | `plugins/setec-voiceprint/scripts/setec/surfaces/dependency_check.py:559` `check_python_dep` (*new*) | `importlib.import_module` at `:574` of each dependency, among them `transformers` (`:402`, `:489`), `torch` (`:425`) and `sentence_transformers` (`:440`) | A | Under the mode, a dependency whose `import_name` is in `MODEL_MODULES` is reported exactly as a missing one (`installed: false`, `version: null`), before the import, with `error` the missing-package message plus the mode suffix. This matches the dispatcher. Other dependencies (among them `tokenizers` and spaCy) are probed as today. Because `torch`, `transformers` and `tokenizers` are required in the surprisal tier (`optional_in_tier` defaults to false, `:144`), `run()` returns 1 (`:962`-`:965`) under the mode on every machine. The terminal survey and `--suggest` name the mode and give no install advice for the mode-disabled rows. Built in #914 (owner default 3). |
| S12 | `plugins/setec-voiceprint/scripts/book_scale_semantic_lens.py:154` `BackendEmbedder.identity` (*new*, added by #906 after the anchor) | an `import torch` inside `embedding_backend._resolve_dtype` (`embedding_backend.py:123`), called at `:163` before `embed()` reaches `_load` and its mode check (`:249`); `identity()` is called at `:612` | R | Raise `MissingDependency` naming the mode at the top of `identity()`, before the `find_spec` checks and `_resolve_dtype`. The CLI reports it as its existing `missing_dependency` envelope (`:839`). Before the build (on main `18391c1c`, #914's base), under the mode on a machine with torch and sentence-transformers, the lens imports torch and then reports `internal_error` ("loading the embedder failed (EmbeddingBackendError)", `:185`, `:841`) without naming the mode; on a machine without them it reports `missing_dependency`. Built in #914; the refusal reads `setec_hermetic_backend=stub: the semantic lens embedder is disabled.` |

Out of the table on purpose:

- `plugins/setec-voiceprint/scripts/calibration/train_edit_magnitude.py` imports
  `transformers` but constructs nothing: its loop is a scaffold that raises. When the loop
  is wired, it routes under rule R from its first implementation.
- `plugins/setec-voiceprint/scripts/calibration/calibrate_thresholds.py` uses torch as a
  numeric engine with no weights (`:708`, `:782`), and at `:1291`/`:1318` records the
  resolved dtype label of a real calibration run. It constructs no model, and it runs only
  beside real-model calibration, which the mode does not cover.
- `plugins/setec-voiceprint/scripts/calibration/_bakeoff_provenance.py:115` imports
  `torch`, `transformers` and `sentence_transformers` to record their versions in a
  bake-off provenance file. Bake-offs run real models by definition; the tool is outside
  the mode for the same reason.
- `spacy.load("en_core_web_sm")` sites load the core-tier parser, which the CB-6 cases
  already handle with `--no-spacy`, `--no-tier2` or a normalized field. spaCy is not a
  hermetic target.
- `plugins/setec-voiceprint/scripts/runners/run_tier4.ps1:163`, a GPU `import torch`
  probe in an operator runner, runs real models, the same reason as the bake-off tool.
  (Outside the searched tree, `tools/vp_hw_measure/measure.py` measures hardware with
  real models for the same reason.)
- `plugins/setec-voiceprint/scripts/calibration/launchd/setup_launchd.py` runs
  `launchctl` to schedule calibration jobs, and `pdf_extract.py:376` uses `shutil.which`
  to find a PDF tool. Neither launches a model.
- Corpus fetchers and acquirers (`acquire_*`, `fetch_raid`, `fetch_aitdna`, `fetch_mage`,
  `fetch_pangram_editlens`, `storyscope_atlas fetch`) download data, not models; their
  `huggingface_hub` and `boto3` imports are dataset clients. They are outside the backend
  mode.

### Import accounting

Every search-2 hit in production code, and where it is covered:

| Hits | Covered by |
|---|---|
| `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:233` (`_resolve_dtype`), `:344` (`_select_device`), `:384`, `:511`, `:563`, `:612`, `:752`, `:852` | the mode check at `:379` in `_load`: `_resolve_dtype` and `_select_device` are called only from `_load` (`:416`, `:409`) in production, and the scoring methods call `_load` first. `calibrate_thresholds.py:1291` also calls `_resolve_dtype` (out of the table, above). |
| `plugins/setec-voiceprint/scripts/setec/core/embedding_backend.py:123` (`_resolve_dtype`), `:254`, `:333` | the mode check at `:249` in `_load`, which calls `_resolve_dtype` at `:279`; the other production caller, `book_scale_semantic_lens.py:163`, is S12 |
| `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:266`, `:298`, `:329` | the mode check at `:221` in `make_api_judge`, the only caller of `_provider_setup` |
| `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:162` (`SETEC_HOST_JUDGE`, an `import_module` of an operator-named module), `:177` (`SETEC_HOST_JUDGE_CMD`, an operator command run as a subprocess, typically a model CLI) | the same mode check at `:221`: both are in `_resolve_host_judge`, whose only production caller is the `agent_host` branch of `_provider_setup` (`:367`) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/period_lm_contrast.py:212`/`:213`, `plugins/setec-voiceprint/scripts/setec/surfaces/meaning_preservation.py:147` | their existing local checks (§1.1) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/voice_fingerprint.py:211`/`:212`, `:286`, `:517`, `:536` | S1 (the encoder `_load`s run only after `_load_encoder`; `:517` and `:536` are in it) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/variance_audit.py:497`, `:511` | S2 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/edit_magnitude_audit.py:127`, `:173` | S3 (`:173` is the scorer, reached only with a model `default_load_model` returned) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/biber_features.py:371`/`:372`, `:428`/`:429` | S4 |
| `plugins/setec-voiceprint/scripts/period_ruler.py:1255`/`:1256`, `:1283`/`:1284`, `:1310`/`:1311` | S5 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/rewriting_invariance_audit.py:234` | S6 |
| `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:720`, `:745` | S7 |
| `plugins/setec-voiceprint/scripts/replication/stages/a1_prompt_extraction.py:126`, `:155`, `:179` | S9 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/fast_detect_curvature.py:686`, `plugins/setec-voiceprint/scripts/setec/surfaces/specdetect_audit.py:886`, `plugins/setec-voiceprint/scripts/setec/surfaces/structural_shuffle_audit.py:715` | S10 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/dependency_check.py:574` | S11 for `MODEL_MODULES`; `tokenizers` (`:413`) stays probed (search 2) |
| `plugins/setec-voiceprint/scripts/runners/run_tier4.ps1:163` | out of the table (above) |
| `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:522` (in `inspect_tokenizer_and_config`) | its own mode check at `:519` (§1.1) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/lapd_audit.py` | its mode check at `:440` (§1.1), before either `SurprisalBackend` is built; the models load only through the backend |
| `plugins/setec-voiceprint/scripts/calibration/calibrate_thresholds.py:708`, `:782`; `plugins/setec-voiceprint/scripts/calibration/_bakeoff_provenance.py:115`; `plugins/setec-voiceprint/scripts/calibration/train_edit_magnitude.py:194`/`:195` | out of the table (above) |

Not hits:

- `plugins/setec-voiceprint/scripts/setec/contract/capabilities.py:206` calls `find_spec`
  on top-level names, which locates a package without importing it.
- `plugins/setec-voiceprint/scripts/setec/core/textprims.py:250` imports an owner module
  from its fixed `PRIMITIVES` table, none of which is a model library.
- Every HTTP call in production code fetches data, not a model response: the
  `storyscope_atlas fetch` Gutenberg download
  (`plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:245`) and the
  corpus fetchers and acquirers listed above. No production module names a model API host.
- The other subprocess calls run `git`, `icacls` or `curl`, or launch a SETEC script as a
  child: the dispatcher (`plugins/setec-voiceprint/scripts/setec_run.py:187`), the consumer
  client (`plugins/setec-voiceprint/scripts/setec/consumer_client.py:574`), the replication
  driver (`plugins/setec-voiceprint/scripts/replication/pipeline.py:174`, which launches
  S9's `a1_prompt_extraction`), the external-mirror workflow
  (`plugins/setec-voiceprint/scripts/setec/external_mirror/workflow.py:49`) and the Gmail
  author pipeline
  (`plugins/setec-voiceprint/scripts/setec/surfaces/gmail_author_pipeline.py:216`), and the
  offline prototype (`plugins/setec-voiceprint/scripts/vp_offline_prototype.py:169`).
  Only the prototype passes `env=`, a copy of the parent's environment that
  still carries the mode; every child inherits the mode and its own site applies it.

### What each route reaches

Routing S1 also covers every production caller of `_load_encoder`:

- `plugins/setec-voiceprint/scripts/setec/surfaces/cosine_explanation.py:255`, whose
  `VoiceFingerprintError` handler at `:266` becomes its `missing_dependency` envelope;
- `embedding_attribution`, which computes through `cosine_explanation`;
- the opt-in `--encoder` block in
  `plugins/setec-voiceprint/scripts/setec/surfaces/crosslingual_voice_distance.py:387`,
  which reports `available: false` with the message and leaves the parser-free distance
  alone.

None of these has `json_delivery`, so the dispatcher refusal never reached them. Neither
did a direct launch of `voice_fingerprint.py`, the gap the amendment names.

Routing S2 covers `manuscript_audit`, which imports its Tier 3 path from
`variance_audit`. The CB-6 `manuscript` case passes today on machines with and without
`sentence_transformers` only because both cosine signals are gated out before they reach
the envelope; with the package installed, the run still constructs MiniLM. After S2 it
does not.

## 3. Offline method tiers

Product tiers (alpha, optional, future) belong to VP-APP-1. This table lists the method
families an offline app could ship, how each is constructed after CB-13, and what a
hermetic test may claim for it. Counts are card compute tiers in `capabilities.d/` at
`029bc444`.

| Family | Members | Weights | Construction after CB-13 | Hermetic tests can claim | They cannot claim |
|---|---|---|---|---|---|
| **LuAR** (minimum alpha) | `voice_fingerprint` (default `luar`, `rrivera1849/LUAR-MUD`), `cosine_explanation`, `embedding_attribution` | about 330 MB | S1 | the refusal envelope and exit code, by dispatcher and by direct launch; that `cosine_explanation --inputs-json` computes on supplied inputs, labelled as injected | any cosine, distribution or attribution from the encoder |
| **Surprisal** (minimum alpha) | `surprisal_audit` (default `tinyllama`), and through `SurprisalBackend`: `binoculars_audit`, `fast_detect_curvature`, `specdetect_audit`, `rank_space_audit`, `structural_shuffle_audit`, `variance_audit --tier4` | about 4.4 GB for TinyLlama | `SurprisalBackend._load` (built, CB-6) for `surprisal_audit`, `binoculars_audit`, `rank_space_audit` and `variance_audit --tier4`; S10 for the `torch` probes that `fast_detect_curvature`, `specdetect_audit` and `structural_shuffle_audit` run before reaching the backend | the same refusal, message and exit code from every launcher, at the backend and the dispatcher | any per-token surprisal or detector statistic |
| **LAPD** (minimum alpha) | `lapd_audit` (registered in 2.0.0, family `lapd`, needs `torch` and `transformers`; main `e21d86cd`) | a base and aligned causal-LM pair, per pack | its own check (§1.1), quoting `HERMETIC_REFUSAL` after CB-13; the dispatcher refuses it as a model surface | the refusal and its message, by dispatcher and by direct launch | any imprint statistic; hermetic coverage is not LAPD coverage |
| **Core** | the 89 `core` and 7 `spacy` card-tier entries, such as `voice_distance` and `punctuation_cadence_audit` | spaCy `en_core_web_sm` only | none needed | exact real envelopes, as the CB-6 cases already pin, with spaCy-dependent fields normalized or switched off | outputs that depend on the installed spaCy model version |
| **Other style encoders** | `voice_fingerprint --model styledistance` (MIT, about 249 MB); `wegmann`, `star` (no license tag); `muar` (no public checkpoint) | per encoder | S1 | the same refusal as LuAR | anything about the encoder; readiness and licensing stay VP-APP-1's |
| **Sentence embeddings** | `semantic_trajectory_audit`, `intrinsic_dimension_audit`, `meaning_preservation`, `external_mirror_workflow`, `variance_audit --embedding-model`, `book_scale_semantic_lens`, and the legacy MiniLM Tier 3 | per model; default `mxbai` | `EmbeddingBackend._load` (built), plus S2 and S12 | refusal; for S2, a Tier 3 result identical to a machine without `sentence_transformers` (a real TF-IDF cosine when scikit-learn is present) | any embedding cosine |
| **Local classifier checkpoints** | `biber_features` (Neurobiber), `period_ruler` (Chronologic), `edit_magnitude_audit --model`, `period_lm_contrast`, `meaning_preservation` (MIS) | per checkpoint | S3, S4, S5; the last two already check locally | abstention or refusal; real results on precomputed-score inputs | any classifier output |
| **Live API** (not offline) | the 12 `api_llm` entries in live-judge mode, `rewriting_invariance_audit`, the storyscope and replication operator tools | none local | judge factory (built), S6 to S9 | refusal; that `mock` and `manifest` judges run and give their real deterministic output | any judgment a live model would give |

## 4. Acceptance checks

Each check runs against real behavior. Test files are under
`plugins/setec-voiceprint/scripts/tests/`.

1. **No model library is touched.** As built in #914 there is one harness, in
   `test_hermetic_construction_sites.py`: a site-customize module on `PYTHONPATH` installs
   a `sys.meta_path` finder intercepting `torch`, `transformers`, `sentence_transformers`,
   `anthropic`, `openai`, `google.genai` and
   `mutual_implication_score` whatever else is installed; it records the module name only
   and raises `ImportError`. Each intercepted name has a positive control in the same
   environment, a run with the mode on that the hook must record, so a hook that never fires cannot pass, and a site that
   swallows the error (S2's `except Exception`) is still caught. Rows that load spaCy
   (`variance_audit`, `manuscript_audit`) accept a `torch` record, because of the `thinc`
   probe (Goal). The gap is those two rows: a SETEC module there that imported torch under
   the mode would not be caught. Both rows still pin `sentence_transformers`, and torch on
   those paths is reached only through the surprisal and embedding backends, whose
   refusals other rows test, so no importer-frame record is added. For
   S8, `--claude` points at an executable that records its launch. Each row also asserts
   the exit code and that stderr or the envelope names the mode, the pattern
   `plugins/setec-voiceprint/scripts/tests/test_hermetic_backends.py` already uses.
   Expected results:

   | Launcher and input (synthetic text only) | Expected |
   |---|---|
   | `voice_fingerprint.py <file>` | exit 3, stderr names the mode |
   | `cosine_explanation.py <file> --comparison <file>` | `missing_dependency` envelope, reason names the mode |
   | `crosslingual_voice_distance.py <file> --baseline-dir <dir> --lang en --encoder muar --json` | exit 0; encoder block `available: false`, note names the mode |
   | `variance_audit.py <file> --no-tier2 --json` | exit 0; `tier3` equals the run with `sentence_transformers` absent |
   | `manuscript_audit.py` on the CB-6 `manuscript` case input (as built, a direct launch) | exit 0, no model-library record but thinc's torch; the comparison with `tools/zero_install_cases/manuscript.json` is made by the zero-install gate (check 3), without the hook |
   | `edit_magnitude_audit.py <file> --model <dir>` | exit 3, stderr names the mode |
   | `biber_features.py <file> --json` | `missing_dependency` envelope, reason names the mode |
   | `period_ruler.py` on candidates without precomputed scores | `missing_dependency` error, reason names the mode |
   | `rewriting_invariance_audit.py <file> --judge <model>` (at least the length floor) | exit 1, `Rewrite backend error` naming the mode |
   | `storyscope_atlas` `submit`, `collect`, `headless` on an unbuilt synthetic run directory | exit 2, `refused:` naming the mode |
   | `a1_prompt_extraction.py --judge anthropic\|openai\|gemini` | exit 2, one `error:` line naming the mode, no output rows |
   | `fast_detect_curvature.py <file>`, `specdetect_audit.py <file>`, `structural_shuffle_audit.py <file>` (a valid scorer) | exit 3, `backend construction failed` with the same mode message as `surprisal_audit.py <file>` on the same input |
   | `dependency_check.py --json` | exit 1; `torch`, `transformers` and `sentence_transformers` reported `installed: false`, `error` naming the mode; other dependencies as on that machine |
   | `book_scale_semantic_lens.py <file>` (enough text for eight windows) | `missing_dependency` envelope naming the mode; no torch import |

   Exact flag spellings are confirmed against each parser at build time. Each unit adds
   the rows for its sites.

   S2 also gets an in-process test, because the subprocess rows set the mode before
   import. The test makes `sentence_transformers` look installed with a recording fake
   (findable, so the result does not depend on the machine), imports `variance_audit`
   with the mode off, then sets the mode in the environment and runs the Tier 3 path. It
   fails if the fake was imported or constructed, or if `tier3` differs from the
   absent-dependency result. Against the import-time `HAS_ST` on main `18391c1c` (#914's base) it fails: the module
   imports the fake at load and the legacy path constructs it. A second case warms the
   `_ST_MODEL` cache with the recording fake with the mode off, then sets the mode and
   asserts its `encode()` is never called.
2. **Mode off is unchanged.** For each routed site, one test with the mode off shows the
   existing path still reaches construction: the hook records the import. On CI, which
   has no model libraries in the core tier, each mode-off row also prints today's install
   hint or absent reason, unchanged. A path that probes with `importlib.util.find_spec`
   stops on the hook's `ImportError` (the hook raises from `find_spec`, not returning
   `None`), so S12's mode-off row asserts only the `sentence_transformers` record; the
   unchanged-hint clause applies to the import-based sites. S2 adds the broken-install
   case: with the mode off, an installed `sentence_transformers` whose import fails still
   gives the absent-dependency `tier3` (TF-IDF when scikit-learn, a core requirement, is
   present). Recorded mode-off changes, all in #914 (S6 and S9 re-raise anything but the
   hermetic refusal, so they add none):
   - S2 probes for `sentence_transformers` when Tier 3 runs, not at import; the result is
     the same.
   - `dependency_check` writes UTF-8, because its survey crashed on a cp1252 pipe.
   - The `manuscript_audit` chapter cache records the mode, so Tier 3 results are not
     reused across a change of mode.
3. **CB-6 coverage holds.** `tools/check_zero_install.py` passes with
   `PENDING_CONSUMERS` unchanged by the unit and every checked-in
   `tools/zero_install_cases/*.json` unchanged. A unit that changes an expected envelope
   is a regression unless the spec is amended first.
4. **No substitution.** Review confirms that no routed site returns a value it would not
   return with the dependency absent, and that no production code path under the mode
   produces a number from a stub.
5. **The paper trail.** The amendment's §2 table is replaced by a pointer to this spec
   and marked closed; each unit ships a `changelog.d/` fragment; `check_docs_freshness.py`
   and `check_capabilities_drift.py` pass. No capability entry, surface or schema
   changes.
6. **The suite.** The full suite passes locally (`-n auto`) and through the integration
   train, with counts reported in each PR.

## 5. Delivery units

Built as one draft, #914, which replaces the earlier per-unit drafts #878 (the shared
check and S1) and #882 (S2 to S11) and adds unit 3: S12, the two reads main added after the
anchor (§1.1, with `lapd_audit` quoting `HERMETIC_REFUSAL`), and `tools/setec_remote.py`
on `stub_active()`. #914 kept `import os` in `surprisal_backend.py` through the merge,
dropped the use-time re-checks, the `HAS_ST` memo, the `HERMETIC_MODEL_MODULES` alias and
the second harness, and inlined the rule-A suffix. The line anchors in §2 are re-taken on
#914's head (see the header). This spec lands first or in the same train, and the
amendment's §2 is closed with it.

The card is done when both §2 searches, re-run on the last unit's base, have no hit that
§2 does not account for, and check 1 passes for every row.

## Non-goals

- Real-model inference, a hardware measurement, or any claim about model outputs.
- Model packaging, pack verification, the offline app or its usability (VP-APP-1), the
  handbook (VP-HBK-1) or the videos (VP-VID-1).
- Fake or stub results under the mode, in production code or in a consumer case.
- New capabilities, surfaces, schema fields or envelope changes, and any change with the
  mode off.
- Network isolation for corpus fetchers and acquirers.
- Paid experiments, provider calls, or sending any private text anywhere.
- Capability promotion or calibration.

## Owner decisions

Defaults taken on 2026-12-09 and built (now in #914):

1. **Rule-A wording.** Append ` (setec_hermetic_backend=stub)` to the existing reason, in
   `absent_reason`, so the alternative (a separate mode-only reason) changes one function.
2. **Operator tools S7 to S9.** Routed, as the last part of the build, after the
   app-facing sites ("research-only tools can follow").
3. **`dependency_check` (S11).** Report the model libraries as absent under the mode,
   driven by `MODEL_MODULES`.

The 2026-12-17 pre-merge review recommended the opposite on 2 and 3: exclude S7 to S9 as
operator tools that app CI never runs, and exempt `dependency_check` as an environment
survey (it cannot be machine-independent while every other dependency still varies).
Both are already built; the owner may revisit them. Reversing 2 removes one check per
tool. Reversing 3 is not one line: as built, S11 is about 60 lines of
`dependency_check.py` (the early return, `_mode_disabled`, per-package install advice, a
banner, a row tag and two `render_suggest` branches), and `_mode_disabled` keys on the mode
and the module name, so deleting only the early return would tag an installed torch
"disabled by stub mode". An exemption removes all of it, and `MODEL_MODULES` could then
stay in `setec_run`.
