"""Run one fixed builder sample without touching the platform database.

Results may contain generated page source. Keep them under the ignored
app/backend/data/agent_eval directory and publish only a reviewed summary.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path
from unittest.mock import patch

from app.agent_builder import build_agent_patch_preview, build_agent_preview
from app.config import Settings


ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "docs/handoff/eval_samples/builder_baseline_cases.json"
OUTPUT = Path(__file__).resolve().parent / "data/agent_eval"


async def main(case_id: str) -> None:
    cases = json.loads(CASES.read_text())
    case = next((item for item in cases if item["id"] == case_id), None)
    if case is None:
        raise SystemExit(f"Unknown case: {case_id}")
    prompt = case.get("prompt")
    if not prompt:
        sample = (CASES.parent / case["prompt_file"]).read_text()
        prompt = sample.split("```text\n", 1)[1].split("\n```", 1)[0]
    settings = Settings()
    settings.model_provider = "ollama"
    settings.ollama_model = args.model
    settings.ollama_num_ctx = 16384
    settings.agent_build_debug_dir = ""
    if args.teaching and case["kind"] == "new":
        from app import teaching_builder as tb
        from fastapi import HTTPException
        stages = {}
        result = {"case": case_id, "model": args.model, "stages_ms": stages}
        async def run(stage, body):
            started = time.monotonic()
            try:
                return await tb.preview(stage, settings, body, [])
            finally:
                stages[stage] = round(1000 * (time.monotonic() - started))
        with patch.object(tb, "complete", wraps=tb.complete) as calls:
            try:
                plan = (await run("plan", tb.PlanRequest(prompt=prompt))).plan
                result["mode"] = plan.mode
                body = tb.BuildRequest(plan=plan, prompt=prompt)
                preview = await run("base", body)
                if plan.mode != "chat":
                    preview = await run("page", body)
                unmet = sum(c.status == "unmet" for c in preview.requirement_checks)
                result.update(status="partial" if unmet else "preview", unmet=unmet)
            except HTTPException as exc:
                result.update(status="failed", reason=exc.detail["code"], diagnostic=exc.detail["diagnostic"])
            result["calls"] = calls.await_count
        print(json.dumps(result, ensure_ascii=False))
        return
    OUTPUT.mkdir(parents=True, exist_ok=True)
    try:
        if case["kind"] == "modify":
            base_file = OUTPUT / f"{case['base_case']}.json"
            if not base_file.exists():
                raise FileNotFoundError(f"Run base case first: {case['base_case']}")
            base_spec = json.loads(base_file.read_text())["spec"]
            preview = await asyncio.wait_for(build_agent_patch_preview(settings, prompt, base_spec), timeout=180)
        else:
            if args.trace_stages and settings.agent_builder_pipeline == "staged":
                from app import agent_builder_staged
                real_complete = agent_builder_staged.complete
                stage_number = 0

                async def traced_complete(*call_args, **call_kwargs):
                    nonlocal stage_number
                    result = await real_complete(*call_args, **call_kwargs)
                    stage_number += 1
                    target = OUTPUT / f"{case_id}-stage-{stage_number}.json"
                    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                        handle.write(result.text)
                    return result

                with patch.object(agent_builder_staged, "complete", side_effect=traced_complete):
                    preview = await asyncio.wait_for(build_agent_preview(settings, prompt), timeout=180)
            else:
                preview = await asyncio.wait_for(build_agent_preview(settings, prompt), timeout=180)
    except Exception as exc:
        summary = {"case": case_id, "status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
    else:
        private = OUTPUT / f"{case_id}.json"
        private.write_text(preview.model_dump_json(indent=2))
        workspace = preview.spec.workspace
        summary = {
            "case": case_id, "status": "generated", "model": preview.model_used,
            "name": preview.spec.name, "template": preview.spec.template,
            "has_workspace": workspace is not None,
            "file_paths": [item.path for item in workspace.files or []] if workspace else [],
            "capability_kinds": [item.kind for item in workspace.capabilities or []] if workspace else [],
            "warnings": preview.warnings,
            "checks": case["checks"],
            "private_result": str(private),
        }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case_id")
    parser.add_argument("--model", default="gemma4:12b")
    parser.add_argument("--teaching", action="store_true", help="Run new teaching stages and report metadata only")
    parser.add_argument("--trace-stages", action="store_true", help="Save private stage outputs to ignored local directory")
    args = parser.parse_args()
    asyncio.run(main(args.case_id))
