"""Proposition 1: code calls the five tools in a fixed order."""

from tools import TOOLS, Model, call_tool, missing_for


def run_pipeline(model: Model, case: dict) -> dict:
    state, steps, status = {}, [], "done"
    for name in TOOLS:
        step = call_tool(model, name, case["input"], state)
        steps.append(step)
        if step["output"] is None:
            status = "invalid"
            break
        state[name] = step["output"]
        if step["output"].get("decision") == "stop_ask":
            status = "stopped_to_ask"
            break
    return {"status": status, "steps": steps}


def run_one_tool(model: Model, case: dict, name: str) -> dict:
    """Only one tool. The results before it are frozen: they come from the data set."""
    step = call_tool(model, name, case["input"], case.get("reference", {}))
    return {"status": "done" if step["output"] else "invalid", "steps": [step]}


def run_each_tool(model: Model, case: dict, choose=None) -> dict:
    """Every tool alone, one after another. No tool gets the answer of the tool before it: those results are frozen.
    With choose (mode 2), the model also makes every choice alone, again after frozen results."""
    reference, steps, choices = case.get("reference", {}), [], []
    names = [
        n for n in TOOLS if not missing_for(n, reference)
    ]  # a flags case has no frozen results: only check_flags
    for i, name in enumerate(names):
        if choose:
            choices.append(choose(model, case, names[:i]))
        steps.append(call_tool(model, name, case["input"], reference))
    if choose and len(names) == len(TOOLS):
        choices.append(
            choose(model, case, names)
        )  # everything has a result: does the model stop?
    result = {
        "status": "done" if all(s["output"] for s in steps) else "invalid",
        "frozen": True,
        "steps": steps,
    }
    return {**result, "choices": choices} if choose else result
