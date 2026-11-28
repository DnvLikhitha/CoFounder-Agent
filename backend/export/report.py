"""Build downloads from accepted results and their verified source references."""
from datetime import datetime

from backend.context import ReportData
from backend.export.markdown_writer import generate_markdown
from backend.export.pdf_generator import generate_pdf
from backend.export.pptx_generator import generate_pptx
from backend.graph.agents import AGENTS


def export_run(run, format):
    context = ReportData(run_id=str(run["run_id"]), problem_raw=run["input"]["problem"],
                         domain=run["input"].get("domain"), geography=run["input"].get("geography"),
                         created_at=run["created_at"],
                         completed_at=datetime.fromisoformat(run["completed_at"])
                         if run["completed_at"] else run["created_at"])
    notices = []
    if run["status"] == "partial":
        notices.append("Partial startup plan.")
    for step in run["steps"]:
        key = step["id"]
        if key in AGENTS and step["status"] == "succeeded" and (content := step.get("content")):
            setattr(context, key, content.get("problem_refined", "") if key == "problem_refined" else content)
        elif key in AGENTS:
            notices.append(f"{step['label']} is unavailable.")
        notices.extend(f"{step['label']}. {warning}" for warning in step.get("warnings", []))
        context.research_sources.update({source["url"]: source for source in step.get("sources", [])})
    if not context.pitch_deck and format == "pptx":
        notices.append("Pitch deck slides are unavailable.")
    notice = " ".join(notices)
    if format == "markdown":
        return generate_markdown(context, notice=notice).encode(), "text/markdown"
    if format == "pdf":
        return generate_pdf(context, notice=notice), "application/pdf"
    return generate_pptx(context, notice=notice), "application/vnd.openxmlformats-officedocument.presentationml.presentation"
