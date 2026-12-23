"""The five tools of lacan_split. One tool = one model call, one prompt, one JSON shape.

Both propositions use this file. Nothing here knows which one is running.
"""

import copy
import json
import time
from pathlib import Path
from typing import Literal

from openai import APIStatusError, OpenAI
from pydantic import BaseModel, ConfigDict, ValidationError

from show import Printer

PROMPTS = Path(__file__).parent / "prompts"


class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unknown field is an error


class CheckFlags(Out):
    frame_missing: bool
    missing: list[str]
    assumed_frame: str
    modality_mismatch: bool
    internal_contradiction: bool
    claims: list[str]
    decision: Literal["proceed", "proceed_assumed", "stop_ask"]


class WriteFloor(Out):
    claim: str
    edge_cases_tried: list[str]


class WriteOther(Out):
    zone: Literal["danger", "none_simple", "not_found"]
    forbidden_use: str
    danger: str
    other: str
    why: str


class Tighten(Out):
    IS: str
    IS_NOT: str
    neighbour: str
    blurs_at: str


class ReadGap(Out):
    gap: Literal["near-zero", "narrow", "wide"]
    senses: list[str]


# name -> (output shape, what it may see from earlier tools, description for the agent loop)
FRAME = "check_flags.assumed_frame"
TOOLS = {
    "check_flags": (
        CheckFlags,
        [],
        "Check whether the input can be split at all. Raises the framing flags and decides: go on or stop.",
    ),
    "write_floor": (
        WriteFloor,
        [FRAME],
        "Write IS_AT_LEAST, the positive floor claim.",
    ),
    "write_other": (
        WriteOther,
        [FRAME, "write_floor.claim"],
        "Write IS_AT_LEAST_NOT, the forbidden use with its danger, Other and WHY.",
    ),
    "tighten": (
        Tighten,
        [FRAME, "write_floor.claim", "write_other"],
        "Tighten inward from the two floor claims: write IS and IS_NOT.",
    ),
    "read_gap": (
        ReadGap,
        [FRAME, "write_floor.claim", "tighten.IS"],
        "Read the width of the gap between IS and IS_AT_LEAST.",
    ),
}


FIXES = {
    "decision": "when check_flags raises no flag, code sets the decision to 'proceed'",
    "anchor": "only write_other sees the anchor, and tighten does not see the danger and the WHY",
    "gap": "read_gap judges the type of the concept (prompts/read_gap_type.md) and does not see the claims",
}


def visible(name: str, inp: dict, state: dict, fixes: tuple) -> dict:
    """What this tool gets to see."""
    seen = {**inp, **{p: pick(state, p) for p in TOOLS[name][1]}}
    if "anchor" in fixes and name != "write_other":
        seen.pop("anchor", None)
        if "write_other" in seen:
            seen["write_other"] = {
                k: seen["write_other"][k] for k in ("zone", "forbidden_use", "other")
            }
    if "gap" in fixes and name == "read_gap":
        del seen["write_floor.claim"], seen["tighten.IS"]
    return seen


def fix_decision(out: dict) -> list[str]:
    """No flag means nothing to stop for and nothing to assume. Returns what was changed."""
    if (
        out["frame_missing"]
        or out["modality_mismatch"]
        or out["internal_contradiction"]
    ):
        return []  # a flag was raised: the model keeps the decision
    changed = [
        f"{k}: {out[k]!r} -> {v!r}"
        for k, v in (("decision", "proceed"), ("assumed_frame", ""))
        if out[k] != v
    ]
    out.update(decision="proceed", assumed_frame="")
    return changed


class Model:
    """The server plus one model name. Falls back to plain JSON if the server refuses tools."""

    def __init__(
        self,
        client: OpenAI,
        name: str,
        max_tokens: int | None = None,
        fixes: tuple = (),
    ):
        self.client, self.name, self.max_tokens = client, name, max_tokens
        self.fixes = fixes  # names from FIXES that are switched on
        self.use_tools = True
        self.trace = []  # every request and answer of the current case, in order
        self.printer = None  # set by new_case(show=True): print each call while it runs

    def new_case(self, show: bool) -> None:
        self.trace, self.printer = [], Printer() if show else None

    def ask(
        self, messages: list, tools: list, text_hint: str, who: str, step: str = ""
    ):
        """Returns (message, finish_reason). text_hint tells the model what to write without tools.
        who and step are only labels for the trace. They are not sent."""
        self.label = {"who": who, "step": step}
        extra = {"max_tokens": self.max_tokens} if self.max_tokens else {}
        if self.use_tools:
            try:
                return self._send(messages, tools=tools, **extra)
            except APIStatusError as e:
                if e.status_code not in (400, 404, 422, 501):
                    raise
                refused = e
            try:  # the same request without tools: was "tools" really the problem?
                answer = self._send(self._hinted(messages, text_hint), **extra)
            except APIStatusError:
                raise refused
            self.use_tools = False
            print(
                "  note: the server refused 'tools', so the model now answers in plain JSON"
            )
            return answer
        return self._send(self._hinted(messages, text_hint), **extra)

    def _send(self, messages, **kwargs):
        request = {"model": self.name, "messages": messages, **kwargs}
        call = {**self.label, "request": copy.deepcopy(request)}
        self.trace.append(call)
        if self.printer:
            self.printer.request(call)
        started = time.monotonic()
        try:
            answer = self.client.chat.completions.create(**request)
            choice = answer.choices[0]
            call["response"] = {
                "message": choice.message.model_dump(exclude_none=True),
                "finish_reason": choice.finish_reason,
                "usage": answer.usage.model_dump(exclude_none=True)
                if answer.usage
                else None,
            }
            return choice.message, choice.finish_reason
        except Exception as e:
            call["error"] = f"{type(e).__name__}: {e}"
            raise
        finally:
            call["seconds"] = round(time.monotonic() - started, 1)
            if self.printer and ("response" in call or "error" in call):
                self.printer.response(call)

    @staticmethod
    def _hinted(messages, hint):
        first = {**messages[0], "content": f"{messages[0]['content']}\n\n{hint}"}
        return [first, *messages[1:]]


def find_json(text: str | None) -> str:
    """The JSON object inside a text answer, without <think> blocks or code fences."""
    text = (text or "").rsplit("</think>", 1)[-1]
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 < end else text.strip()


def pick(state: dict, path: str):
    for key in path.split("."):
        state = state[key]
    return state


def missing_for(name: str, state: dict) -> list[str]:
    """The earlier tools that must have a result before this one can run."""
    return sorted(
        {p.split(".")[0] for p in TOOLS[name][1]} - state.keys(), key=list(TOOLS).index
    )


def call_tool(model: Model, name: str, inp: dict, state: dict) -> dict:
    """Run one tool. 'output' is None when the model gave no valid result twice."""
    shape, _, description = TOOLS[name]
    seen = visible(name, inp, state, model.fixes)
    prompt_file = name
    if name == "read_gap" and "gap" in model.fixes:
        prompt_file, description = (
            "read_gap_type",
            "Say how fixed the meaning of the item is.",
        )
    schema = shape.model_json_schema()
    prompt = "\n\n".join(
        (PROMPTS / f"{f}.md").read_text(encoding="utf-8")
        for f in ("_shared", prompt_file)
    )
    hint = f"You have no tools here. Answer with one JSON object and nothing else. It must match this schema:\n{json.dumps(schema)}"
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(seen, ensure_ascii=False)},
    ]
    tool = {
        "type": "function",
        "function": {"name": name, "description": description, "parameters": schema},
    }
    step = {"tool": name, "seen": seen, "output": None, "errors": []}
    started = time.monotonic()
    for attempt in (1, 2):  # one retry
        msg, finish = model.ask(
            messages, [tool], hint, name, "attempt 2" if attempt == 2 else ""
        )
        raw = (
            msg.tool_calls[0].function.arguments
            if msg.tool_calls
            else find_json(msg.content)
        )
        try:
            step["output"] = shape.model_validate_json(raw).model_dump()
            break
        except ValidationError as e:
            problem = "; ".join(
                f"{'.'.join(map(str, x['loc'])) or 'answer'}: {x['msg']}"
                for x in e.errors()
            )
            if finish == "length":
                problem = f"the answer was cut off at the token limit ({problem})"
            step["errors"].append({"problem": problem, "raw": raw})
            messages.append(
                {
                    "role": "user",
                    "content": f"Your last answer was not valid: {problem}\n"
                    f"Answer again with one JSON object that matches this schema:\n{json.dumps(schema)}",
                }
            )
    if name == "check_flags" and step["output"] and "decision" in model.fixes:
        step["changed_by_code"] = fix_decision(
            step["output"]
        )  # the trace keeps the model's own answer
    step["seconds"] = round(time.monotonic() - started, 1)
    print(
        f"    {name}: {step['seconds']} s", flush=True
    )  # local models are slow: show progress
    return step
