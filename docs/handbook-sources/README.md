# Offline Voiceprint handbook

This is a draft for VP-HBK-1. The [two original entries and five reviewed concept pages](../handbook/README.md) remain source material. This folder adds the reading chapters, other entries, public example inputs and run records. The [original build plan](../handbook/BUILD-PLAN.md) describes the earlier pilot. The [handbook spec](../../specs/vp-offline-handbook.md) defines the full target.

## Read it

From the repository root, in a Python environment with the build dependencies installed, run the following commands.

```sh
python3 -m pip install -r requirements-handbook.txt
python3 tools/build_handbook.py
python3 tools/build_handbook.py --check
python3 tools/check_docs_freshness.py
```

Open **`build/handbook/index.html`** directly. Copy the whole directory to move it. No server, package manager, model, live judge or network connection is needed for reading. The app can link to `handbook/<id>.html#<id>` or `handbook/signals.html#<encoded glossary path>`. Browser search uses local scripts. Turning JavaScript off leaves the directory and links available.

Use `--output PATH` on both builder commands to select another dedicated directory. The build refuses unrelated HTML in that directory. Use a fresh output directory after a page is retired. No generated files are committed. The version comes from the plugin metadata, while the examples retain their run versions.

## Evidence and limits

Open **Evidence gaps** in the book for the current, linked list of missing runs, outputs with no license, and limited demonstrations. Every page is a guide, not a promise that its tool runs in the app. The two blocked tools, `confounder_audit` and `voice_validation_harness`, retain the registry’s reasons. LAPD is registered and measured. Packaging-time license re-checks, the runtime pin and disconnected acceptance remain open. There is no alpha sign-off.

The [reproduction notes](chapters/examples.md) describe public inputs, manual annotations and measured resource use. Runs in `evidence/` preserve selected output fields, warnings and the complete claim license. The drift monitor supplies a rendered license. The [LuAR replay](cosine.py) preserves the whole envelope from a precomputed pair. It measures the named features from public text, using the exact cosine stored to six decimals in the original single-document run. Its status is injected and non-production. Reproduce with `python3 docs/handbook-sources/cosine.py --replay` without the parser installed. Omit `--replay` only with the LuAR dependencies and cache staged for local inference. Verify both `available` and `results.inputs_source` before interpreting a computed run.

Run coverage applies to the documented example mode only. The build makes no claim of complete model or hardware measurements, universal offline execution, distribution rights, real-time API judge testing, or video availability. The chapter cites the repository’s existing PC and Mac measurements. The packaging and browser tests here are separate from the app’s hardware trials.

## Maintain it

- Add a Markdown file named for each new public capability in `entries/`, or `operators/` for acquisition, setup and hygiene. Start with a question as the level-one heading and write the interpretation or operator notes below. A non-envelope example can follow a `## Worked example` heading.
- Use the existing capability fragment for metadata. The builder uses the canonical manifest loader and dependency declarations. The glossary metadata lines supply signal anchors, polarity, status and provenance. No second tool catalog or license table is maintained.
- Add a measured run excerpt in `evidence/<id>.json` for an analysis. Include command arguments, script version, selected values with their exact field names, warnings and the full claim license from that same invocation. Use public-domain or synthetic inputs only. Check the actual output against the notes before review.
- The freshness command checks public coverage in both directions. The builder’s `--check` independently compares a bundle against a new render. Neither can certify the scientific interpretation.
- Run `python3 -m pytest plugins/setec-voiceprint/scripts/tests/test_offline_handbook.py -q`. For browser checks install Python Playwright and set `HANDBOOK_CHROMIUM` to a local Chromium headless executable that allows file URLs. The test also recognizes `chromium-headless-shell` on PATH.

Documentation follows [LICENSE-docs](../../LICENSE-docs). The app viewer and publication are separate work.
