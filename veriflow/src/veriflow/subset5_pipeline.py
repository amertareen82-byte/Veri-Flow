from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _slugify_url(url: str) -> str:
    cleaned = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", cleaned).strip("_").lower()
    return (slug[:48] or "target")


def _ensure_src_on_path() -> None:
    """Ensure veriflow/src is importable regardless of current working directory."""
    here = Path(__file__).resolve()
    src_dir = here.parent.parent
    if src_dir.is_dir() and str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))


def _load_subset(module_name: str) -> Any:
    _ensure_src_on_path()
    try:
        return importlib.import_module(f"veriflow.{module_name}")
    except ModuleNotFoundError:
        module_dir = Path(__file__).resolve().parent
        if str(module_dir) not in sys.path:
            sys.path.insert(0, str(module_dir))
        return importlib.import_module(module_name)


def _clean_run_artifacts(run_dir: Path) -> None:
    artifacts_dir = run_dir / "artifacts"
    if artifacts_dir.exists():
        shutil.rmtree(artifacts_dir)
    for name in ("analysis.json", "report.json", "report.md", "report.html", "pipeline_manifest.json"):
        target = run_dir / name
        if target.exists():
            target.unlink()


def _load_urls_file(urls_file: Path) -> list[str]:
    urls: list[str] = []
    for raw in urls_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            urls.append(line)
    if not urls:
        raise ValueError(f"No valid URLs found in {urls_file}")
    return urls


def run_pipeline(
    url: str,
    run_dir: Path,
    db_path: Path,
    run_id: str | None = None,
    model: str = "gemini-3.5-flash-lite",
    max_clicks: int = 12,
    max_shots: int = 6,
    timeout_ms: int = 20000,
    clean_artifacts: bool = False,
    require_live_ai: bool = False,
) -> dict[str, Any]:
    if require_live_ai and not os.environ.get("GEMINI_API_KEY"):
        raise RuntimeError("--require-live-ai set, but GEMINI_API_KEY is not exported in the environment.")

    started_at = _utc_now_iso()
    run_dir.mkdir(parents=True, exist_ok=True)
    if clean_artifacts:
        _clean_run_artifacts(run_dir)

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

    mode = str(analysis.get("mode", "unknown"))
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
                "mode": mode,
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

    if require_live_ai and mode != "GEMINI_LIVE":
        reason = analysis.get("fallback_reason", "unknown reason")
        raise RuntimeError(f"--require-live-ai set, but Subset 2 ran in mode={mode} ({reason})")

    return manifest


def _evaluate_gate(
    manifests: list[dict[str, Any]],
    fail_on_regression: bool,
    fail_on_status: str | None,
) -> list[str]:
    failures: list[str] = []
    blocked_status = fail_on_status.strip().upper() if fail_on_status else None

    for m in manifests:
        rid = m.get("run_id", "unknown")
        status = str(m.get("final_status", "UNKNOWN")).upper()
        reg = bool(m.get("regression_detected", False))
        if fail_on_regression and reg:
            failures.append(f"{rid}: regression detected")
        if blocked_status and status == blocked_status:
            failures.append(f"{rid}: status={status} matched --fail-on-status={blocked_status}")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 5 end-to-end QA pipeline")
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--url", help="Single target URL to test")
    target_group.add_argument("--urls-file", help="Path to a text file with one target URL per line")

    parser.add_argument("--run-dir", required=True, help="Directory for run artifacts and reports")
    parser.add_argument("--db", required=True, help="Path to SQLite state DB")
    parser.add_argument("--run-id", default=None, help="Optional run identifier (or prefix in batch mode)")
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="Gemini model for Subset 2")
    parser.add_argument("--max-clicks", type=int, default=12)
    parser.add_argument("--max-shots", type=int, default=6)
    parser.add_argument("--timeout-ms", type=int, default=20000)
    parser.add_argument("--clean-artifacts", action="store_true", help="Remove stale artifacts/reports before running")
    parser.add_argument("--require-live-ai", action="store_true", help="Fail if GEMINI_API_KEY is missing or mode != GEMINI_LIVE")
    parser.add_argument("--fail-on-regression", action="store_true", help="Exit non-zero if any run detects a regression")
    parser.add_argument("--fail-on-status", default=None, help="Exit non-zero if final_status matches (e.g., FAIL)")
    args = parser.parse_args()

    base_run_dir = Path(args.run_dir)
    db_path = Path(args.db)
    manifests: list[dict[str, Any]] = []

    try:
        if args.url:
            manifest = run_pipeline(
                url=args.url,
                run_dir=base_run_dir,
                db_path=db_path,
                run_id=args.run_id,
                model=args.model,
                max_clicks=args.max_clicks,
                max_shots=args.max_shots,
                timeout_ms=args.timeout_ms,
                clean_artifacts=args.clean_artifacts,
                require_live_ai=args.require_live_ai,
            )
            manifests.append(manifest)
            print(
                f"Pipeline complete: run_id={manifest['run_id']} status={manifest['final_status']} "
                f"mode={manifest['stages']['subset2_brain']['mode']} regression={manifest['regression_detected']} "
                f"runs_in_db={manifest['stages']['subset3_state_tracker']['total_runs_in_db']} "
                f"-> {base_run_dir / 'pipeline_manifest.json'}"
            )
        else:
            urls = _load_urls_file(Path(args.urls_file))
            stamp = _utc_stamp()
            base_run_dir.mkdir(parents=True, exist_ok=True)
            prefix = args.run_id or f"batch_{stamp}"
            for idx, url in enumerate(urls, start=1):
                slug = _slugify_url(url)
                item_dir = base_run_dir / f"{stamp}_{idx:02d}_{slug}"
                item_run_id = f"{prefix}_{idx:02d}_{slug}"
                manifest = run_pipeline(
                    url=url,
                    run_dir=item_dir,
                    db_path=db_path,
                    run_id=item_run_id,
                    model=args.model,
                    max_clicks=args.max_clicks,
                    max_shots=args.max_shots,
                    timeout_ms=args.timeout_ms,
                    clean_artifacts=args.clean_artifacts,
                    require_live_ai=args.require_live_ai,
                )
                manifests.append(manifest)
                print(
                    f"[{idx}/{len(urls)}] run_id={manifest['run_id']} status={manifest['final_status']} "
                    f"mode={manifest['stages']['subset2_brain']['mode']} regression={manifest['regression_detected']} "
                    f"-> {item_dir / 'pipeline_manifest.json'}"
                )

            batch_manifest_path = base_run_dir / f"batch_manifest_{stamp}.json"
            batch_manifest = {
                "pipeline": "veriflow_subset5_batch",
                "total_urls": len(urls),
                "finished_at": _utc_now_iso(),
                "runs": manifests,
            }
            batch_manifest_path.write_text(json.dumps(batch_manifest, indent=2), encoding="utf-8")
            print(f"Batch complete: {len(manifests)} URLs -> {batch_manifest_path}")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)

    gate_failures = _evaluate_gate(
        manifests=manifests,
        fail_on_regression=args.fail_on_regression,
        fail_on_status=args.fail_on_status,
    )
    if gate_failures:
        for msg in gate_failures:
            print(f"CI GATE FAILED: {msg}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
    