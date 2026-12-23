"""Run lacan_split on the data set or on one item of your own.

Workflows: run, check, and write a report for every case (also for CI). 1w = pipeline, 2w = agent loop.
  uv run --locked main.py 1w --case c08           a) one case, end to end
  uv run --locked main.py 1w --case c08 --tools   b) one case, every tool separately
  uv run --locked main.py 1w                      c) all cases, end to end
  uv run --locked main.py 1w --tools              d) all cases, every tool separately

Only run and save, without checks:
  uv run --locked main.py 1                    proposition 1: pipeline
  uv run --locked main.py 2                    proposition 2: agent loop
  uv run --locked main.py 1 --tool read_gap    one tool alone, earlier results frozen
  uv run --locked main.py 1 --case c08 --show  print every input, tool definition and output
"""

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from openai import APIConnectionError, APIError, OpenAI

from agent_loop import run_agent
from pipeline import run_one_tool, run_pipeline
from runs import Problem, run_case, start_run
from tools import FIXES, TOOLS, Model
from workflow import read_workflow_cases, run_workflow

ROOT = Path(__file__).parent
MODES = {
    "1": "pipeline",
    "2": "agent loop",
    "1w": "pipeline workflow",
    "2w": "agent loop workflow",
}


def stop(message: str):
    """Exit code 2: the run could not be done. Code 1 is kept for workflows with a failed check."""
    print(message, file=sys.stderr)
    raise SystemExit(2)


def read_args():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "proposition",
        nargs="?",
        choices=list(MODES),
        metavar="{1,2,1w,2w}",
        help=", ".join(f"{k} = {v}" for k, v in MODES.items())
        + " (asks when left out)",
    )
    p.add_argument(
        "--tools",
        action="store_true",
        help="workflows only: run every tool separately, with frozen earlier results",
    )
    p.add_argument(
        "--tool", choices=list(TOOLS), help="proposition 1 only: run this one tool"
    )
    p.add_argument(
        "--data",
        choices=["concepts", "flags"],
        help="default: concepts, or flags for --tool check_flags",
    )
    p.add_argument(
        "--split",
        choices=["dev", "holdout", "smoke", "all"],
        default="dev",
        help="default: dev",
    )
    p.add_argument(
        "--case",
        action="append",
        metavar="ID",
        help="only this case, for example c08 (can be repeated)",
    )
    p.add_argument(
        "--repeat", type=int, default=1, metavar="N", help="runs per case, default 1"
    )
    p.add_argument("--model", help="default: the only model on the server")
    p.add_argument(
        "--max-tokens", type=int, metavar="N", help="default: the server's own limit"
    )
    p.add_argument(
        "--fix",
        action="append",
        choices=list(FIXES),
        default=[],
        help="switch on a fix (can be repeated). "
        + ". ".join(f"{k}: {v}" for k, v in FIXES.items()),
    )
    p.add_argument(
        "--show",
        action="store_true",
        help="print every request and answer while it runs (always saved in trace/)",
    )
    own = p.add_argument_group("your own item instead of the data set")
    own.add_argument("--item")
    own.add_argument("--frame", default="")
    own.add_argument("--anchor", default="")
    own.add_argument("--text", default="")
    args = p.parse_args()
    if args.proposition is None:
        if not sys.stdin.isatty():
            p.error(
                "choose a mode: " + ", ".join(f"{k} ({v})" for k, v in MODES.items())
            )
        while args.proposition not in MODES:
            args.proposition = input(
                ", ".join(f"{k} = {v}" for k, v in MODES.items()) + ": "
            ).strip()
    args.workflow = args.proposition.endswith("w")
    if args.workflow and (args.tool or args.item):
        p.error(
            "a workflow needs cases from the data set and runs all tools. Use --case, and --tools for every tool separately"
        )
    if args.tools and not args.workflow:
        p.error("--tools works only with 1w and 2w")
    if args.tool and args.proposition == "2":
        p.error("--tool works only with proposition 1")
    if args.tool and args.item and TOOLS[args.tool][1]:
        p.error(
            f"{args.tool} needs earlier results, and your own item has none. Leave out --tool"
        )
    if args.repeat < 1:
        p.error("--repeat must be 1 or more")
    return args


def read_cases(args) -> tuple[str, list[dict]]:
    if args.item:
        fields = {
            "item": args.item,
            "frame": args.frame,
            "anchor": args.anchor,
            "text": args.text,
        }
        return "own", [{"id": "own", "input": fields}]
    data = args.data or (
        "flags"
        if args.tool == "check_flags" or args.case and args.case[0][0] in "fs"
        else "concepts"
    )
    if data == "flags" and args.tool and TOOLS[args.tool][1]:
        stop(
            f"{args.tool} needs frozen earlier results, and flags.jsonl has none. Use --data concepts."
        )
    lines = (ROOT / "data" / f"{data}.jsonl").read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines]
    if args.case:
        unknown = set(args.case) - {c["id"] for c in cases}
        if unknown:
            stop(f"Not in {data}.jsonl: {', '.join(sorted(unknown))}")
        return data, [c for c in cases if c["id"] in args.case]
    cases = [c for c in cases if args.split in ("all", c["split"])]
    if not cases:
        stop(f"{data}.jsonl has no '{args.split}' cases.")
    return data, cases


def choose_model(client: OpenAI, wanted: str | None) -> str:
    names = [m.id for m in client.models.list()]
    if wanted:
        if names and wanted not in names:
            stop(f"The server has no model '{wanted}'. It has: {', '.join(names)}")
        return wanted
    if len(names) != 1:
        stop(
            f"The server lists {len(names)} models. Choose one with --model: {', '.join(names)}"
        )
    return names[0]


def show(result: dict) -> None:
    """The split as text. Drawn by code, so every model gets the same layout."""
    out = {s["tool"]: s["output"] for s in result["steps"] if s["output"]}
    flags = out.get("check_flags", {})
    raised = [
        k
        for k in ("frame_missing", "modality_mismatch", "internal_contradiction")
        if flags.get(k)
    ]
    if raised:
        print(f"    flags            {', '.join(raised)} -> {flags['decision']}")
    if "tighten" in out:
        print(f"    IS               {out['tighten']['IS']}")
    if "write_floor" in out:
        print(f"    IS_AT_LEAST      {out['write_floor']['claim']}")
    if "tighten" in out:
        print(f"    IS_NOT           {out['tighten']['IS_NOT']}")
    if other := out.get("write_other"):
        text = {
            "none_simple": "No danger zone in this frame",
            "not_found": "Not found: this is where highest-why would start",
        }
        print(
            f"    IS_AT_LEAST_NOT  {text.get(other['zone']) or other['forbidden_use']}"
        )
        if other["zone"] == "danger":
            print(
                f"                     Danger: {other['danger']}\n                     Other: {other['other']}\n"
                f"                     WHY: {other['why']}"
            )
    if gap := out.get("read_gap"):
        print(
            f"    Gap              {gap['gap']}{': ' + '; '.join(gap['senses']) if gap['senses'] else ''}"
        )
    for step in result["steps"]:
        for c in step.get("changed_by_code", []):
            print(f"    {step['tool']}: changed by code, {c}")
        for e in step["errors"]:
            print(
                f"    {step['tool']}: {'retried' if step['output'] else 'INVALID'}, {e['problem'][:150]}"
            )
    for call in result.get("path", []):
        if call.get("refused"):
            print(f"    refused in turn {call['turn']}: {call['refused']}")


def main() -> None:
    args = read_args()
    load_dotenv(ROOT / ".env")  # a variable that is already set in the shell wins
    if not os.environ.get("OPENAI_BASE_URL") or not os.environ.get("OPENAI_API_KEY"):
        stop("OPENAI_BASE_URL or OPENAI_API_KEY is not set. Copy .env.example to .env.")
    url = os.environ["OPENAI_BASE_URL"]
    try:
        data, cases = read_workflow_cases(args) if args.workflow else read_cases(args)
        client = OpenAI()
        model = Model(
            client,
            choose_model(client, args.model),
            args.max_tokens,
            tuple(dict.fromkeys(args.fix)),
        )
        fixes = "".join(f"+{f}" for f in model.fixes)
        if args.workflow:
            raise SystemExit(run_workflow(args, model, data, cases, fixes))
        what = "agent" if args.proposition == "2" else args.tool or "pipeline"
        folder = start_run(
            what + fixes, data, model, cases, what=what, data=data, repeat=args.repeat
        )
        print(
            f"{what}{fixes} | {model.name} | {url} | {len(cases)} cases x {args.repeat}"
        )
        run = run_agent if args.proposition == "2" else run_pipeline
        if args.tool:
            run = lambda m, c: run_one_tool(m, c, args.tool)
        for case in cases:
            for n in range(1, args.repeat + 1):
                show(run_case(folder, model, case, n, run, args.show))
    except Problem as e:
        stop(str(e))
    except APIConnectionError:
        stop(
            f"No answer from {url}. Check the server:\n  curl -fsS {url.rstrip('/')}/models"
        )
    except APIError as e:
        stop(f"The server returned an error: {e}")
    except KeyboardInterrupt:
        stop("\nStopped. The finished cases are saved.")
    print(
        f"\nSaved in {folder.relative_to(ROOT)}\nNext: uv run --locked test1.py{' --review' if data == 'own' else ''}"
    )


if __name__ == "__main__":
    main()
