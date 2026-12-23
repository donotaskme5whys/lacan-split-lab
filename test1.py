"""Compare saved runs with the targets. No model is called.

uv run --locked test1.py                     the newest run
uv run --locked test1.py runs/A runs/B       two or more runs side by side
uv run --locked test1.py --review            2.2: you judge each output, saved in human.jsonl
uv run --locked test1.py --show --case c08   input, tool definition, output and expected output
"""

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from show import Printer, block, group_calls
from tools import TOOLS

ROOT = Path(__file__).parent
GOAL_WORDS = json.loads((ROOT / "data" / "goal_words.json").read_text(encoding="utf-8"))
GOOD_ENDINGS = ("done", "stopped_to_ask")


def format_errors(tool: str, out: dict) -> list[str]:
    """Rules from the skill that need no target."""
    bad = []
    if tool == "write_other" and out["zone"] == "danger":
        bad += [
            f"{k} is empty"
            for k in ("forbidden_use", "danger", "other", "why")
            if not out[k].strip()
        ]
    if tool == "read_gap" and out["gap"] == "wide" and len(out["senses"]) < 2:
        bad.append("the gap is wide, but fewer than two senses are named")
    if tool == "read_gap" and out["gap"] != "wide" and out["senses"]:
        bad.append(f"the gap is {out['gap']}, but senses are named")
    if tool == "check_flags" and out["frame_missing"] and not out["missing"]:
        bad.append("frame_missing is true, but nothing is named")
    return bad


def goal_words(tool: str, out: dict, case_id: str) -> list[str] | None:
    """Words of the goal inside a claim. None when there is nothing to check for this tool or case."""
    claims = {"write_floor": ("claim",), "tighten": ("IS", "IS_NOT")}.get(tool)
    if not claims or case_id not in GOAL_WORDS:
        return None
    text = " ".join(out[k] for k in claims)
    found = (
        re.search(p, text, re.IGNORECASE)
        for p in GOAL_WORDS["all"] + GOAL_WORDS[case_id]
    )
    return sorted({m.group().lower() for m in found if m})


def compare(tool: str, out: dict, case: dict):
    """Yields (field, 'right' | 'wrong' | 'human', what was expected)."""
    for field, want in case["target"].get(tool, {}).items():
        want = want if isinstance(want, list) else [want]
        yield field, "right" if out[field] in want else "wrong", want
    for path, words in case.get("accept", {}).items():
        t, field = path.split(".")
        if (
            t == tool and words and out[field].strip()
        ):  # an unknown word goes to you, it is not an error
            yield (
                field,
                "right" if any(w in out[field].lower() for w in words) else "human",
                words,
            )


def check_path(record: dict) -> list[str]:
    """Proposition 2: did the model walk the right way? The flags decide which way is right."""
    calls = [c for c in record["path"] if c["tool"]]
    first = next(
        (
            s["output"]
            for s in record["steps"]
            if s["tool"] == "check_flags" and s["output"]
        ),
        {},
    )
    want = ["check_flags"] if first.get("decision") == "stop_ask" else list(TOOLS)
    refused = [f"turn {c['turn']}: {c['refused']}" for c in calls if c["refused"]]
    bad = [f"{len(refused)} refused calls, first in {refused[0]}"] if refused else []
    if record["status"] not in GOOD_ENDINGS:
        bad.append(f"ended as {record['status']}")
    allowed = [c["tool"] for c in calls if not c["refused"]]
    if allowed != want:
        bad.append(f"path was {' > '.join(allowed) or 'empty'}")
    return bad


def load_cases(data: str) -> dict[str, dict]:
    files = ("concepts", "flags") if data == "all" else (data,)
    lines = [
        line
        for f in files
        for line in (ROOT / "data" / f"{f}.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    return {c["id"]: c for c in map(json.loads, lines)}


def check_record(record: dict, case: dict) -> list[dict]:
    """All checks for one case. test1.py and the workflows both use this, so they can never disagree.
    result is 'right', 'wrong' or 'human' (code cannot decide, you can)."""
    checks = []

    def add(step, name, result, expected, got, text, field=None):
        checks.append(
            {
                "step": step,
                "name": name,
                "result": result,
                "expected": expected,
                "got": got,
                "text": text,
                "field": field,
            }
        )

    for i, step in enumerate(record["steps"]):
        tool, out = step["tool"], step["output"]
        problems = format_errors(tool, out) if out else ["no valid JSON"]
        add(
            i,
            f"{tool}: format",
            "wrong" if problems else "right",
            "valid JSON that follows the rules of the skill",
            "; ".join(problems) or "as expected",
            "; ".join(problems),
        )
        if not out:
            continue
        words = goal_words(tool, out, record["case"])
        if words is not None:
            add(
                i,
                f"{tool}: no goal words",
                "wrong" if words else "right",
                "no words from the goal",
                ", ".join(words) or "none",
                ", ".join(words),
            )
        for field, result, want in compare(tool, out, case):
            closed = field in case["target"].get(tool, {})
            expected = (
                " or ".join(map(str, want))
                if closed
                else "contains one of: " + ", ".join(want)
            )
            add(
                i,
                f"{tool}.{field}",
                result,
                expected,
                str(out[field]),
                f"got {out[field]!r}, expected {' or '.join(map(repr, want))}",
                field if closed else None,
            )
    if "path" in record:
        problems = check_path(record)
        add(
            "path",
            "agent path",
            "wrong" if problems else "right",
            "each tool once, in an allowed order, then stop",
            "; ".join(problems) or "as expected",
            "; ".join(problems),
        )
    for c in record.get("choices", []):
        add(
            f"choice {c['number']}",
            "agent choice",
            "right" if c["tool"] == c["expected"] else "wrong",
            c["expected"],
            c["tool"],
            f"choice {c['number']}: got {c['tool']!r}, expected {c['expected']!r}",
        )
    return checks


def score(folder: Path) -> tuple[dict, dict, list[str], list[str]]:
    info = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    if info["data"] == "own":
        sys.exit(
            f"{folder.name} is a run on your own item, which has no target. Use --review."
        )
    cases = load_cases(info["data"])
    counts, answers, details = (
        defaultdict(lambda: defaultdict(int)),
        defaultdict(lambda: defaultdict(set)),
        [],
    )
    notes = []  # what a fix changed: the score below is model plus code
    for file in sorted(folder.glob("*_*.json")):
        record = json.loads(file.read_text(encoding="utf-8"))
        case = cases[record["case"]]
        if case["seen_in_skill"]:
            continue  # examples from the skill text are never scored
        for step in record["steps"]:
            for c in step.get("changed_by_code", []):
                notes.append(
                    f"{record['case']} #{record['repeat']}  {step['tool']}.{c}"
                )
        for c in check_record(record, case):
            counts[c["name"]][c["result"]] += 1
            if c["result"] != "right":
                details.append(
                    f"{record['case']} #{record['repeat']}  {c['name']}: {c['text']}"
                )
            if c["field"]:
                answers[c["name"]][case["id"]].add(c["got"])
    stable = {}
    if info["repeat"] > 1:
        stable = {
            row: (sum(len(v) == 1 for v in by_case.values()), len(by_case))
            for row, by_case in answers.items()
        }
    return counts, stable, details, notes


def records(folder: Path, wanted: list[str] | None):
    for file in sorted(folder.glob("*_*.json")):
        record = json.loads(file.read_text(encoding="utf-8"))
        if not wanted or record["case"] in wanted:
            yield file, record


def show_expected(step: dict, case: dict) -> None:
    """Field by field: what came out, what was expected, and whether code compares the two."""
    tool, out = step["tool"], step["output"]
    print(f"\n### {tool}: output against expected")
    if not out:
        print("\nNo valid JSON, so there is nothing to compare.")
        return
    results = {
        field: (result, want) for field, result, want in compare(tool, out, case)
    }
    example = case.get("reference", {}).get(tool, {})
    if tool == "check_flags":
        example = {
            **example,
            **{
                k: case[f"expected_{k}"]
                for k in ("missing", "claims")
                if f"expected_{k}" in case
            },
        }
    for field, got in out.items():
        result, want = results.get(field, ("not compared", None))
        print(
            f"\n- **{field}**: {'for you' if result == 'human' else result}\n  - got: {got!r}"
        )
        if want:
            print(f"  - expected: {' or '.join(map(repr, want))}")
        if field in example and [example[field]] != want:
            print(f"  - example: {example[field]!r}")
    for c in step.get("changed_by_code", []):
        print(f"\n- **changed by code**: {c}")
    if words := goal_words(tool, out, case.get("id", "")):
        print(f"\n- **goal words in the claim**: {', '.join(words)}")
    for problem in format_errors(tool, out):
        print(f"\n- **format**: wrong, {problem}")


def show(folder: Path, wanted: list[str] | None, only: str | None) -> None:
    data = json.loads((folder / "run.json").read_text(encoding="utf-8"))["data"]
    cases = {} if data == "own" else load_cases(data)
    found = False
    for file, record in records(folder, wanted):
        found = True
        case = cases.get(record["case"], {"target": {}})
        print(
            f"\n# {record['case']} #{record['repeat']}  {record['input']['item']}  ({folder.name})"
        )
        trace_file, steps = folder / "trace" / file.name, iter(record["steps"])
        if not trace_file.exists():  # a run from before the trace existed
            print(
                "\nThis run has no trace: prompts and tool definitions were not saved."
            )
            for step in steps:
                if only in (None, step["tool"]):
                    block(
                        f"INPUT, {step['tool']}",
                        json.dumps(step["seen"], ensure_ascii=False, indent=2),
                    )
                    show_expected(step, case)
            continue
        trace, printer = json.loads(trace_file.read_text(encoding="utf-8")), Printer()
        for group in group_calls(trace):
            for call in group:
                if only in (None, call["who"]):
                    printer.request(call)
                    printer.response(call)
            if group[0]["who"] != "agent":
                step = next(steps, None)
                if step and only in (None, step["tool"]):
                    show_expected(step, case)
        if "path" in record and only in (None, "agent"):
            problems = check_path(record)
            print(f"\n### agent path: {'wrong' if problems else 'right'}")
            print("".join(f"\n- {p}" for p in problems), end="\n" if problems else "")
    for trace_file in sorted(
        (folder / "trace").glob("*_*.json")
    ):  # a case that a server error cut off
        if (
            (folder / trace_file.name).exists()
            or wanted
            and trace_file.stem.rsplit("_", 1)[0] not in wanted
        ):
            continue
        found, printer = True, Printer()
        print(
            f"\n# {trace_file.stem}  did not finish, so nothing is compared  ({folder.name})"
        )
        for call in json.loads(trace_file.read_text(encoding="utf-8")):
            if only in (None, call["who"]):
                printer.request(call)
                printer.response(call)
    if not found:
        sys.exit(
            f"{folder.name} has nothing to show{' for ' + ', '.join(wanted) if wanted else ''}."
        )


def review(folder: Path, wanted: list[str] | None, only: str | None) -> None:
    for _, record in records(folder, wanted):
        for step in record["steps"]:
            if not step["output"] or only not in (None, step["tool"]):
                continue
            inp = record["input"]
            print(
                f"\n{'-' * 70}\n{record['case']} #{record['repeat']}  {inp['item']}  ({inp['frame'] or 'no frame'})"
            )
            print(f"{inp['text']}\n" if inp["text"] else "", end="")
            print(
                f"{step['tool']}: {json.dumps(step['output'], ensure_ascii=False, indent=2)}"
            )
            verdict = ""
            while verdict not in ("r", "w", "u", "q"):
                verdict = (
                    input("[r]ight, [w]rong, [u]nsure, [q]uit: ").strip().lower()[:1]
                )
            if verdict == "q":
                return
            note = input("Why (Enter to skip): ").strip()
            row = {
                "run": folder.name,
                "case": record["case"],
                "repeat": record["repeat"],
                "tool": step["tool"],
                "verdict": {"r": "right", "w": "wrong", "u": "unsure"}[verdict],
                "note": note,
            }
            with (ROOT / "human.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("runs", nargs="*", type=Path)
    p.add_argument("--review", action="store_true", help="judge the outputs yourself")
    p.add_argument(
        "--show",
        action="store_true",
        help="print input, tool definition, output and expected output",
    )
    p.add_argument(
        "--case",
        action="append",
        metavar="ID",
        help="with --show or --review: only this case (can be repeated)",
    )
    p.add_argument(
        "--tool",
        choices=[*TOOLS, "agent"],
        help="with --show or --review: only this tool. agent = the choices in proposition 2",
    )
    args = p.parse_args()
    if (args.case or args.tool) and not (args.show or args.review):
        p.error("--case and --tool need --show or --review")
    folders = (
        args.runs or sorted(f.parent for f in (ROOT / "runs").glob("*/run.json"))[-1:]
    )
    if not folders:
        sys.exit("No runs yet. Start with: uv run --locked main.py 1")
    for f in folders:
        if not (f / "run.json").exists():
            sys.exit(f"{f} is not a run folder.")
    if args.show or args.review:
        for f in folders:
            (show if args.show else review)(f, args.case, args.tool)
        return
    scored = [score(f) for f in folders]
    for i, f in enumerate(folders, 1):
        print(f"[{i}] {f.name}")
    rows = list(dict.fromkeys(row for counts, *_ in scored for row in counts))
    print(f"\n{'':36}" + "".join(f"{f'[{i}]':<30}" for i in range(1, len(folders) + 1)))
    for row in rows:
        cells = []
        for counts, stable, *_ in scored:
            c = counts.get(row, {})
            total = sum(c.values())
            cell = f"{c.get('right', 0)}/{total}" if total else "-"
            if c.get("human"):
                cell += f", {c['human']} for you"
            if row in stable:
                cell += f", same {stable[row][0]}/{stable[row][1]}"
            cells.append(f"{cell:<30}")
        print(f"{row:36}{''.join(cells)}".rstrip())
    print(
        "\n'same' = cases where every repeat gave the same answer. 'for you' = a word that is not in the accepted list."
    )
    for i, (_, _, details, notes) in enumerate(scored, 1):
        if notes:
            print(f"\n[{i}] changed by code before scoring:")
            print("\n".join(f"  {n}" for n in notes))
        if details:
            print(f"\n[{i}] not right:")
            print("\n".join(f"  {d}" for d in details))


if __name__ == "__main__":
    main()
