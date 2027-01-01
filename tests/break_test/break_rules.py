"""Break the rules one at a time and see whether the tests notice.

    python tests/break_test/break_rules.py

Each entry in breaks.json replaces one piece of text in a copy of the code. The copy is then tested
twice: once with the hand-written cases alone, once with every test. A break that no test notices is
a hole in the tests. Results go to results.json next to this file; first_run.json keeps the first count.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
BY_HAND = ("tests.test_sample", "tests.test_rules", "tests.test_files")
RANDOM = ("tests.test_properties", "tests.test_second_version")
WORKERS = max(1, min(8, (os.cpu_count() or 2) // 2))


def noticed(folder: Path, modules: tuple) -> bool:
    command = [sys.executable, "-W", "ignore", "-m", "unittest", "-f", *modules]
    done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=600)
    if "Ran 0 tests" in done.stderr or "Ran " not in done.stderr:
        raise RuntimeError(f"The tests did not start:\n{done.stderr[-2000:]}")
    return done.returncode != 0


def copy_code(folder: Path) -> Path:
    target = folder / "copy"
    target.mkdir()
    for name in ("unbilled_jobs", "tests", "examples"):
        shutil.copytree(ROOT / name, target / name, ignore=shutil.ignore_patterns("__pycache__"))
    return target


def try_break(entry: dict) -> dict:
    with tempfile.TemporaryDirectory() as keeper:
        folder = copy_code(Path(keeper))
        path = folder / "unbilled_jobs" / entry["file"]
        code = path.read_text(encoding="utf-8")
        if code.count(entry["old"]) != 1:
            raise ValueError(f"{entry['name']}: the text to replace is found {code.count(entry['old'])} times")
        path.write_text(code.replace(entry["old"], entry["new"]), encoding="utf-8", newline="\n")
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
        by_hand = noticed(folder, BY_HAND)
        return {"name": entry["name"], "from": entry["from"], "by_hand": by_hand, "by_any": by_hand or noticed(folder, RANDOM)}


def main() -> int:
    breaks = json.loads((HERE / "breaks.json").read_text(encoding="utf-8"))
    names = [entry["name"] for entry in breaks]
    if len(set(names)) != len(names):
        raise ValueError("Two breaks have the same name.")
    with tempfile.TemporaryDirectory() as keeper:
        folder = copy_code(Path(keeper))
        if noticed(folder, BY_HAND + RANDOM):
            print("The tests fail on the unbroken code. Fix that first.")
            return 1
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(try_break, breaks))
    for result in results:
        if not result["by_any"]:
            print(f"MISSED  {result['name']}")
    summary = {}
    for source in sorted({result["from"] for result in results}):
        group = [result for result in results if result["from"] == source]
        summary[source] = {
            "breaks": len(group),
            "noticed_by_hand_written_cases": sum(result["by_hand"] for result in group),
            "noticed_by_any_test": sum(result["by_any"] for result in group),
        }
    text = json.dumps({"summary": summary, "breaks": results}, indent=1)
    (HERE / "results.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
