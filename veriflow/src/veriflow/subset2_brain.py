from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_telemetry(run_dir: Path) -> dict[str, Any]:
    telemetry_path = run_dir / "artifacts" / "telemetry_report.json"
    if not telemetry_path.exists():
        raise FileNotFoundError(f"Missing telemetry report: {telemetry_path}")
    return json.loads(telemetry_path.read_text(encoding="utf-8"))


def _resolve_screenshots(run_dir: Path, telemetry: dict[str, Any]) -> list[Path]:
    shots: list[Path] = []
    for entry in telemetry.get("screenshots", []):
        rel = entry.get("relative_path")
        if not rel:
            continue
        shot_path = run_dir / rel
        if shot_path.exists() and shot_path.is_file():
            shots.append(shot_path)
    return shots


def _fallback_analysis(
    target_url: str,
    telemetry: dict[str, Any],
    shots: list[Path],
    reason: str,
) -> dict[str, Any]:
    errors = telemetry.get("errors", [])
    summary = telemetry.get("summary", {})
    findings: list[dict[str, Any]] = []

    if errors:
        for err in errors:
            findings.append(
                {
                    "severity": "high" if err.get("kind") in {"pageerror", "http_error", "navigation_error"} else "medium",
                    "category": str(err.get("kind", "runtime_error")),
                    "title": f"{err.get('kind', 'error')} detected",
                    "description": str(err.get("message", "")),
                    "viewport": err.get("viewport"),
                    "url": err.get("url"),
                }
            )
        overall_status = "FAIL"
    else:
        overall_status = "PASS"

    return {
        "mode": "FALLBACK_OFFLINE",
        "fallback_reason": reason,
        "target_url": target_url,
        "analyzed_at": _utc_now_iso(),
        "overall_status": overall_status,
        "summary": {
            "total_clicks": summary.get("total_clicks", 0),
            "total_errors": len(errors),
            "screenshots_analyzed": len(shots),
            "findings_count": len(findings),
        },
        "findings": findings,
    }


def _gemini_analysis(
    target_url: str,
    telemetry: dict[str, Any],
    shots: list[Path],
    model: str,
    api_key: str,
) -> dict[str, Any]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)

    prompt = (
        "You are Veriflow's QA vision and telemetry analyzer. "
        f"Analyze the target URL ({target_url}), the telemetry JSON, and the attached screenshots. "
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "overall_status": "PASS" | "WARN" | "FAIL",\n'
        '  "findings": [\n'
        "    {\n"
        '      "severity": "low" | "medium" | "high",\n'
        '      "category": "layout" | "navigation" | "console" | "network" | "accessibility" | "content",\n'
        '      "title": "short title",\n'
        '      "description": "specific evidence-based issue or observation",\n'
        '      "viewport": "desktop" | "mobile" | "all"\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        f"Telemetry JSON:\n{json.dumps(telemetry, indent=2)}"
    )

    contents: list[Any] = [prompt]
    for shot in shots:
        contents.append(
            types.Part.from_bytes(
                data=shot.read_bytes(),
                mime_type="image/png",
            )
        )

    response = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.1,
        ),
    )

    raw_text = (response.text or "").strip()
    parsed = json.loads(raw_text)
    findings = parsed.get("findings", [])
    overall_status = str(parsed.get("overall_status", "PASS")).upper()
    if overall_status not in {"PASS", "WARN", "FAIL"}:
        overall_status = "WARN"

    summary = telemetry.get("summary", {})
    return {
        "mode": "GEMINI_LIVE",
        "model": model,
        "target_url": target_url,
        "analyzed_at": _utc_now_iso(),
        "overall_status": overall_status,
        "summary": {
            "total_clicks": summary.get("total_clicks", 0),
            "total_errors": summary.get("total_errors", len(telemetry.get("errors", []))),
            "screenshots_analyzed": len(shots),
            "findings_count": len(findings),
        },
        "findings": findings,
    }


def run_subset2(run_dir: Path, target_url: str, model: str = "gemini-3.5-flash-lite") -> dict[str, Any]:
    telemetry = _load_telemetry(run_dir)
    shots = _resolve_screenshots(run_dir, telemetry)

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        analysis = _fallback_analysis(
            target_url=target_url,
            telemetry=telemetry,
            shots=shots,
            reason="GEMINI_API_KEY/GOOGLE_API_KEY not set in environment",
        )
    else:
        try:
            analysis = _gemini_analysis(
                target_url=target_url,
                telemetry=telemetry,
                shots=shots,
                model=model,
                api_key=api_key,
            )
        except Exception as exc: 
            analysis = _fallback_analysis(
                target_url=target_url,
                telemetry=telemetry,
                shots=shots,
                reason=f"Gemini call failed: {type(exc).__name__}: {exc}",
            )

    out_path = run_dir / "analysis.json"
    out_path.write_text(json.dumps(analysis, indent=2), encoding="utf-8")
    return analysis


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 2 multimodal brain analyzer")
    parser.add_argument("--run-dir", required=True, help="Run directory containing artifacts/telemetry_report.json")
    parser.add_argument("--target-url", required=True)
    parser.add_argument("--model", default="gemini-3.5-flash-lite")
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    analysis = run_subset2(
        run_dir=run_dir,
        target_url=args.target_url,
        model=args.model,
    )
    summary = analysis["summary"]
    print(
        f"Wrote analysis.json (mode={analysis['mode']}, overall_status={analysis['overall_status']}, "
        f"{summary['findings_count']} finding(s), shots={summary['screenshots_analyzed']})"
    )


if __name__ == "__main__":
    main()
