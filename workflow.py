"""Workflows 1w and 2w: run the cases, check them, write the reports, and end with an exit code for CI.

Exit code 0: no check failed. 1: at least one check failed. 2: the run itself could not be completed.
"""

import json
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from functools import partial
from pathlib import Path

from openai import APIConnectionError, APIError

from agent_loop import choose_next, run_agent
from pipeline import run_each_tool, run_pipeline
from report import cell, table, verdict, write_case
from runs import ROOT, Problem, run_case, start_run
from test1 import check_record, load_cases


def read_workflow_cases(args) -> tuple[str, list[dict]]:
    """Without --case: the dev cases of both data sets. Case ids are unique, so --case needs no --data."""
    data = args.data or "all"
    cases = list(load_cases(data).values())
    if args.case:
        unknown = set(args.case) - {c["id"] for c in cases}
        if unknown:
            raise Problem(
                f"No such case: {', '.join(sorted(unknown))}. The cases are: {', '.join(c['id'] for c in cases)}"
            )
        return data, [c for c in cases if c["id"] in args.case]
    cases = [c for c in cases if args.split in ("all", c["split"])]
    if not cases:
        raise Problem(f"There are no '{args.split}' cases.")
    return data, cases


def run_workflow(args, model, data: str, cases: list[dict], fixes: str) -> int:
    agent, what = (
        args.proposition == "2w",
        f"{args.proposition} {'every tool separately' if args.tools else 'end to end'}",
    )
    if args.tools:
        run = partial(run_each_tool, choose=choose_next if agent else None)
    else:
        run = run_agent if agent else run_pipeline
    scope = "-".join(c["id"] for c in cases) if args.case and len(cases) <= 3 else data
    label = f"{args.proposition}_{'tools' if args.tools else 'e2e'}{fixes}"
    folder = start_run(
        label, scope, model, cases, what=what, data=data, repeat=args.repeat
    )
    info = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    total = len(cases) * args.repeat
    print(
        f"{what}{' | fixes ' + fixes if fixes else ''} | {model.name} | {info['base_url']} | {len(cases)} cases x {args.repeat}"
    )
    results, stopped = [], ""
    try:
        for case in cases:
            for n in range(1, args.repeat + 1):
                try:
                    record = run_case(folder, model, case, n, run, args.show)
                except APIError as e:  # this case failed, the others can still work
                    record = {
                        "case": case["id"],
                        "repeat": n,
                        "input": case["input"],
                        "seconds": 0,
                        "status": "error",
                        "error": f"{type(e).__name__}: {e}",
                        "steps": [],
                    }
                    if isinstance(e, APIConnectionError):
                        stopped = f"No answer from {info['base_url']}. Check the server: curl -fsS {info['base_url'].rstrip('/')}/models"
                checks = (
                    [] if record["status"] == "error" else check_record(record, case)
                )
                card = write_case(folder, record, model.trace, case, checks, info)
                results.append(
                    {
                        "case": case,
                        "record": record,
                        "checks": checks,
                        "verdict": verdict(checks, case, record),
                        "card": card,
                    }
                )
                print_result(results[-1])
                if stopped:
                    raise ConnectionError
    except ConnectionError:
        print(f"\n{stopped}")
    except KeyboardInterrupt:
        stopped = "Stopped by hand."
        print(f"\n{stopped}")
    finally:
        write_summary(folder, info, results, total, stopped)
        write_junit(folder, info, results, total, stopped)
    count = Counter(r["verdict"] for r in results)
    code = 2 if stopped or count["ERROR"] else 1 if count["FAIL"] else 0
    print(
        f"\n{', '.join(f'{v} {k}' for k, v in sorted(count.items())) or 'no results'}  (exit code {code})"
    )
    print(
        f"Open {(results[0]['card'] if total == 1 and results else folder / 'summary.md').relative_to(ROOT)}"
    )
    return code


def print_result(r: dict) -> None:
    print(f"    {r['verdict']}")
    for c in r["checks"]:
        if c["result"] != "right":
            print(
                f"      {'FAIL   ' if c['result'] == 'wrong' else 'FOR YOU'} {c['name']}: got {cell(c['got'], 90)} | expected {cell(c['expected'], 90)}"
            )
    if r["record"]["status"] == "error":
        print(f"      {r['record']['error'][:200]}")


def write_summary(
    folder: Path, info: dict, results: list[dict], total: int, stopped: str
) -> None:
    parts = [
        f"# {info['what']}\n",
        f"Model `{info['model']}` · fixes: {', '.join(info['fixes']) or 'none'} · {len(results)} of {total} runs done\n",
    ]
    if stopped:
        parts.append(f"> [!bug] Not complete\n> {stopped}\n")
    rows = []
    for r in results:
        n = {
            k: sum(c["result"] == k for c in r["checks"])
            for k in ("right", "wrong", "human")
        }
        first = next(
            (f"{c['name']}: {c['got']}" for c in r["checks"] if c["result"] == "wrong"),
            r["record"].get("error", ""),
        )
        link = f"[{r['record']['case']} #{r['record']['repeat']}]({r['card'].relative_to(folder).as_posix()})"
        rows.append(
            [
                link,
                cell(r["case"]["input"]["item"]),
                f"**{r['verdict']}**",
                n["right"],
                n["wrong"],
                n["human"],
                f"{r['record']['seconds']} s",
                cell(first, 100) if first else "-",
            ]
        )
    parts += [
        "## Cases\n",
        table(
            [
                "Case",
                "Item",
                "Result",
                "Passed",
                "Failed",
                "For you",
                "Time",
                "First failure",
            ],
            rows,
        ),
    ]
    by_check = defaultdict(lambda: defaultdict(int))
    for r in results:
        for c in r["checks"] if r["verdict"] != "NOT SCORED" else []:
            by_check[c["name"]][c["result"]] += 1
    parts += [
        "## Checks\n\nThe weakest check is first. This is where to improve.\n",
        table(
            ["Check", "Passed", "Failed", "For you"],
            [
                [k, f"{v['right']} of {sum(v.values())}", v["wrong"], v["human"]]
                for k, v in sorted(
                    by_check.items(), key=lambda x: x[1]["right"] / sum(x[1].values())
                )
            ],
        ),
    ]
    (folder / "summary.md").write_text("\n".join(parts), encoding="utf-8")


def write_junit(
    folder: Path, info: dict, results: list[dict], total: int, stopped: str
) -> None:
    """The report format that Jenkins and Allure read. One test per check."""

    def clean(text: str) -> str:
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    suite, count = ET.Element("testsuite", name=info["what"]), defaultdict(int)

    def add(group: str, name: str, kind: str = "", text: str = "") -> None:
        node = ET.SubElement(suite, "testcase", classname=group, name=name)
        count["tests"] += 1
        if kind:
            count[kind] += 1
            ET.SubElement(node, kind, message=clean(text)[:300]).text = clean(text)

    for r in results:
        record = r["record"]
        group = f"{info['what'].replace(' ', '_')}.{record['case']}_{record['input']['item'].replace(' ', '_').replace('.', '_')}"
        repeat = f" #{record['repeat']}" if info["repeat"] > 1 else ""
        if r["verdict"] == "ERROR":
            add(group, f"run{repeat}", "error", record["error"])
        for c in r["checks"]:
            where = f" {c['step']}" if str(c["step"]).startswith("choice") else ""
            kind = {"right": "", "wrong": "failure", "human": "skipped"}[c["result"]]
            if r["verdict"] == "NOT SCORED":
                kind = "skipped"
            add(
                group,
                f"{c['name']}{where}{repeat}",
                kind,
                f"got: {c['got']}\nexpected: {c['expected']}",
            )
    if stopped:
        add(
            "workflow",
            "complete run",
            "error",
            f"{stopped} {len(results)} of {total} runs done.",
        )
    suite.attrib.update(
        tests=str(count["tests"]),
        failures=str(count["failure"]),
        errors=str(count["error"]),
        skipped=str(count["skipped"]),
        time=str(round(sum(r["record"]["seconds"] for r in results), 1)),
    )
    ET.ElementTree(suite).write(
        folder / "junit.xml", encoding="utf-8", xml_declaration=True
    )
