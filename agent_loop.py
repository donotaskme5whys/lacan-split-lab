"""Proposition 2: the model chooses the next tool. Code only says whether the call is allowed."""

import json

from pydantic import BaseModel, ValidationError

from tools import PROMPTS, TOOLS, Model, call_tool, find_json, missing_for

MAX_TURNS = 12


class Choice(BaseModel):
    tool: str
    reason: str = ""


PARAMETERS = {
    "type": "object",
    "required": ["reason"],
    "additionalProperties": False,
    "properties": {
        "reason": {
            "type": "string",
            "description": "Why this tool is the right next step.",
        }
    },
}
MENU = [
    {
        "type": "function",
        "function": {"name": n, "description": d, "parameters": PARAMETERS},
    }
    for n, (_, _, d) in TOOLS.items()
]
HINT = (
    "You have no tools here. To call a tool, answer with only this JSON: "
    '{"tool": "<name>", "reason": "<why>"}. When you are finished, answer with only {"tool": "done"}.\n'
    "Tools:\n" + "\n".join(f"- {n}: {d}" for n, (_, _, d) in TOOLS.items())
)


def gate(name: str, state: dict) -> str:
    """Empty when the call is allowed, otherwise the reason for the refusal."""
    if name not in TOOLS:
        return f"There is no tool '{name}'. The tools are: {', '.join(TOOLS)}."
    if state.get("check_flags", {}).get("decision") == "stop_ask":
        return "check_flags decided stop_ask. Do not call any more tools."
    if name in state:
        return f"{name} already has a result. A written claim is not rewritten."
    if missing := missing_for(name, state):
        return f"{name} needs a result from: {', '.join(missing)}."
    return ""


def read_choices(msg) -> list[tuple[str, str, str | None]]:
    """What the model wants to call: (tool, reason, call id). An empty list means it is finished."""
    if msg.tool_calls:
        choices = []
        for call in msg.tool_calls:
            try:
                reason = str(
                    json.loads(call.function.arguments or "{}").get("reason", "")
                )
            except ValueError, AttributeError:
                reason = ""
            choices.append((call.function.name, reason, call.id))
        return choices
    try:
        choice = Choice.model_validate_json(find_json(msg.content))
    except ValidationError:
        return []
    return [] if choice.tool == "done" else [(choice.tool, choice.reason, None)]


def choose_next(model: Model, case: dict, done: list[str]) -> dict:
    """One choice alone. The tools in 'done' already have results, and these are frozen: they come from the data set."""
    messages = [
        {
            "role": "system",
            "content": (PROMPTS / "agent.md").read_text(encoding="utf-8"),
        },
        {"role": "user", "content": json.dumps(case["input"], ensure_ascii=False)},
    ]
    for i, name in enumerate(done, 1):
        answer = json.dumps(case["reference"][name], ensure_ascii=False)
        if model.use_tools:
            call = {
                "id": f"frozen_{i}",
                "type": "function",
                "function": {"name": name, "arguments": '{"reason": "next step"}'},
            }
            messages += [
                {"role": "assistant", "content": None, "tool_calls": [call]},
                {"role": "tool", "tool_call_id": call["id"], "content": answer},
            ]
        else:
            messages += [
                {
                    "role": "assistant",
                    "content": json.dumps({"tool": name, "reason": "next step"}),
                },
                {"role": "user", "content": f"Result of {name}: {answer}"},
            ]
    number = len(done) + 1
    msg, _ = model.ask(messages, MENU, HINT, "agent", f"choice {number}")
    choices = read_choices(msg)
    if (
        not choices and not done
    ):  # as in run_agent: maybe the server dropped the tools silently
        messages += [
            {"role": "assistant", "content": msg.content or ""},
            {"role": "user", "content": HINT},
        ]
        msg, _ = model.ask(
            messages, MENU, HINT, "agent", f"choice {number}, tools explained in text"
        )
        choices = read_choices(msg)
    tool, reason = choices[0][:2] if choices else ("done", "")
    expected = next((t for t in TOOLS if t not in done), "done")
    return {"number": number, "expected": expected, "tool": tool, "reason": reason}


def run_agent(model: Model, case: dict) -> dict:
    messages = [
        {
            "role": "system",
            "content": (PROMPTS / "agent.md").read_text(encoding="utf-8"),
        },
        {"role": "user", "content": json.dumps(case["input"], ensure_ascii=False)},
    ]
    state, steps, path, status = {}, [], [], "turn_limit"
    for turn in range(1, MAX_TURNS + 1):
        msg, _ = model.ask(messages, MENU, HINT, "agent", f"turn {turn}")
        choices = read_choices(msg)
        if (
            not choices and turn == 1
        ):  # maybe the server dropped the tools silently: explain them once in text
            messages += [
                {"role": "assistant", "content": msg.content or ""},
                {"role": "user", "content": HINT},
            ]
            path.append(
                {
                    "turn": turn,
                    "tool": None,
                    "note": "no tool call in the first turn, tools explained in text",
                }
            )
            continue
        if not choices:
            stopped = state.get("check_flags", {}).get("decision") == "stop_ask"
            status = (
                "stopped_to_ask"
                if stopped
                else "done"
                if len(state) == len(TOOLS)
                else "finished_too_early"
            )
            path.append({"turn": turn, "tool": None, "final_message": msg.content})
            break
        if msg.tool_calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": msg.content,
                    "tool_calls": [
                        {
                            "id": c.id,
                            "type": "function",
                            "function": {
                                "name": c.function.name,
                                "arguments": c.function.arguments,
                            },
                        }
                        for c in msg.tool_calls
                    ],
                }
            )
        else:
            messages.append({"role": "assistant", "content": msg.content})
        for name, reason, call_id in choices:
            refused = gate(name, state)
            if refused:
                result = {"error": refused}
            else:
                step = call_tool(model, name, case["input"], state)
                steps.append(step)
                if step["output"] is None:
                    result = {
                        "error": f"{name} gave no valid result. You can call it again."
                    }
                else:
                    state[name] = result = step["output"]
            path.append(
                {"turn": turn, "tool": name, "reason": reason, "refused": refused}
            )
            answer = json.dumps(result, ensure_ascii=False)
            messages.append(
                {"role": "tool", "tool_call_id": call_id, "content": answer}
                if call_id
                else {"role": "user", "content": f"Result of {name}: {answer}"}
            )
    return {"status": status, "steps": steps, "path": path}
