from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _compute_run_hash(run_id: str, target_url: str, telemetry: dict[str, Any], analysis: dict[str, Any]) -> str:
    payload = json.dumps(
        {
            "run_id": run_id,
            "target_url": target_url,
            "telemetry_summary": telemetry.get("summary", {}),
            "visited_urls": telemetry.get("visited_urls", []),
            "analysis_status": analysis.get("overall_status"),
            "analysis_mode": analysis.get("mode"),
            "findings_count": analysis.get("summary", {}).get("findings_count", 0),
        },
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _init_db(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            target_url TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            overall_status TEXT NOT NULL,
            analysis_mode TEXT NOT NULL,
            total_clicks INTEGER NOT NULL,
            total_errors INTEGER NOT NULL,
            screenshots_count INTEGER NOT NULL,
            findings_count INTEGER NOT NULL,
            run_hash TEXT NOT NULL,
            regression_detected INTEGER NOT NULL,
            regression_reason TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def run_subset3(
    run_dir: Path,
    db_path: Path,
    run_id: str | None = None,
) -> dict[str, Any]:
    telemetry_path = run_dir / "artifacts" / "telemetry_report.json"
    analysis_path = run_dir / "analysis.json"

    if not telemetry_path.exists():
        raise FileNotFoundError(f"Missing telemetry_report.json: {telemetry_path}")
    if not analysis_path.exists():
        raise FileNotFoundError(f"Missing analysis.json: {analysis_path}")

    telemetry: dict[str, Any] = json.loads(telemetry_path.read_text(encoding="utf-8"))
    analysis: dict[str, Any] = json.loads(analysis_path.read_text(encoding="utf-8"))

    target_url = str(analysis.get("target_url") or telemetry.get("target_url") or "")
    effective_run_id = run_id or run_dir.name
    summary_t = telemetry.get("summary", {})
    summary_a = analysis.get("summary", {})

    overall_status = str(analysis.get("overall_status", "UNKNOWN")).upper()
    analysis_mode = str(analysis.get("mode", "UNKNOWN"))
    total_clicks = int(summary_t.get("total_clicks", 0))
    total_errors = int(summary_t.get("total_errors", len(telemetry.get("errors", []))))
    screenshots_count = int(summary_t.get("screenshots_captured", len(telemetry.get("screenshots", []))))
    findings_count = int(summary_a.get("findings_count", len(analysis.get("findings", []))))
    run_hash = _compute_run_hash(effective_run_id, target_url, telemetry, analysis)

    conn = _init_db(db_path)
    try:
        prev = conn.execute(
            """
            SELECT overall_status, total_errors, findings_count, run_hash
            FROM runs
            WHERE target_url = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (target_url,),
        ).fetchone()

        regression_reasons: list[str] = []
        if prev is not None:
            prev_status, prev_errors, prev_findings, prev_hash = prev
            if prev_status == "PASS" and overall_status in {"WARN", "FAIL"}:
                regression_reasons.append(f"status_degraded:{prev_status}->{overall_status}")
            if total_errors > prev_errors:
                regression_reasons.append(f"errors_increased:{prev_errors}->{total_errors}")
            if findings_count > prev_findings:
                regression_reasons.append(f"findings_increased:{prev_findings}->{findings_count}")
            is_duplicate_hash = prev_hash == run_hash
        else:
            is_duplicate_hash = False

        regression_detected = 1 if regression_reasons else 0
        regression_reason = ", ".join(regression_reasons) if regression_reasons else "none"
        recorded_at = _utc_now_iso()

        conn.execute(
            """
            INSERT INTO runs (
                run_id, target_url, recorded_at, overall_status, analysis_mode,
                total_clicks, total_errors, screenshots_count, findings_count,
                run_hash, regression_detected, regression_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                effective_run_id,
                target_url,
                recorded_at,
                overall_status,
                analysis_mode,
                total_clicks,
                total_errors,
                screenshots_count,
                findings_count,
                run_hash,
                regression_detected,
                regression_reason,
            ),
        )
        conn.commit()

        total_recorded = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    finally:
        conn.close()

    state_record: dict[str, Any] = {
        "run_id": effective_run_id,
        "target_url": target_url,
        "recorded_at": recorded_at,
        "overall_status": overall_status,
        "analysis_mode": analysis_mode,
        "total_clicks": total_clicks,
        "total_errors": total_errors,
        "screenshots_count": screenshots_count,
        "findings_count": findings_count,
        "run_hash": run_hash,
        "duplicate_of_previous_hash": is_duplicate_hash,
        "regression_detected": bool(regression_detected),
        "regression_reason": regression_reason,
        "db_path": str(db_path),
        "total_runs_in_db": int(total_recorded),
    }

    state_out = run_dir / "state.json"
    state_out.write_text(json.dumps(state_record, indent=2), encoding="utf-8")
    return state_record


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 3 SQLite state and regression tracker")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--db", required=True, help="Path to SQLite state DB")
    parser.add_argument("--run-id", default=None)
    args = parser.parse_args()

    state = run_subset3(
        run_dir=Path(args.run_dir),
        db_path=Path(args.db),
        run_id=args.run_id,
    )
    print(
        f"Recorded run_id={state['run_id']} status={state['overall_status']} "
        f"regression={state['regression_detected']} runs_in_db={state['total_runs_in_db']} -> {Path(args.run_dir) / 'state.json'}"
    )


if __name__ == "__main__":
    main()
    