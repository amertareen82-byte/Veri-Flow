import json
import subprocess
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
PIPELINE = ROOT / "veriflow" / "src" / "veriflow" / "subset5_pipeline.py"
RUNS_BASE = Path("/tmp/vf_web_runs")
RUNS_BASE.mkdir(parents=True, exist_ok=True)
DB_PATH = RUNS_BASE / "veriflow_web_state.sqlite"
INDEX_HTML = ROOT / "web" / "index.html"

app = FastAPI(title="Veriflow QA", docs_url=None, redoc_url=None)


class RunRequest(BaseModel):
    url: str
    max_clicks: int = 6
    max_shots: int = 4
    require_live_ai: bool = True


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
    run_dir = RUNS_BASE / run_id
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

    return {
        "run_id": run_id,
        "url": url,
        "exit_code": proc.returncode,
        "final_status": manifest.get("final_status", "UNKNOWN"),
        "regression": manifest.get("regression", False),
        "mode": analysis.get("mode", "UNKNOWN"),
        "analysis": analysis,
        "report": report,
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
    path = RUNS_BASE / run_id / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Report not found")
    return FileResponse(path)
