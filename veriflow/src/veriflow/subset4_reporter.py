from __future__ import annotations

import argparse
import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _load_json(path: Path, required: bool = True) -> dict[str, Any]:
    if not path.exists():
        if required:
            raise FileNotFoundError(f"Missing required file: {path}")
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def run_subset4(run_dir: Path) -> dict[str, Any]:
    telemetry = _load_json(run_dir / "artifacts" / "telemetry_report.json", required=True)
    analysis = _load_json(run_dir / "analysis.json", required=True)
    state = _load_json(run_dir / "state.json", required=False)

    target_url = str(analysis.get("target_url") or telemetry.get("target_url") or "")
    overall_status = str(analysis.get("overall_status", "UNKNOWN")).upper()
    mode = str(analysis.get("mode", "UNKNOWN"))
    run_id = str(state.get("run_id") or run_dir.name)
    regression_detected = bool(state.get("regression_detected", False))
    regression_reason = str(state.get("regression_reason") or "none")

    summary_t = telemetry.get("summary", {})
    summary_a = analysis.get("summary", {})
    findings = analysis.get("findings", [])
    screenshots = telemetry.get("screenshots", [])
    errors = telemetry.get("errors", [])

    report_payload: dict[str, Any] = {
        "run_id": run_id,
        "target_url": target_url,
        "generated_at": _utc_now_iso(),
        "overall_status": overall_status,
        "analysis_mode": mode,
        "regression_detected": regression_detected,
        "regression_reason": regression_reason,
        "metrics": {
            "total_clicks": int(summary_t.get("total_clicks", 0)),
            "total_errors": int(summary_t.get("total_errors", len(errors))),
            "screenshots_captured": int(summary_t.get("screenshots_captured", len(screenshots))),
            "findings_count": int(summary_a.get("findings_count", len(findings))),
        },
        "findings": findings,
        "screenshots": screenshots,
    }

    json_out = run_dir / "report.json"
    json_out.write_text(json.dumps(report_payload, indent=2), encoding="utf-8")

    md_lines = [
        f"# Veriflow QA Report — `{html.unescape(target_url)}`",
        "",
        f"- **Run ID:** `{run_id}`",
        f"- **Status:** **{overall_status}** (`{mode}`)",
        f"- **Regression:** `{regression_detected}` ({regression_reason})",
        f"- **Clicks:** {report_payload['metrics']['total_clicks']} | "
        f"**Errors:** {report_payload['metrics']['total_errors']} | "
        f"**Screenshots:** {report_payload['metrics']['screenshots_captured']} | "
        f"**Findings:** {report_payload['metrics']['findings_count']}",
        "",
        "## Findings",
    ]
    if findings:
        for item in findings:
            md_lines.append(
                f"- **[{item.get('severity', 'info')}]** {item.get('title', 'Finding')}: {item.get('description', '')}"
            )
    else:
        md_lines.append("- No findings reported.")

    md_lines.extend(["", "## Screenshots"])
    if screenshots:
        for shot in screenshots:
            md_lines.append(
                f"- `{shot.get('viewport', 'unknown')}` / `{shot.get('label', '')}`: `{shot.get('relative_path', '')}`"
            )
    else:
        md_lines.append("- No screenshots captured.")

    md_out = run_dir / "report.md"
    md_out.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    findings_html = (
        "<ul>"
        + "".join(
            f"<li><strong>[{html.escape(str(f.get('severity', 'info')))}]</strong> "
            f"{html.escape(str(f.get('title', 'Finding')))}: {html.escape(str(f.get('description', '')))}</li>"
            for f in findings
        )
        + "</ul>"
        if findings
        else "<p>No findings reported.</p>"
    )

    shots_html = (
        "<ul>"
        + "".join(
            f"<li><code>{html.escape(str(s.get('viewport', '')))}</code> — "
            f"{html.escape(str(s.get('label', '')))} — "
            f"<code>{html.escape(str(s.get('relative_path', '')))}</code></li>"
            for s in screenshots
        )
        + "</ul>"
        if screenshots
        else "<p>No screenshots captured.</p>"
    )

    html_doc = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Veriflow Report — {html.escape(run_id)}</title>
  <style>
    body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #111827; }}
    .badge {{ display: inline-block; padding: 0.25rem 0.6rem; border-radius: 6px; background: #e5e7eb; font-weight: 600; }}
    .grid {{ display: grid; grid-template-columns: repeat(4, minmax(120px, 1fr)); gap: 1rem; margin: 1rem 0; }}
    .card {{ border: 1px solid #d1d5db; border-radius: 8px; padding: 0.85rem; }}
  </style>
</head>
<body>
  <h1>Veriflow QA Report</h1>
  <p><strong>Target:</strong> {html.escape(target_url)} | <strong>Run ID:</strong> {html.escape(run_id)}</p>
  <p><span class="badge">{html.escape(overall_status)}</span> Mode: <code>{html.escape(mode)}</code> | Regression: <code>{regression_detected}</code> ({html.escape(regression_reason)})</p>
  <div class="grid">
    <div class="card"><strong>Clicks</strong><div>{report_payload['metrics']['total_clicks']}</div></div>
    <div class="card"><strong>Errors</strong><div>{report_payload['metrics']['total_errors']}</div></div>
    <div class="card"><strong>Screenshots</strong><div>{report_payload['metrics']['screenshots_captured']}</div></div>
    <div class="card"><strong>Findings</strong><div>{report_payload['metrics']['findings_count']}</div></div>
  </div>
  <h2>Findings</h2>
  {findings_html}
  <h2>Screenshots</h2>
  {shots_html}
</body>
</html>
"""
    html_out = run_dir / "report.html"
    html_out.write_text(html_doc, encoding="utf-8")

    return report_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 4 JSON/Markdown/HTML reporter")
    parser.add_argument("--run-dir", required=True)
    args = parser.parse_args()

    run_dir = Path(args.run_dir)
    payload = run_subset4(run_dir=run_dir)
    print(
        f"Generated reports for run_id={payload['run_id']} status={payload['overall_status']} "
        f"-> {run_dir / 'report.json'}, {run_dir / 'report.md'}, {run_dir / 'report.html'}"
    )


if __name__ == "__main__":
    main()
    