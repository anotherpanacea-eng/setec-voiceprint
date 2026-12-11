# SVP hermetic mode: routing the remaining construction sites

- **Status:** draft, spec only · **Card:** CB-13 (Fleet #1777) · **Repo:** `setec-voiceprint`
- **Builds on:** `specs/svp-hermetic-mode-amendment.md` (CB-6, built). Its §2 lists the
  construction sites stub mode does not cover; this spec closes that list.
- **Linked specs:** VP-APP-1 (`specs/vp-offline-app.md`), VP-HBK-1
  (`specs/vp-offline-handbook.md`), VP-VID-1 (`specs/vp-explainer-videos.md`).
- **Line numbers** are from main `029bc444` (2026-12-06). The amendment's §1 and §2
  lines were taken at `606583a6` and several have moved; the table in §2 below supersedes
  them.
- **Gate:** spec, then independent review. No code changes, model runs, paid experiments
  or private-text egress are authorized by this card. Real-model local execution, model
  packaging and app usability need separate acceptance (VP-APP-1).

## Goal

Under `setec_hermetic_backend=stub`, no production path constructs a model, imports a
model library or calls a provider. Production path means every launcher, surface and
operator tool in §2's table and the code they reach; the calibration and acquisition
tooling listed under "Out of the table" is outside the mode, for the reason given there.
Today the invariant holds only at the three backend boundaries (judge, embedding,
surprisal), at the dispatcher, and in two surfaces with their own check. This spec routes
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
- `MODEL_MODULES`, the frozenset now at
  `plugins/setec-voiceprint/scripts/setec_run.py:147` (`HERMETIC_MODEL_MODULES`), moved
  here and imported by `setec_run`.

No new error type. Each site keeps raising the type its callers already handle
(amendment §1 rule 2).

The six places that read the variable directly today switch to `stub_active()`, with no
behavior change:

| Existing read | Line |
|---|---|
| `setec_run.hermetic_disabled_deps` | `plugins/setec-voiceprint/scripts/setec_run.py:152` |
| `make_api_judge` | `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:219` |
| `EmbeddingBackend._load` | `plugins/setec-voiceprint/scripts/setec/core/embedding_backend.py:249` |
| `SurprisalBackend._load` | `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:362` |
| `period_lm_contrast._load_scorer` | `plugins/setec-voiceprint/scripts/setec/surfaces/period_lm_contrast.py:250` |
| `meaning_preservation._load_mis` | `plugins/setec-voiceprint/scripts/setec/surfaces/meaning_preservation.py:155` |

After CB-13, no production module outside `setec.core.hermetic` reads the variable.
Reviewers check this with a grep; it is not pinned by a test (it is source layout).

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

Neither rule may substitute anything. No fake vectors, scores, rewrites, judgments or
bands, and no new fallback that a machine without the dependency would not also take.
With the mode off, behavior is unchanged.

## 2. Construction-site inventory

All sites found on main by two searches of `plugins/setec-voiceprint/scripts/`, tests
excluded:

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
   `mistralai`, `groq`, `litellm`, `langchain*`, `safetensors`, `tokenizers`) found none
   in production code.

An import counts as covered only when it runs after a mode check on every production
path: inside a backend's `_load` or `make_api_judge`, or inside a function that §2 routes.
A launcher that imports a model library before it reaches a covered backend is a site of
its own (S10). The accounting for every search-2 hit is under "Import accounting" below.
Rows marked *new* were not in the amendment's §2.

| # | Site (function) | Constructs | Rule | Route |
|---|---|---|---|---|
| S1 | `plugins/setec-voiceprint/scripts/setec/surfaces/voice_fingerprint.py:533` `_load_encoder` | the five encoders, built lazily in each `_load`: LUAR `:212`/`:215`, Wegmann `:282`, StyleDistance `:336`/`:339`, mUAR `:428`/`:431`, STAR `:504`/`:505` (STAR is *new*; the amendment counted four) | R | Refuse with `VoiceFingerprintError` at the top of `_load_encoder`, before the `transformers` gate and the unreleased-id guard. Every production path to an encoder goes through this function, so one check covers all five. |
| S2 | `plugins/setec-voiceprint/scripts/setec/surfaces/variance_audit.py:494` `_get_st_model` | `SentenceTransformer("all-MiniLM-L6-v2")` at `:502` | A | `HAS_ST` (`:105`-`:109`) is set once at import, so a caller that imports the module and then turns the mode on keeps a stale `True`. The unit replaces it with a call-time check, `_st_available()`: false when `stub_active()`, otherwise `importlib.util.find_spec("sentence_transformers") is not None`, which does not import the package. All four readers use it: `_get_st_model` (`:498`), the legacy cosine path (`:586`, the second `_get_st_model` caller), the `tier3.available` flag (`:1142`) and the gate (`:1151`). The module-level import at `:105` is removed; the only import is the one inside `_get_st_model` (`:501`), reached only when `_st_available()` is true. Under the mode, `_get_st_model` returns `None` before importing and every `tier3` field equals the absent-dependency run, however the mode was set. Importing `variance_audit` (and so `manuscript_audit`) imports no model library in either mode. The existing test that patches `HAS_ST` (`plugins/setec-voiceprint/scripts/tests/test_pipeline_model_wiring.py:233`) patches `_st_available` instead. |
| S3 | `plugins/setec-voiceprint/scripts/setec/surfaces/edit_magnitude_audit.py:98` `default_load_model` | tokenizer `:133`, regression classifier `:135` from an operator checkpoint | R | Refuse with `EditMagnitudeModelError` before the `transformers` import at `:121`. The CLI's existing handler prints it and exits 3. The uncalibrated path (no `--model`) is model-free and unaffected. |
| S4 | `plugins/setec-voiceprint/scripts/setec/surfaces/biber_features.py:412` `_try_load_real_tagger` (*new*) | Neurobiber tokenizer and classifier `:374`/`:375` | A | Return `None` before the torch import. The CLI's `missing_dependency` abstention at `:325` follows, its reason naming the mode. |
| S5 | `plugins/setec-voiceprint/scripts/period_ruler.py:1301` `_load_scorers` (*new*) | Chronologic date and authenticity models `:1258`/`:1259`, `:1286`/`:1287` | A | Return `None` before the torch import. The CLI's `missing_dependency` error at `:1371` follows, its reason naming the mode. Rows that carry precomputed scores never reach the loader and still run. |
| S6 | `plugins/setec-voiceprint/scripts/setec/surfaces/rewriting_invariance_audit.py:219` `_api_rewrite_fn` | Anthropic client `:236` | R | Raise `RewriteError` before the SDK import at `:228`. Today the CLI builds the rewrite function at `:455`, outside its `RewriteError` handler, so a construction error is a traceback; the unit brings construction inside the handler so the refusal exits 1 with the existing `Rewrite backend error` prefix. |
| S7 | `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:707` `cmd_submit`, `:727` `cmd_collect` | Anthropic batch clients `:713`, `:736` | R | Raise `AtlasError` before the SDK import. `main` already reports it as `refused:` and exits 2. |
| S8 | `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:888` `cmd_headless` (*new*) | a `claude` CLI subprocess (`:901` version probe, `:949` per request) | R | Raise `AtlasError` before resolving or running the executable. |
| S9 | `plugins/setec-voiceprint/scripts/replication/stages/a1_prompt_extraction.py:111` `_build_api_call` | Anthropic `:125`, OpenAI `:154`, Gemini `:184` (Gemini is *new*) | R | Raise the module's `JudgeError` before any SDK import. `main` builds the judge at `:246`, outside the per-story handler; the unit makes the refusal exit non-zero with one message naming the mode, before any story is read. The `mock` judge still runs. |
| S10 | the `import torch` install probe in `main` of three surprisal launchers (*new*): `plugins/setec-voiceprint/scripts/setec/surfaces/fast_detect_curvature.py:674`, `plugins/setec-voiceprint/scripts/setec/surfaces/specdetect_audit.py:874`, `plugins/setec-voiceprint/scripts/setec/surfaces/structural_shuffle_audit.py:703` | an import of `torch`, before `SurprisalBackend` is built (`:690`, `:898`, `:730`); none has `json_delivery`, so a direct launch never meets the dispatcher refusal | R | Check `stub_active()` immediately before each probe. Under the mode, `main` refuses through its existing `SurprisalBackendError` handler (`backend construction failed`, `:697`, `:905`, `:737`, exit 3), with the message `SurprisalBackend._load` raises. The text is defined once in `surprisal_backend` and used by `_load` and the three launchers, so all four surprisal launchers name the mode the same way. Today the three exit 2 with the missing-tier hint on a machine without torch and import torch on a machine with it. `structural_shuffle_audit` keeps its torch-free scorer validation first, so an invalid scorer still exits 3 with its own message. |
| S11 | `plugins/setec-voiceprint/scripts/setec/surfaces/dependency_check.py:557` `check_python_dep` (*new*) | `importlib.import_module` at `:560` of each dependency, among them `transformers` (`:400`, `:487`), `torch` (`:423`) and `sentence_transformers` (`:438`) | A | Under the mode, a dependency whose `import_name` is in `MODEL_MODULES` is reported exactly as a missing one (`installed: false`, `version: null`), before the import, with `error` naming the mode. This matches the dispatcher, which already treats those modules as absent under the mode. Other dependencies are probed as today. |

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
- Corpus fetchers and acquirers (`acquire_*`, `fetch_raid`, `fetch_aitdna`, `fetch_mage`,
  `fetch_pangram_editlens`, `storyscope_atlas fetch`) download data, not models; their
  `huggingface_hub` and `boto3` imports are dataset clients. They are outside the backend
  mode.

### Import accounting

Every search-2 hit in production code, and where it is covered:

| Hits | Covered by |
|---|---|
| `plugins/setec-voiceprint/scripts/setec/core/surprisal_backend.py:226` (`_resolve_dtype`), `:336` (`_select_device`), `:368`, `:497`, `:531`, `:671`, `:771` | the mode check at `:362` in `_load`: `_resolve_dtype` and `_select_device` are called only from `_load` (`:402`, `:395`) in production, and the scoring methods call `_load` first. `calibrate_thresholds.py:1291` also calls `_resolve_dtype` (out of the table, above). |
| `plugins/setec-voiceprint/scripts/setec/core/embedding_backend.py:123` (`_resolve_dtype`), `:255`, `:334` | the mode check at `:249` in `_load`; `_resolve_dtype` is called only from `_load` (`:280`). |
| `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:264`, `:296`, `:327` | the mode check at `:219` in `make_api_judge`, the only caller of `_provider_setup` |
| `plugins/setec-voiceprint/scripts/setec/core/judge_backends.py:160` (`SETEC_HOST_JUDGE`, an `import_module` of an operator-named module), `:175` (`SETEC_HOST_JUDGE_CMD`, an operator command run as a subprocess, typically a model CLI) | the same mode check at `:219`: both are in `_resolve_host_judge`, whose only production caller is the `agent_host` branch of `_provider_setup` (`:365`) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/period_lm_contrast.py:212`/`:213`, `plugins/setec-voiceprint/scripts/setec/surfaces/meaning_preservation.py:147` | their existing local checks (§1.1) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/voice_fingerprint.py:209`/`:210`, `:277`, `:333`/`:334`, `:425`/`:426`, `:501`/`:502`, `:569`, `:587` | S1 (the encoder `_load`s run only after `_load_encoder`; `:569` and `:587` are in it) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/variance_audit.py:105`, `:501` | S2 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/edit_magnitude_audit.py:121`, `:167` | S3 (`:167` is the scorer, reached only with a model `default_load_model` returned) |
| `plugins/setec-voiceprint/scripts/setec/surfaces/biber_features.py:370`/`:371`, `:422`/`:423` | S4 |
| `plugins/setec-voiceprint/scripts/period_ruler.py:1254`/`:1255`, `:1282`/`:1283`, `:1304`/`:1305` | S5 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/rewriting_invariance_audit.py:228` | S6 |
| `plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:710`, `:734` | S7 |
| `plugins/setec-voiceprint/scripts/replication/stages/a1_prompt_extraction.py:120`, `:149`, `:173` | S9 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/fast_detect_curvature.py:674`, `plugins/setec-voiceprint/scripts/setec/surfaces/specdetect_audit.py:874`, `plugins/setec-voiceprint/scripts/setec/surfaces/structural_shuffle_audit.py:703` | S10 |
| `plugins/setec-voiceprint/scripts/setec/surfaces/dependency_check.py:560` | S11 |
| `plugins/setec-voiceprint/scripts/calibration/calibrate_thresholds.py:708`, `:782`; `plugins/setec-voiceprint/scripts/calibration/_bakeoff_provenance.py:115`; `plugins/setec-voiceprint/scripts/calibration/train_edit_magnitude.py:194`/`:195` | out of the table (above) |

Not hits:

- `plugins/setec-voiceprint/scripts/setec/contract/capabilities.py:206` calls `find_spec`
  on top-level names, which locates a package without importing it.
- `plugins/setec-voiceprint/scripts/setec/core/textprims.py:189` imports an owner module
  from its fixed `PRIMITIVES` table, none of which is a model library.
- Every HTTP call in production code fetches data, not a model response: the
  `storyscope_atlas fetch` Gutenberg download
  (`plugins/setec-voiceprint/scripts/setec/calibration/storyscope_atlas.py:244`) and the
  corpus fetchers and acquirers listed above. No production module names a model API host.
- The other subprocess calls run `git`, `icacls` or `curl`, or launch a SETEC script as a
  child: the dispatcher (`plugins/setec-voiceprint/scripts/setec_run.py:196`), the consumer
  client (`plugins/setec-voiceprint/scripts/setec/consumer_client.py:574`), the replication
  driver (`plugins/setec-voiceprint/scripts/replication/pipeline.py:174`, which launches
  S9's `a1_prompt_extraction`), the external-mirror workflow
  (`plugins/setec-voiceprint/scripts/setec/external_mirror/workflow.py:49`) and the Gmail
  author pipeline
  (`plugins/setec-voiceprint/scripts/setec/surfaces/gmail_author_pipeline.py:216`). None
  passes `env=`, so the child inherits the mode and the child's own site applies it.

### What each route reaches

Routing S1 also covers every production caller of `_load_encoder`:

- `plugins/setec-voiceprint/scripts/setec/surfaces/cosine_explanation.py:243`, whose
  `VoiceFingerprintError` handler at `:254` becomes its `missing_dependency` envelope;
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
| **LAPD** (minimum alpha, blocked) | none: no capability, script or surface exists (VP-APP-1) | unknown | none yet | nothing | anything; hermetic coverage must never be cited as LAPD coverage |
| **Core** | the 89 `core` and 7 `spacy` card-tier entries, such as `voice_distance` and `punctuation_cadence_audit` | spaCy `en_core_web_sm` only | none needed | exact real envelopes, as the CB-6 cases already pin, with spaCy-dependent fields normalized or switched off | outputs that depend on the installed spaCy model version |
| **Other style encoders** | `voice_fingerprint --model styledistance` (MIT, about 249 MB); `wegmann`, `star` (no license tag); `muar` (no public checkpoint) | per encoder | S1 | the same refusal as LuAR | anything about the encoder; readiness and licensing stay VP-APP-1's |
| **Sentence embeddings** | `semantic_trajectory_audit`, `intrinsic_dimension_audit`, `meaning_preservation`, `external_mirror_workflow`, `variance_audit --embedding-model`, and the legacy MiniLM Tier 3 | per model; default `mxbai` | `EmbeddingBackend._load` (built), plus S2 | refusal; for S2, a Tier 3 result identical to a machine without `sentence_transformers` (a real TF-IDF cosine when scikit-learn is present) | any embedding cosine |
| **Local classifier checkpoints** | `biber_features` (Neurobiber), `period_ruler` (Chronologic), `edit_magnitude_audit --model`, `period_lm_contrast`, `meaning_preservation` (MIS) | per checkpoint | S3, S4, S5; the last two already check locally | abstention or refusal; real results on precomputed-score inputs | any classifier output |
| **Live API** (not offline) | the 12 `api_llm` entries in live-judge mode, `rewriting_invariance_audit`, the storyscope and replication operator tools | none local | judge factory (built), S6 to S9 | refusal; that `mock` and `manifest` judges run and give their real deterministic output | any judgment a live model would give |

A future LAPD capability routes its construction site through §1 under rule R in its
first build. Its spec should say so; this card does not register or implement it.

## 4. Acceptance checks

Each check runs against real behavior. Test files are under
`plugins/setec-voiceprint/scripts/tests/`.

1. **No model library is touched.** A new subprocess test in `test_hermetic_backends.py`
   runs the direct launchers below from a foreign cwd with the mode on and `PYTHONPATH`
   set to a directory of poison packages: `torch`, `transformers`,
   `sentence_transformers`, `anthropic`, `openai`, `google.genai` and
   `mutual_implication_score`. `google.genai` ships as a `genai` package inside a `google` directory
   that has no `__init__.py` of its own (a namespace portion), so only `google.genai` is poisoned and an
   unrelated `google.*` import (such as `google.protobuf`) is unaffected. Each poison
   package records its own dotted name (`google.genai` for that one) in a marker file
   when imported, then raises `ImportError`. The test fails if any marker exists after a
   run, so a site that swallows the error (S2's `except Exception`) is still caught. For
   S8, `--claude` points at a poison executable that writes the same marker. Expected
   results:

   | Launcher and input (synthetic text only) | Expected |
   |---|---|
   | `voice_fingerprint.py <file>` | exit 3, stderr names the mode |
   | `cosine_explanation.py <file> --comparison <file>` | `missing_dependency` envelope, reason names the mode |
   | `crosslingual_voice_distance.py <file> --baseline-dir <dir> --lang en --encoder muar --json` | exit 0; encoder block `available: false`, note names the mode |
   | `variance_audit.py <file> --no-tier2 --json` | exit 0; `tier3` equals the run with `sentence_transformers` absent |
   | `setec_run.py manuscript_audit` on the CB-6 `manuscript` case input (the dispatcher passes the environment through) | equals `tools/zero_install_cases/manuscript.json` under that case's normalization |
   | `edit_magnitude_audit.py <file> --model <dir>` | exit 3, stderr names the mode |
   | `biber_features.py <file> --json` | `missing_dependency` envelope, reason names the mode |
   | `period_ruler.py` on candidates without precomputed scores | `missing_dependency` error, reason names the mode |
   | `rewriting_invariance_audit.py <file> --judge <model>` (at least the length floor) | exit 1, `Rewrite backend error` naming the mode |
   | `storyscope_atlas` `submit`, `collect`, `headless` on a synthetic run directory | exit 2, `refused:` naming the mode |
   | `a1_prompt_extraction.py --judge anthropic\|openai\|gemini` | non-zero exit, one message naming the mode, no output rows |
   | `fast_detect_curvature.py <file>`, `specdetect_audit.py <file>`, `structural_shuffle_audit.py <file>` (a valid scorer) | exit 3, `backend construction failed` with the same mode message as `surprisal_audit.py <file>` on the same input |
   | `dependency_check.py --json` | exit as today; `torch`, `transformers` and `sentence_transformers` reported `installed: false`, `error` naming the mode; other dependencies as on that machine |

   Exact flag spellings are confirmed against each parser at build time. Each unit adds
   the rows for its sites.

   S2 also gets an in-process test, because the subprocess rows set the mode before
   import. The test makes `sentence_transformers` look installed with a recording fake
   (findable, so the result does not depend on the machine), imports `variance_audit`
   with the mode off, then sets the mode in the environment and runs the Tier 3 path. It
   fails if the fake was imported or constructed, or if `tier3` differs from the
   absent-dependency result. Against today's import-time `HAS_ST` it fails: the module
   imports the fake at load and the legacy path constructs it.
2. **Mode off is unchanged.** For each routed site, one test with the mode off shows the
   existing path still reaches construction: the poison marker *is* written, or the
   existing fake-SDK tests in the suite still pass unmodified.
3. **CB-6 coverage holds.** `tools/check_zero_install.py` passes with
   `PENDING_CONSUMERS` still empty and every checked-in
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

One draft constituent per unit, per AGENTS.md § Draft-first integration trains:

1. `setec.core.hermetic` and the six existing reads switched to it (§1.1); the
   poison-package harness from check 1, with rows for the already-covered direct
   launchers (`semantic_trajectory_audit.py`, `surprisal_audit.py`); S10, the three
   surprisal launcher probes, with their rows (they share `surprisal_audit`'s message).
2. S1, `voice_fingerprint._load_encoder`, with the LuAR, `cosine_explanation` and
   crosslingual rows.
3. S2, `variance_audit` Tier 3, `_st_available()` and the removed module-level import,
   with the variance and manuscript rows and the in-process test.
4. S3 to S5, the local checkpoints; S11, `dependency_check`.
5. S6 to S9, the provider clients and the headless CLI; then the amendment's §2 closes
   and CB-13 moves to review.

The card is done when the §2 table here has no unrouted row and check 1 passes for every
row.

## Non-goals

- Real-model inference, a hardware measurement, or any claim about model outputs.
- Model packaging, pack verification, the offline app or its usability (VP-APP-1), the
  handbook (VP-HBK-1) or the videos (VP-VID-1).
- Registering, implementing or describing LAPD as available.
- Fake or stub results under the mode, in production code or in a consumer case.
- New capabilities, surfaces, schema fields or envelope changes, and any change with the
  mode off.
- Network isolation for corpus fetchers and acquirers.
- Paid experiments, provider calls, or sending any private text anywhere.
- Capability promotion or calibration.

## Open questions

1. **Message wording for rule A reasons.** Proposed: append
   `(setec_hermetic_backend=stub)` to the existing reason, so the absent-path text stays
   recognizable. The alternative is a separate reason naming only the mode, as the
   dispatcher does.
2. **Operator tools.** S7 to S9 are operator-side research tools no consumer calls.
   Routing them is cheap and closes the inventory; the owner may instead mark them
   out of scope for the app and leave them as documented exceptions.
3. **`dependency_check` under the mode (S11).** Proposed: report the model libraries as
   absent, as the dispatcher does, so the survey is the same on every machine and imports
   nothing. The alternative is to exempt it as an environment survey that must describe
   the real machine; that leaves one production path that imports `torch` under the mode,
   and the Goal would name it as an exception.
