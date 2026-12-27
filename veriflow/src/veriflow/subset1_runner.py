from __future__ import annotations

import argparse
import json
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from playwright.sync_api import Page, Response, sync_playwright


@dataclass
class ErrorRecord:
    kind: str
    message: str
    url: str | None = None
    status: int | None = None
    viewport: str | None = None


@dataclass
class ClickCandidate:
    index: int
    tag: str
    text: str
    href: str | None
    selector: str
    viewport: str


@dataclass
class ScreenshotRecord:
    viewport: str
    label: str
    relative_path: str


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _collect_candidates(page: Page, viewport_name: str, max_clicks: int) -> list[ClickCandidate]:
    raw_items: list[dict[str, Any]] = page.evaluate(
        """() => {
            const els = Array.from(document.querySelectorAll('a, button, [role="button"]'));
            const out = [];
            for (const el of els) {
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                const visible = rect.width > 0 && rect.height > 0
                    && style.visibility !== 'hidden' && style.display !== 'none';
                if (!visible) continue;
                const tag = el.tagName.toLowerCase();
                const text = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
                const href = tag === 'a' ? el.getAttribute('href') : null;
                out.push({ tag, text, href });
            }
            return out;
        }"""
    )

    candidates: list[ClickCandidate] = []
    base_url = page.url
    for idx, item in enumerate(raw_items[:max_clicks]):
        href_raw = item.get("href")
        resolved_href = urljoin(base_url, href_raw) if href_raw else None
        tag = str(item.get("tag") or "element")
        candidates.append(
            ClickCandidate(
                index=idx,
                tag=tag,
                text=str(item.get("text") or ""),
                href=resolved_href,
                selector=f"{tag} >> nth={idx}",
                viewport=viewport_name,
            )
        )
    return candidates


def run_subset1(
    url: str,
    out_dir: Path,
    max_clicks: int = 12,
    max_shots: int = 6,
    timeout_ms: int = 20000,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    shots_dir = out_dir / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    viewports = [
        ("desktop", {"width": 1280, "height": 800}),
        ("mobile", {"width": 390, "height": 844}),
    ]

    errors: list[ErrorRecord] = []
    candidates: list[ClickCandidate] = []
    screenshots: list[ScreenshotRecord] = []
    visited_urls: list[str] = []
    started_at = _utc_now_iso()
    runner_status = "ok"

    try:
        with sync_playwright() as p:
            executable_path = shutil.which("chromium") or shutil.which("google-chrome")
            launch_kwargs: dict[str, Any] = {"headless": True}
            if executable_path and os.environ.get("VERIFLOW_USE_SYSTEM_BROWSER") == "1":
                launch_kwargs["executable_path"] = executable_path

            browser = p.chromium.launch(**launch_kwargs)
            try:
                for vp_name, vp_size in viewports:
                    context = browser.new_context(viewport=vp_size)
                    page = context.new_page()
                    page.set_default_timeout(timeout_ms)

                    def on_console(msg: Any) -> None:
                        if msg.type == "error":
                            errors.append(
                                ErrorRecord(
                                    kind="console.error",
                                    message=msg.text[:500],
                                    url=page.url,
                                    viewport=vp_name,
                                )
                            )

                    def on_page_error(exc: Exception) -> None:
                        errors.append(
                            ErrorRecord(
                                kind="pageerror",
                                message=str(exc)[:500],
                                url=page.url,
                                viewport=vp_name,
                            )
                        )

                    def on_response(resp: Response) -> None:
                        if resp.status >= 400:
                            errors.append(
                                ErrorRecord(
                                    kind="http_error",
                                    message=f"HTTP {resp.status} {resp.status_text}",
                                    url=resp.url,
                                    status=resp.status,
                                    viewport=vp_name,
                                )
                            )

                    page.on("console", on_console)
                    page.on("pageerror", on_page_error)
                    page.on("response", on_response)

                    try:
                        page.goto(url, wait_until="domcontentloaded")
                        visited_urls.append(page.url)
                    except Exception as exc:
                        errors.append(
                            ErrorRecord(
                                kind="navigation_error",
                                message=str(exc)[:500],
                                url=url,
                                viewport=vp_name,
                            )
                        )
                        context.close()
                        continue

                    if len(screenshots) < max_shots:
                        filename = f"{vp_name}_00_initial.png"
                        page.screenshot(path=str(shots_dir / filename), full_page=True)
                        screenshots.append(
                            ScreenshotRecord(
                                viewport=vp_name,
                                label="initial",
                                relative_path=f"artifacts/screenshots/{filename}",
                            )
                        )

                    remaining_clicks = max(0, max_clicks - len(candidates))
                    vp_candidates = _collect_candidates(page, vp_name, remaining_clicks)
                    candidates.extend(vp_candidates)

                    if vp_candidates and len(screenshots) < max_shots:
                        first = vp_candidates[0]
                        if first.href and first.href.startswith(("http://", "https://")):
                            try:
                                page.goto(first.href, wait_until="domcontentloaded")
                                visited_urls.append(page.url)
                                filename = f"{vp_name}_01_after_nav.png"
                                page.screenshot(path=str(shots_dir / filename), full_page=True)
                                screenshots.append(
                                    ScreenshotRecord(
                                        viewport=vp_name,
                                        label="after_nav",
                                        relative_path=f"artifacts/screenshots/{filename}",
                                    )
                                )
                            except Exception as exc:
                                errors.append(
                                    ErrorRecord(
                                        kind="nav_candidate_error",
                                        message=str(exc)[:500],
                                        url=first.href,
                                        viewport=vp_name,
                                    )
                                )

                    context.close()
            finally:
                browser.close()
    except Exception as exc:
        runner_status = "browser_launch_failed"
        errors.append(
            ErrorRecord(
                kind="playwright_error",
                message=f"{type(exc).__name__}: {exc}"[:500],
                url=url,
                viewport="all",
            )
        )

    report: dict[str, Any] = {
        "status": runner_status,
        "target_url": url,
        "started_at": started_at,
        "finished_at": _utc_now_iso(),
        "visited_urls": visited_urls,
        "summary": {
            "total_clicks": len(candidates),
            "total_errors": len(errors),
            "screenshots_captured": len(screenshots),
        },
        "candidates": [asdict(c) for c in candidates],
        "errors": [asdict(e) for e in errors],
        "screenshots": [asdict(s) for s in screenshots],
    }

    report_path = out_dir / "telemetry_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Veriflow Subset 1 Playwright telemetry runner")
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-clicks", type=int, default=12)
    parser.add_argument("--max-shots", type=int, default=6)
    parser.add_argument("--timeout-ms", type=int, default=20000)
    args = parser.parse_args()

    out_dir = Path(args.out)
    report = run_subset1(
        url=args.url,
        out_dir=out_dir,
        max_clicks=args.max_clicks,
        max_shots=args.max_shots,
        timeout_ms=args.timeout_ms,
    )
    summary = report["summary"]
    print(
        f"Runner complete ({report['status']}): clicks={summary['total_clicks']} "
        f"errors={summary['total_errors']} -> {out_dir / 'telemetry_report.json'}"
    )


if __name__ == "__main__":
    main()
    