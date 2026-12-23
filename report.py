"""Writes the three Markdown files of one case: scenario, test and card. Nothing is judged here, see test1.py."""

import json
import re
from pathlib import Path

from show import group_calls, pretty
from tools import FIXES, TOOLS

RESULT = {"right": "PASS", "wrong": "FAIL", "human": "FOR YOU"}
BOX = {
    "PASS": "success",
    "FAIL": "failure",
    "FOR YOU": "question",
    "ERROR": "bug",
    "NOT SCORED": "info",
}

# tool -> (title, what it does, why the step exists)
STEPS = {
    "check_flags": (
        "Can this be split at all?",
        (
            "Reads the source text and looks for three problems: a missing frame, a claim that is stronger than its grounds, "
            "and a contradiction. It writes no claim."
        ),
        "A split of a broken text looks fine and is worthless. If the text contradicts itself, the run must stop and ask you.",
    ),
    "write_floor": (
        "IS_AT_LEAST, the positive floor",
        "Writes the weakest claim that is still true in every case, also in the strange ones.",
        "The skill starts from what is solid. If it started with IS, the model would promise too much too early.",
    ),
    "write_other": (
        "IS_AT_LEAST_NOT, the danger line",
        "Writes the use that is never allowed, the danger of it, the Other it would stand in for, and the WHY.",
        "This is the one line that never blurs. It is also the only step that needs the goal, because the WHY must end there.",
    ),
    "tighten": (
        "IS and IS_NOT",
        "Moves inward from the two floor claims: the strongest claim that still holds, and the nearest thing it is confused with.",
        "Both floors are fixed now, so IS and IS_NOT can be sharp and still stay inside them.",
    ),
    "read_gap": (
        "The gap word",
        "Says near-zero, narrow or wide.",
        "It tells the reader how fixed the meaning is. A wide gap is a finding, not a fault.",
    ),
}


def cell(value, limit: int = 160) -> str:
    """Text for one table cell."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split()).replace("|", "\\|")
    return (
        (text[:limit].rstrip("\\") + " ...") if len(text) > limit else text or "(empty)"
    )


def table(head: list[str], rows: list[list]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(map(str, r)) + " |" for r in lines) + "\n"


def box(kind: str, title: str, text: str = "", folded: bool = False) -> str:
    body = "".join(f"\n> {line}".rstrip() for line in text.splitlines())
    return f"> [!{kind}]{'-' if folded else ''} {title}{body}\n"


def code_box(title: str, text: str) -> str:
    return box("note", title, f"````text\n{text}\n````", folded=True)


def values(out: dict) -> str:
    return "\n".join(f"- **{k}:** {cell(v, 10_000)}" for k, v in out.items()) + "\n"


def verdict(checks: list[dict], case: dict, record: dict) -> str:
    if record["status"] == "error":
        return "ERROR"
    if case["seen_in_skill"]:
        return "NOT SCORED"
    results = {c["result"] for c in checks}
    return "FAIL" if "wrong" in results else "FOR YOU" if "human" in results else "PASS"


def head(record: dict, kind: str, info: dict) -> str:
    stem = f"{record['case']}_{record['repeat']}"
    links = " · ".join(
        f"[{k}]({stem}_{k}.md)" if k != kind else f"**{k}**"
        for k in ("card", "scenario", "test")
    )
    return (
        f"# {record['case']} {record['input']['item']}: {kind}\n\n{links} · [all cases](../summary.md)\n\n"
        f"`{info['what']}` · model `{info['model']}` · fixes: {', '.join(info['fixes']) or 'none'} · repeat {record['repeat']}\n"
    )


def the_case(record: dict) -> str:
    inp = record["input"]
    rows = [
        ["item", cell(inp["item"]), "what is being defined"],
        ["frame", cell(inp["frame"]), "the context in which it is defined"],
        [
            "anchor",
            cell(inp["anchor"], 400),
            "the written goal, where the WHY must end",
        ],
        [
            "text",
            cell(inp["text"], 2000),
            "the source text. Empty means: there is nothing to flag",
        ],
    ]
    return table(["Input", "Value", "Meaning"], rows)


# ---------------------------------------------------------------- scenario


def drawing(record: dict) -> str:
    """The way through the case. Solid arrow: the result is passed on. No arrow: the steps are separate."""
    done = {s["tool"]: s for s in record["steps"]}
    lines = ["```mermaid", "flowchart LR"]
    for name in TOOLS:
        state = (
            "ok"
            if done.get(name, {}).get("output")
            else "bad"
            if name in done
            else "skip"
        )
        lines.append(f'    {name}["{name}"]:::{state}')
    if not record.get("frozen"):
        lines += [f"    {a} --> {b}" for a, b in zip(list(TOOLS), list(TOOLS)[1:])]
    else:
        lines += [
            f'    d{i}[("frozen data")] -.-> {n}' for i, n in enumerate(done) if i
        ]
    lines += [
        "    classDef ok fill:#d9f2e1,stroke:#2e7d4f,color:#111",
        "    classDef bad fill:#f9d7d7,stroke:#b03030,color:#111",
        "    classDef skip fill:#eeeeee,stroke:#999999,color:#777",
        "```",
    ]
    return (
        "\n".join(lines)
        + "\n\nGreen: gave a valid answer. Red: no valid answer. Grey: did not run.\n"
    )


def source(field: str, frozen: bool) -> str:
    tool = field.split(".")[0]
    if tool not in TOOLS:
        return "the case"
    return (
        f"{tool}, frozen (from the data set)"
        if frozen
        else f"{tool}, the model's own answer"
    )


def requests(group: list[dict], before: dict) -> str:
    """Everything that was sent and received, in three folded boxes. What was shown earlier is not repeated.
    before: who -> the request shown last, for the whole scenario."""
    parts = []
    for i, call in enumerate(group, 1):
        sent, old, nr = (
            call["request"],
            before.get(call["who"], {}),
            f", attempt {i}" if len(group) > 1 else "",
        )
        messages, shown = sent["messages"], old.get("messages", [])
        skip = len(shown) if shown and messages[: len(shown)] == shown else 0
        text = (
            [f"({skip} earlier messages are sent again, see the steps above)"]
            if skip
            else []
        )
        for m in messages[skip:]:
            body = pretty(m.get("content"))
            if m.get("tool_calls"):
                body = "\n".join(
                    f"calls {c['function']['name']} {c['function']['arguments']}"
                    for c in m["tool_calls"]
                )
            text.append(f"--- {m['role']} ---\n{body.strip()}")
        parts.append(code_box(f"Full input{nr}", "\n\n".join(text)))
        if "tools" in sent and sent["tools"] != old.get("tools"):
            names = ", ".join(t["function"]["name"] for t in sent["tools"])
            parts.append(
                code_box(
                    f"Tool definition{nr}: {names}",
                    "\n\n".join(
                        json.dumps(t["function"], ensure_ascii=False, indent=2)
                        for t in sent["tools"]
                    ),
                )
            )
        elif "tools" in sent:
            parts.append("The tool definitions are the same as above.\n")
        if "error" in call:
            parts.append(code_box(f"Server error{nr}", call["error"]))
        elif "response" in call:
            parts.append(
                code_box(
                    f"Raw answer{nr}",
                    json.dumps(call["response"], ensure_ascii=False, indent=2),
                )
            )
        before[call["who"]] = sent
    return "\n".join(parts)


def numbers(group: list[dict]) -> str:
    last = group[-1]
    usage = last.get("response", {}).get("usage") or {}
    return (
        f"{round(sum(c.get('seconds', 0) for c in group), 1)} s · {len(group)} request{'s' if len(group) > 1 else ''} · "
        f"tokens in {usage.get('prompt_tokens', '?')}, out {usage.get('completion_tokens', '?')}\n"
    )


def what_next(step: dict, record: dict, last: bool) -> str:
    out = step["output"]
    if out is None:
        return "No valid answer after two attempts" + (
            ". The other steps still run, they use frozen data."
            if record.get("frozen")
            else ", so the result is missing."
        )
    if record.get("frozen"):
        return "This answer is only checked. It is **not** passed on: the next step gets the frozen result from the data set."
    if out.get("decision") == "stop_ask":
        return "The decision is `stop_ask`, so the run must end here and a person has to clear up the text."
    return (
        "This was the last tool."
        if last
        else "The answer is passed on to the later steps."
    )


def scenario(record: dict, trace: list[dict], info: dict) -> str:
    frozen = record.get("frozen", False)
    parts = [
        head(record, "scenario", info),
        "What really happened, step by step. Open a grey box to see the full text that went to the model.\n",
        "## The case\n",
        the_case(record),
        "## The way\n",
        drawing(record),
    ]
    if frozen:
        parts.append(
            "Every step is run **separately**. The results before it are frozen, so a mistake belongs to that step alone.\n"
        )
    if info["fixes"]:
        parts.append(
            "Fixes that are switched on:\n\n"
            + "".join(f"- `{f}`: {FIXES[f]}\n" for f in info["fixes"])
        )
    steps, done, before = iter(record["steps"]), 0, {}
    for group in group_calls(trace):
        who, label = group[0]["who"], group[0]["step"]
        if who == "agent":
            parts.append(f"## The model chooses, {label}\n")
            number = int(re.search(r"\d+", label).group())
            for p in record.get("path", []):
                if p["turn"] == number:
                    if p["tool"]:
                        parts.append(
                            f"- It calls **{p['tool']}**."
                            + (
                                f' Its reason: "{cell(p["reason"], 600)}"'
                                if p["reason"]
                                else ""
                            )
                        )
                        parts.append(
                            f"- The gate **refuses**: {p['refused']}"
                            if p["refused"]
                            else "- The gate allows it."
                        )
                    else:
                        parts.append(
                            f"- It calls no tool. {p.get('note') or 'It says: ' + repr(cell(p.get('final_message') or '', 600))}"
                        )
            for c in record.get("choices", []):
                if c["number"] == number:
                    parts.append(
                        f"- It chooses **{c['tool']}**."
                        + (
                            f' Its reason: "{cell(c["reason"], 600)}"'
                            if c["reason"]
                            else ""
                        )
                    )
                    parts.append(
                        "- This is a choice alone: the results it sees are frozen."
                    )
            parts += ["", numbers(group), requests(group, before)]
            continue
        step = next(steps, None)
        done += 1
        title, does, why = STEPS[who]
        parts.append(
            f"## Step {done}. {who}: {title}\n\n**What it does.** {does}\n\n**Why.** {why}\n"
        )
        if step is None:  # the server failed inside this step
            parts += [
                "The server failed here, so this step has no result.\n",
                requests(group, before),
            ]
            continue
        hidden = [f for f in ("anchor", *TOOLS[who][1]) if f not in step["seen"]]
        parts.append(
            "**What it sees**\n\n"
            + table(
                ["Field", "Comes from", "Value"],
                [
                    [f"`{k}`", source(k, frozen), cell(v, 300)]
                    for k, v in step["seen"].items()
                ],
            )
        )
        if hidden:
            parts.append(f"Hidden by a fix: {', '.join(f'`{h}`' for h in hidden)}\n")
        parts.append(
            "**What it answers**\n\n"
            + (values(step["output"]) if step["output"] else "Nothing valid.\n")
        )
        for c in step.get("changed_by_code", []):
            parts.append(f"**Changed by code:** {cell(c, 600)}\n")
        for e in step["errors"]:
            parts.append(f"**Rejected answer:** {cell(e['problem'], 600)}\n")
        parts += [
            f"**Then.** {what_next(step, record, who == list(TOOLS)[-1])}\n",
            numbers(group),
            requests(group, before),
        ]
    if record["status"] == "error":
        parts.append(box("bug", "The server failed", record["error"]))
    return "\n".join(parts)


# ---------------------------------------------------------------- test


def examples(step: dict, case: dict) -> dict:
    found = dict(case.get("reference", {}).get(step["tool"], {}))
    if step["tool"] == "check_flags":
        found.update(
            {
                k: case[f"expected_{k}"]
                for k in ("missing", "claims")
                if f"expected_{k}" in case
            }
        )
    return found


def rows(checks: list[dict]) -> list[list]:
    return [
        [c["name"], cell(c["expected"]), cell(c["got"]), f"**{RESULT[c['result']]}**"]
        for c in checks
    ]


def not_run(record: dict) -> list[tuple[str, str]]:
    ran = {s["tool"] for s in record["steps"]}
    if record.get("frozen"):
        reason = "this case has no frozen results for it"
    elif record["status"] == "stopped_to_ask":
        reason = "the run stopped after `check_flags`"
    else:
        reason = f"the run ended before it ({record['status']})"
    return [(t, reason) for t in TOOLS if t not in ran]


def test(record: dict, case: dict, checks: list[dict], info: dict) -> str:
    result = verdict(checks, case, record)
    count = {k: sum(c["result"] == k for c in checks) for k in RESULT}
    parts = [
        head(record, "test", info),
        box(
            BOX[result],
            result,
            f"{count['right']} passed, {count['wrong']} failed, {count['human']} for you",
        ),
        (
            "Code decides **PASS** and **FAIL**. **FOR YOU** means the answer is a word that is not in the accepted list: it can be right. "
            "The expected values are proposals until you confirm them.\n"
        ),
    ]
    if result == "NOT SCORED":
        parts.append(
            "This case is an example from the skill text. The model has read the answer in its prompt, so the results below do not count.\n"
        )
    for i, step in enumerate(record["steps"]):
        parts.append(f"## Step {i + 1}. {step['tool']}\n")
        parts.append(
            table(
                ["Check", "Expected", "Got", "Result"],
                rows([c for c in checks if c["step"] == i]),
            )
        )
        if step.get("changed_by_code"):
            parts.append(
                "Code changed this answer before the check: "
                + "; ".join(cell(c, 300) for c in step["changed_by_code"])
                + "\n"
            )
        if not step["output"]:
            continue
        compared, example = (
            {c["name"].split(".")[-1] for c in checks if c["step"] == i},
            examples(step, case),
        )
        free = [
            k
            for k, v in step["output"].items()
            if k not in compared and (v or example.get(k))
        ]
        if free:
            parts.append("Not compared by code, for you to read:\n")
            for k in free:
                parts.append(
                    f"- **{k}**\n  - got: {cell(step['output'][k], 10_000)}"
                    + (
                        f"\n  - example: {cell(example[k], 10_000)}"
                        if example.get(k)
                        else ""
                    )
                )
            parts.append("")
    for tool, reason in not_run(record):
        parts.append(f"## {tool}\n\nNot run: {reason}.\n")
    chosen = [c for c in checks if isinstance(c["step"], str)]
    if chosen:
        parts.append(
            "## The model's choices\n\n"
            + table(["Check", "Expected", "Got", "Result"], rows(chosen))
        )
    if record["status"] == "error":
        parts.append(box("bug", "The server failed", record["error"]))
    return "\n".join(parts)


# ---------------------------------------------------------------- card


def card(record: dict, case: dict, checks: list[dict], info: dict) -> str:
    result = verdict(checks, case, record)
    wrong = [c for c in checks if c["result"] == "wrong"]
    text = (
        "; ".join(f"{c['name']}: {cell(c['got'], 120)}" for c in wrong)
        if wrong
        else record.get("error", "")
    )
    shown = [
        c
        for c in checks
        if not (c["name"].endswith(": format") and c["result"] == "right")
    ]
    formats = [c["result"] for c in checks if c["name"].endswith(": format")]
    all_valid = (
        [
            [
                "format of every step",
                "valid JSON that follows the rules of the skill",
                "as expected",
                "**PASS**",
            ]
        ]
        if set(formats) == {"right"}
        else []
    )
    parts = [
        head(record, "card", info),
        box(BOX[result], f"{result} · {record['seconds']} s", text),
        "## Input\n",
        the_case(record),
        "## Expected and got\n",
        table(["Check", "Expected", "Got", "Result"], rows(shown) + all_valid),
        "".join(f"- `{t}` did not run: {why}.\n" for t, why in not_run(record)),
        "## The split\n",
    ]
    got = {s["tool"]: s["output"] for s in record["steps"] if s["output"]}
    want = case.get("reference", {})

    def line(title, tool, field):
        return [
            title,
            cell(want.get(tool, {}).get(field, "") or "-", 10_000),
            cell(got.get(tool, {}).get(field, "") or "-", 10_000),
        ]

    if got.keys() - {"check_flags"}:
        parts.append(
            table(
                ["", "Example (not compared)", "Got"],
                [
                    line("IS", "tighten", "IS"),
                    line("IS_AT_LEAST", "write_floor", "claim"),
                    line("IS_NOT", "tighten", "IS_NOT"),
                    line("IS_AT_LEAST_NOT", "write_other", "forbidden_use"),
                    line("Danger", "write_other", "danger"),
                    line("Other", "write_other", "other"),
                    line("WHY", "write_other", "why"),
                    line("Gap", "read_gap", "gap"),
                ],
            )
        )
        if record.get("frozen"):
            parts.append(
                "Every line comes from a separate step, so the lines do not build on each other.\n"
            )
    else:
        parts.append("No split was written.\n")
    return "\n".join(parts)


def write_case(
    folder: Path,
    record: dict,
    trace: list[dict],
    case: dict,
    checks: list[dict],
    info: dict,
) -> Path:
    stem, here = f"{record['case']}_{record['repeat']}", folder / record["case"]
    here.mkdir(exist_ok=True)
    (here / f"{stem}_scenario.md").write_text(
        scenario(record, trace, info), encoding="utf-8"
    )
    (here / f"{stem}_test.md").write_text(
        test(record, case, checks, info), encoding="utf-8"
    )
    (here / f"{stem}_card.md").write_text(
        card(record, case, checks, info), encoding="utf-8"
    )
    return here / f"{stem}_card.md"
