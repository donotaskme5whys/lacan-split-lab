"""Creates a run folder and saves what happened in it. Used by every mode."""

import hashlib
import json
import os
import re
import time
from pathlib import Path

from tools import PROMPTS, Model

ROOT = Path(__file__).parent


class Problem(Exception):
    """The run cannot start, and the message says why."""


def start_run(label: str, scope: str, model: Model, cases: list[dict], **info) -> Path:
    """runs/<time>_<label>_<scope>_<model>/ with run.json: everything needed to repeat the run."""
    safe_name = re.sub(r"[^\w.-]+", "_", model.name)
    folder = (
        ROOT / "runs" / f"{time.strftime('%Y%m%d-%H%M%S')}_{label}_{scope}_{safe_name}"
    )
    (folder / "trace").mkdir(parents=True)
    prompts = {
        f.name: hashlib.sha256(f.read_bytes()).hexdigest()[:12]
        for f in sorted(PROMPTS.glob("*.md"))
    }
    info = {
        **info,
        "model": model.name,
        "base_url": os.environ["OPENAI_BASE_URL"],
        "cases": [c["id"] for c in cases],
        "max_tokens": model.max_tokens,
        "fixes": list(model.fixes),
        "prompts": prompts,
    }
    (folder / "run.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return folder


def run_case(folder: Path, model: Model, case: dict, n: int, run, live: bool) -> dict:
    """Runs one case and saves two files: the trace (every request) and the record (the results)."""
    print(f"\n{case['id']} #{n}  {case['input']['item']}", flush=True)
    started = time.monotonic()
    model.new_case(live)
    try:
        result = run(model, case)
    finally:  # keep the trace, above all when the run failed
        (folder / "trace" / f"{case['id']}_{n}.json").write_text(
            json.dumps(model.trace, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    seconds = round(time.monotonic() - started, 1)
    record = {
        "case": case["id"],
        "repeat": n,
        "input": case["input"],
        "seconds": seconds,
        **result,
    }
    (folder / f"{case['id']}_{n}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"    -> {result['status']}, {seconds} s")
    return record
