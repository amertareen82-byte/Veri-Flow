from __future__ import annotations

import argparse
import importlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_src_on_path() -> None:
    """Ensure veriflow/src is importable regardless of current working directory."""
    here = Path(__file__).resolve()
    # Expected layout: <repo>/veriflow/src/veriflow/subset5_pipeline.py
    src_dir = here.parent.parent
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


def _load_subset(module_name: str) -> Any:
    _ensure_src_on_path()
    try:
        return importlib.import_module(f"veriflow.{module_name}")
    except ModuleNotFoundError:
        # Fallback if executed directly with sys.path pointing at veriflow/src/veriflow
        module_dir = Path(__file__).resolve().parent
        if str(module_dir) not in sys.path:
            sys.path.insert(0, str(module_dir))
        return importlib.import_module(module_name)


def run_pipeline(
    url: str,
    run_dir: Path,
    db_path: Path,
    run_id: str | None = None,
    model: str = "gemini-3.5-flash-lite",
    max_clicks: int = 12,
    max_shots: int = 6,
    timeout_ms: int = 20000,
) -> dict[str, Any]:
    started_at = _utc_now_iso()
    run_dir.mkdir(parents=True, exist_ok=True)
    artifacts_dir = run_dir / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    effective_run_id = run_id or run_dir.name

    s1 = _load_subset("subset1_runner")
    s2 = _load_subset("subset2_brain")
    s3 = _load_subset("subset3_state_tracker")
    s4 = _load_subset("subset4_reporter")

    telemetry = s1.run_subset1(
        url=url,
        out_dir=artifacts_dir,
        max_clicks=max_clicks,
        max_shots=max_shots,
        timeout_ms=timeout_ms,
    )

    analysis = s2.run_subset2(
        run_dir=run_dir,
        target_url=url,
        model=model,
    )

    state = s3.run_subset3(
        run_dir=run_dir,
        db_path=db_path,
        run_id=effective_run_id,
    )

    report = s4.run_subset4(run_dir=run_dir)

    manifest: dict[str, Any] = {
        "pipeline": "veriflow_subset5",
        "run_id": effective_run_id,
        "target_url": url,
        "started_at": started_at,
        "finished_at": _utc_now_iso(),
        "run_dir": str(run_dir),
        "db_path": str(db_path),
        "stages": {
            "subset1_runner": {
                "status": telemetry.get("status", "unknown"),
                "clicks": telemetry.get("summary", {}).get("total_clicks", 0),
                "errors": telemetry.get("summary", {}).get("total_errors", 0),
                "screenshots": telemetry.get("summary", {}).get("screenshots_captured", 0),
            },
            "subset2_brain": {
                "mode": analysis.get("mode", "unknown"),
                "overall_status": analysis.get("overall_status", "UNKNOWN"),
                "findings": analysis.get("summary", {}).get("findings_count", 0),
            },
            "subset3_state_tracker": {
                "regression_detected": bool(state.get("regression_detected", False)),
                "regression_reason": state.get("regression_reason", "none"),
                "run_hash": state.get("run_hash", ""),
                "total_runs_in_db": state.get("total_runs_in_db", 0),
            },
            "subset4_reporter": {
                "outputs": [
                    str(run_dir / "report.json"),
                    str(run_dir / "report.md"),
                    str(run_dir / "report.html"),
                ],
            },
        },
        "final_status": report.get("overall_status", analysis.get("overall_status", "UNKNOWN")),
        "regression_detected": bool(state.get("regression_detected", False)),
    }

    manifest_path = run_dir / "pipeline_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 5 end-to-end QA pipeline")
    parser.add_argument("--url", required=True, help="Target URL to test")
    parser.add_argument("--run-dir", required=True, help="Directory for run artifacts and reports")
    parser.add_argument("--db", required=True, help="Path to SQLite state DB")
    parser.add_argument("--run-id", default=None, help="Optional run identifier")
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="Gemini model for Subset 2")
    parser.add_argument("--max-clicks", type=int, default=12)
    parser.add_argument("--max-shots", type=int, default=6)
    parser.add_argument("--timeout-ms", type=int, default=20000)
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    manifest = run_pipeline(
        url=args.url,
        run_dir=run_dir,
        db_path=Path(args.db),
        run_id=args.run_id,
        model=args.model,
        max_clicks=args.max_clicks,
        max_shots=args.max_shots,
        timeout_ms=args.timeout_ms,
    )
    print(
        f"Pipeline complete: run_id={manifest['run_id']} status={manifest['final_status']} "
        f"regression={manifest['regression_detected']} runs_in_db={manifest['stages']['subset3_state_tracker']['total_runs_in_db']} "
        f"-> {run_dir / 'pipeline_manifest.json'}"
    )


if __name__ == "__main__":
    main()
    