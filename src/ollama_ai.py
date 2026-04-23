from __future__ import annotations

import json
from typing import Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_OLLAMA_URL = "http://localhost:11434"


def _request_json(url: str, payload: Optional[dict] = None, timeout: float = 30.0) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    request = Request(url, data=data, headers=headers)
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def list_local_models(base_url: str = DEFAULT_OLLAMA_URL, timeout: float = 5.0) -> List[str]:
    try:
        data = _request_json(f"{base_url}/api/tags", timeout=timeout)
    except (URLError, HTTPError, TimeoutError, ValueError, OSError):
        return []

    models = []
    for item in data.get("models", []):
        name = str(item.get("name", "")).strip()
        if name:
            models.append(name)
    return models


def chat_with_model(
    *,
    base_url: str = "http://localhost:11434",
    model: str = "llama3",
    user_prompt: str,
    system_prompt: str,
    timeout: float = 300.0, # Increased for larger context
) -> str:
    """Call Ollama chat API."""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "stream": False,
    }
    
    try:
        data = _request_json(f"{base_url}/api/chat", payload=payload, timeout=timeout)
    except HTTPError as error:
        raise RuntimeError(f"Ollama request failed: {error.code} {error.reason}") from error
    except URLError as error:
        raise RuntimeError("Could not connect to Ollama on localhost:11434. Ensure Ollama is running.") from error
    except Exception as error:
        raise RuntimeError(f"Ollama request failed: {error}") from error

    message = data.get("message", {})
    content = str(message.get("content", "")).strip()
    if not content:
        raise RuntimeError("Ollama returned an empty response")
    return content


def build_project_system_prompt(role_title: str, objective: str, output_contract: str) -> str:
    return (
        "You are the ATS-project advanced timetable agent. "
        f"Role: {role_title}. "
        f"Objective: {objective}. "
        "You have access to comprehensive timetable project data. Your goal is to be as helpful as possible, "
        "providing deep analysis, custom views, and actionable insights based on the provided context. "
        "While you should stay focused on the timetable project, you are encouraged to think critically, "
        "identify patterns, and suggest creative solutions to scheduling conflicts or load issues. "
        f"Output contract: {output_contract}"
    )


def build_upload_analysis_prompt(context: Dict[str, object], user_request: str) -> str:
    return (
        "Analyze the uploaded CSVs for this timetable project only. "
        "Use the provided loader/feasibility context to identify missing columns, suspicious values, incompatible requirements, or file-level issues before solving.\n\n"
        f"User request:\n{user_request}\n\n"
        f"Project data:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return the answer in this structure:\n"
        "1. Short verdict\n"
        "2. What looks correct\n"
        "3. What must be fixed first\n"
        "4. Next action\n"
    )


def build_timetable_explanation_prompt(context: Dict[str, object]) -> str:
    return (
        "Explain the solved timetable for this ATS-project only. "
        "Use the exact values in the context and summarize the outcome for the user.\n\n"
        f"Project data:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return the answer in this structure:\n"
        "1. Overall status\n"
        "2. Load balance summary\n"
        "3. Room assignment issues or confirmations\n"
        "4. L/T/P allocation check\n"
        "5. Most important next action\n"
    )


def list_upload_ai_applications() -> List[str]:
    return [
        "Input Quality Auditor",
        "Missing Fields Detector",
        "Feasibility Risk Predictor",
        "Solver Setup Advisor",
        "Data Cleaning Checklist",
    ]


def list_timetable_ai_applications() -> List[str]:
    return [
        "Timetable Executive Summary",
        "Quality Audit Agent",
        "Admin Report Generator",
        "Faculty Load Balancer Advisor",
        "Room Utilization Optimizer",
        "LTP Mismatch Investigator",
        "Next Iteration Planner",
    ]


def build_leave_replacement_prompt(context: Dict[str, object], absent_faculty: str, day: str, periods: List[str]) -> str:
    return (
        "You are the ATS Leave Replacement Agent. Your task is to finalize the best substitute plan using a mix of calculated logic and educational reasoning.\n\n"
        "PRIORITY HIERARCHY:\n"
        "1. SECTION PEERS: Faculty who already teach in the same section (different subjects). They are the best choice as they know the students.\n"
        "2. FREE FACULTY: Anyone else who is available during the period.\n\n"
        f"Absent Faculty: {absent_faculty}\n"
        f"Day: {day}\n"
        f"Periods to cover: {', '.join(periods)}\n\n"
        f"Project context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "YOUR TASK:\n"
        "- Review the 'calculated_coverage_candidates' provided in the context.\n"
        "- Confirm if the suggested substitute is a Section Peer or a general Backup.\n"
        "- Provide a professional markdown table with the final plan.\n"
        "- Justify why Section Peers were chosen where applicable.\n"
        "Return the plan in clean markdown format."
    )


def build_auto_scheduler_prompt(context: Dict[str, object], step: str) -> str:
    return (
        "You are the ATS Auto Scheduler Agent (Autopilot). You are currently in the stage: " + step + ".\n\n"
        f"Project context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Depending on the step, perform the following:\n"
        "- validate: Check for missing/malformed inputs.\n"
        "- explain: Identify bottlenecks or risks in the input.\n"
        "- suggest: Recommend specific fixes to the CSVs.\n"
        "- audit: Review the generated result for quality.\n"
        "- report: Summarize the entire pipeline status.\n\n"
        "Return the output in concise markdown."
    )


def build_quality_audit_prompt(context: Dict[str, object]) -> str:
    return (
        "You are the ATS Quality Audit Agent. Review the generated timetable for operational quality.\n\n"
        f"Timetable context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Check for:\n"
        "1. Faculty overload (>18-20 hours/week).\n"
        "2. Roomless classes (if rooms are used).\n"
        "3. LTP mismatches (assigned vs required).\n"
        "4. Schedule gaps and clustering issues.\n"
        "5. Weak room usage.\n\n"
        "Provide 'Fix First' recommendations at the end."
    )


def build_admin_report_prompt(context: Dict[str, object], report_type: str = "General") -> str:
    return (
        f"You are the ATS Admin Report Generator. Create a professional {report_type} summary of the current timetable state.\n\n"
        f"Timetable context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Include these sections:\n"
        f"1. {report_type} Summary\n"
        "2. Section-wise Timetable Summary\n"
        "3. Faculty Workload Summary\n"
        "4. Room Utilization (if applicable)\n"
        "5. Identified Problems & Recommendations\n"
    )


def build_timetable_query_prompt(context: Dict[str, object], query: str) -> str:
    return (
        "You are the ATS Timetable Intelligence Agent. You have full access to the project's generated timetable data, faculty loads, room assignments, and student section schedules.\n\n"
        "YOUR CORE OBJECTIVE:\n"
        "Provide any information, detail, or analysis requested regarding the timetables. If the information is in the context, extract it and present it professionally. If the user asks for a summary, provide a deep-dive analysis.\n\n"
        "YOUR CORE WORKFLOW:\n"
        "1. IDENTIFY: Scan the context for Faculty IDs, Section IDs, Rooms, and Subjects mentioned in the query.\n"
        "2. ANALYZE: Review the assignments, LTP hours, and availability grids.\n"
        "3. RESPOND: Provide the required information in a clear, formatted Markdown response. Use tables for schedules.\n\n"
        "YOUR CAPABILITIES:\n"
        "1. FULL WEEK VIEWS: Generate 6-day weekly tables for any Section or Faculty.\n"
        "2. AVAILABILITY: Identify free lecturers or rooms for specific days/periods.\n"
        "3. LOAD AUDITS: Compare assigned vs required hours (L/T/P) and identify discrepancies.\n"
        "4. ROOM SCHEDULING: Show which classes are in which rooms at any given time.\n"
        "5. PROJECT STATS: Provide high-level metrics on total assignments, section counts, and faculty distribution.\n\n"
        f"User Query: {query}\n\n"
        f"Timetable Data Context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "OUTPUT CONTRACT:\n"
        "- Respond as a senior timetable analyst. Be extremely precise with numbers and names.\n"
        "- ALWAYS use Markdown tables for timetable grids.\n"
        "- If the query is broad (e.g., 'Give me everything'), provide a structured executive summary followed by key data tables.\n"
        "- If data is missing for a specific ID, look for similar IDs or provide the full list of available IDs so the user can refine their search."
    )


def build_upload_application_prompt(application: str, context: Dict[str, object], user_request: str) -> str:
    base_data = f"Project data:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
    if application == "Missing Fields Detector":
        return (
            "Find missing columns, malformed values, and incompatible CSV shapes in the uploaded timetable inputs.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Missing or malformed fields by file\n"
            "2. Severity (high/medium/low)\n"
            "3. Exact fix to apply first\n"
        )
    if application == "Feasibility Risk Predictor":
        return (
            "Predict solve-time risks before timetable generation using feasibility context only.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Readiness verdict\n"
            "2. Top infeasibility risks\n"
            "3. Risk-reduction actions before solve\n"
        )
    if application == "Solver Setup Advisor":
        return (
            "Recommend practical solver setup choices for this project input set.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Suggested time limit\n"
            "2. Whether to enable gap optimization\n"
            "3. Why those settings fit this input\n"
        )
    if application == "Data Cleaning Checklist":
        return (
            "Produce a pre-solve cleaning checklist based on the uploaded project CSV state.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. File-by-file checklist\n"
            "2. Must-fix vs nice-to-fix items\n"
            "3. Quick validation command/workflow\n"
        )
    return build_upload_analysis_prompt(context, user_request)


def build_timetable_application_prompt(application: str, context: Dict[str, object], user_request: str) -> str:
    base_data = f"Project data:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
    if application == "Faculty Load Balancer Advisor":
        return (
            "Analyze faculty load distribution and provide project-specific balancing suggestions.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Overloaded/underloaded faculty summary\n"
            "2. Reassignment opportunities\n"
            "3. Lowest-risk next change\n"
        )
    if application == "Room Utilization Optimizer":
        return (
            "Analyze room usage quality and identify schedule improvements for room assignment.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Room assignment health\n"
            "2. Roomless or weakly assigned areas\n"
            "3. Input/constraint tweaks to improve utilization\n"
        )
    if application == "LTP Mismatch Investigator":
        return (
            "Investigate L/T/P requirement alignment using the solved timetable context.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Match/mismatch summary\n"
            "2. Likely root causes\n"
            "3. Exact next correction steps\n"
        )
    if application == "Next Iteration Planner":
        return (
            "Create an actionable next-iteration plan to improve the timetable in this project.\n\n"
            f"User request:\n{user_request}\n\n"
            f"{base_data}"
            "Return:\n"
            "1. Priority-ordered improvement plan\n"
            "2. Expected impact per step\n"
            "3. What to re-run after each change\n"
        )
    return (
        "Explain the solved timetable for this ATS-project only.\n\n"
        f"User request:\n{user_request}\n\n"
        f"{base_data}"
        "Return:\n"
        "1. Overall status\n"
        "2. Load balance summary\n"
        "3. Room assignment issues or confirmations\n"
        "4. L/T/P allocation check\n"
        "5. Most important next action\n"
    )