"""Prints what went to the model and what came back, as Markdown. Used by main.py --show and test1.py --show."""

import json


def pretty(text: str | None) -> str:
    """JSON with line breaks, any other text unchanged. The trace file keeps the exact text."""
    try:
        return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
    except TypeError, ValueError:
        return text or "(empty)"


def block(title: str, text: str) -> None:
    print(f"\n**{title}**\n\n````\n{text.rstrip()}\n````")


def group_calls(trace: list[dict]) -> list[list[dict]]:
    """Puts the calls that belong to one step together: a retry, or a request repeated after a server error."""
    groups = []
    for call in trace:
        before = groups[-1][-1] if groups else None
        if (
            before
            and before["who"] == call["who"]
            and (call["step"] == "attempt 2" or "error" in before)
        ):
            groups[-1].append(call)
        else:
            groups.append([call])
    return groups


class Printer:
    """One per case. Text that was already printed for the same conversation is not repeated."""

    def __init__(self):
        self.last = {}  # who -> the request printed before this one

    def request(self, call: dict) -> None:
        sent, before = call["request"], self.last.get(call["who"], {})
        turn = f", {call['step']}" if call["step"] else ""
        print(f"\n## {call['who']}{turn}\n\nmodel: {sent['model']}", end="")
        print(f", max_tokens: {sent['max_tokens']}" if "max_tokens" in sent else "")
        messages, old = sent["messages"], before.get("messages", [])
        skip = len(old) if old and messages[: len(old)] == old else 0
        if skip:
            print(
                f"\n({skip} earlier messages are sent again. They are printed above.)"
            )
        for m in messages[skip:]:
            text = pretty(m.get("content"))
            if m.get("tool_calls"):
                text = "\n".join(
                    f"calls {c['function']['name']} {c['function']['arguments']}"
                    for c in m["tool_calls"]
                )
            block(f"INPUT, {m['role']}", text)
        if "tools" not in sent:
            print("\n(no tool definition was sent)")
        elif sent["tools"] == before.get("tools"):
            print("\n(the same tool definitions as above)")
        else:
            for t in sent["tools"]:
                block(
                    f"TOOL DEFINITION, {t['function']['name']}",
                    json.dumps(t["function"], ensure_ascii=False, indent=2),
                )
        self.last[call["who"]] = sent

    def response(self, call: dict) -> None:
        if "error" in call:
            block("SERVER ERROR", call["error"])
            return
        got = call["response"]
        msg, usage = got["message"], got["usage"] or {}
        for key in ("reasoning_content", "reasoning"):
            if isinstance(msg.get(key), str) and msg[key].strip():
                block("THINKING", msg[key])
                break
        for c in msg.get("tool_calls") or []:
            block(
                f"OUTPUT, tool call {c['function']['name']}",
                pretty(c["function"]["arguments"]),
            )
        if msg.get("content") or not msg.get("tool_calls"):
            block("OUTPUT, plain text", pretty(msg.get("content")))
        print(
            f"\n{call['seconds']} s, finish_reason: {got['finish_reason']}, "
            f"tokens in: {usage.get('prompt_tokens', '?')}, tokens out: {usage.get('completion_tokens', '?')}"
        )
