"""Compare windows 1 and 12 of Hamilton 70. Print the untouched CLI envelope."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "plugins/setec-voiceprint/scripts"
EXAMPLES = ROOT / "docs/handbook/examples"
sys.path.insert(0, str(SCRIPTS))
from semantic_trajectory_audit import split_windows
from cosine_explanation import _named_features


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true",
                        help="non-production replay using the stored pair cosine")
    args = parser.parse_args()
    source = EXAMPLES / "federalist_luar_inputs/drafts/same_author_hamilton_70.txt"
    windows = split_windows(source.read_text(encoding="utf-8"), "paragraph")
    pair = [windows[0], windows[11]]
    with tempfile.TemporaryDirectory() as folder:
        for name, passage in zip(("first.txt", "twelfth.txt"), pair):
            Path(folder, name).write_text(passage, encoding="utf-8")
        flags = ["--comparison", "twelfth.txt"]
        if args.replay:
            path = EXAMPLES / "voice_fingerprint_federalist_hamilton70_single.json"
            results = json.loads(path.read_text(encoding="utf-8"))["results"]
            assert results["mode"] == "single" and results["n_windows"] == len(windows)
            # _pairwise_cosines visits (0,1), (0,2), ... (0,11) at index 10.
            left, right = map(_named_features, pair)
            data = {"cosine": results["per_window"][10],
                    "features": {k: [v, right[k]] for k, v in left.items() if k in right}}
            Path(folder, "pair.json").write_text(json.dumps(data), encoding="utf-8")
            flags = ["--inputs-json", "pair.json"]
        subprocess.run([sys.executable, str(SCRIPTS / "cosine_explanation.py"),
                        "first.txt", *flags, "--json"], cwd=folder, check=True)


if __name__ == "__main__":
    main()
