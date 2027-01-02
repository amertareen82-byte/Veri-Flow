import json
import re
import subprocess
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
PIPELINE = ROOT / "veriflow" / "src" / "veriflow" / "subset5_pipeline.py"
RUNS_BASE = Path("/tmp/vf_web_runs").resolve()
RUNS_BASE.mkdir(parents=True, exist_ok=True)
DB_PATH = RUNS_BASE / "veriflow_web_state.sqlite"
INDEX_HTML = ROOT / "web" / "index.html"
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
IMG_PATH_RE = re.compile(r"""[^\s"'<>()]+?\.(?:png|jpe?g|webp)""", re.IGNORECASE)

app = FastAPI(title="Veriflow QA", docs_url=None, redoc_url=None)


class RunRequest(BaseModel):
    url: str
    max_clicks: int = 6
    max_shots: int = 4
    require_live_ai: bool = True


def _collect_screenshots(run_dir: Path, payloads: list[dict]) -> list[dict]:
    found: list[tuple[str, Path]] = []
    seen_resolved: set[Path] = set()

    def add_candidate(path: Path, label: str | None = None):
        try:
            resolved = path.resolve()
        except OSError:
            return
        if resolved in seen_resolved or not resolved.is_file():
            return
        if resolved.suffix.lower() not in IMAGE_EXTS:
            return
        if not (resolved.is_relative_to(RUNS_BASE) or resolved.is_relative_to(ROOT)):
            return
        seen_resolved.add(resolved)
        name = label or (resolved.relative_to(run_dir).as_posix() if resolved.is_relative_to(run_dir) else resolved.name)
        found.append((name, resolved))

    if run_dir.exists():
        for p in sorted(run_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                add_candidate(p)

    for obj in payloads:
        text = json.dumps(obj)
        for match in IMG_PATH_RE.findall(text):
            cleaned = match.replace("\\\\", "/")
            cand = Path(cleaned)
            if cand.is_absolute():
                add_candidate(cand, cand.name)
            else:
                add_candidate(run_dir / cleaned, cleaned)
                add_candidate(ROOT / cleaned, cleaned)

    items = []
    for idx, (name, resolved) in enumerate(found):
        if resolved.is_relative_to(run_dir):
            rel = resolved.relative_to(run_dir).as_posix()
            url = f"/api/screenshot/{run_dir.name}/{rel}"
        else:
            url = f"/api/artifact-shot/{run_dir.name}/{idx}"
        items.append({"name": name, "url": url, "_resolved": str(resolved)})

    run_dir_cache = run_dir / "_shot_map.json"
    run_dir_cache.write_text(json.dumps({str(i): it["_resolved"] for i, it in enumerate(items)}), encoding="utf-8")
    return [{"name": it["name"], "url": it["url"]} for it in items]


@app.get("/", response_class=HTMLResponse)
def home():
    if not INDEX_HTML.exists():
        raise HTTPException(status_code=500, detail="web/index.html not found")
    return INDEX_HTML.read_text(encoding="utf-8")


@app.post("/api/run")
def run_qa(req: RunRequest):
    url = req.url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="URL must start with http:// or https://")

    run_id = f"web_{uuid.uuid4().hex[:10]}"
    run_dir = (RUNS_BASE / run_id).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        "python3", str(PIPELINE),
        "--url", url,
        "--run-dir", str(run_dir),
        "--db", str(DB_PATH),
        "--run-id", run_id,
        "--max-clicks", str(max(1, min(req.max_clicks, 20))),
        "--max-shots", str(max(1, min(req.max_shots, 10))),
    ]
    if req.require_live_ai:
        cmd.append("--require-live-ai")

    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)

    manifest_path = run_dir / "pipeline_manifest.json"
    analysis_path = run_dir / "analysis.json"
    report_path = run_dir / "report.json"

    if not manifest_path.exists():
        raise HTTPException(
            status_code=500,
            detail=f"Pipeline failed (exit {proc.returncode}): {proc.stderr or proc.stdout}",
        )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    analysis = json.loads(analysis_path.read_text(encoding="utf-8")) if analysis_path.exists() else {}
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}

    screenshots = _collect_screenshots(run_dir, [manifest, analysis, report])

    return {
        "run_id": run_id,
        "url": url,
        "exit_code": proc.returncode,
        "final_status": manifest.get("final_status", "UNKNOWN"),
        "regression": manifest.get("regression", False),
        "mode": analysis.get("mode", "UNKNOWN"),
        "analysis": analysis,
        "report": report,
        "screenshots": screenshots,
        "links": {
            "html": f"/api/report/{run_id}/report.html",
            "md": f"/api/report/{run_id}/report.md",
            "json": f"/api/report/{run_id}/report.json",
        },
    }


@app.get("/api/report/{run_id}/{filename}")
def get_report(run_id: str, filename: str):
    if filename not in {"report.html", "report.md", "report.json", "analysis.json", "pipeline_manifest.json"}:
        raise HTTPException(status_code=400, detail="Unsupported file")
    run_dir = (RUNS_BASE / run_id).resolve()
    path = (run_dir / filename).resolve()
    if not path.is_relative_to(run_dir) or not path.exists():
        raise HTTPException(status_code=404, detail="Report not found")
    return FileResponse(path)


@app.get("/api/screenshot/{run_id}/{filepath:path}")
def get_screenshot(run_id: str, filepath: str):
    run_dir = (RUNS_BASE / run_id).resolve()
    target = (run_dir / filepath).resolve()
    if not target.is_relative_to(run_dir) or not target.is_file():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    if target.suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported image format")
    return FileResponse(target)


@app.get("/api/artifact-shot/{run_id}/{index}")
def get_artifact_shot(run_id: str, index: str):
    run_dir = (RUNS_BASE / run_id).resolve()
    cache = run_dir / "_shot_map.json"
    if not cache.exists():
        raise HTTPException(status_code=404, detail="Screenshot map not found")
    mapping = json.loads(cache.read_text(encoding="utf-8"))
    raw = mapping.get(index)
    if not raw:
        raise HTTPException(status_code=404, detail="Screenshot not found")
    target = Path(raw).resolve()
    if not target.is_file() or target.suffix.lower() not in IMAGE_EXTS:
        raise HTTPException(status_code=404, detail="Screenshot missing")
    if not (target.is_relative_to(RUNS_BASE) or target.is_relative_to(ROOT)):
        raise HTTPException(status_code=403, detail="Forbidden path")
    return FileResponse(target)
