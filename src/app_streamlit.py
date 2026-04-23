from __future__ import annotations
import csv
import html
import io
import json
import os
import re
import shutil
import tempfile
import time
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st

# Page name constants
_PAGE_LANDING = "landing"
_PAGE_GENERATOR = "generator"
_PAGE_HISTORY = "history"
_PAGE_MANAGE = "manage"
_PAGE_AI_TOOLS = "ai_tools"

# Outputs directory constant
_OUTPUTS_DIR = "outputs"

# Landing page path – resolved once at module load, relative to this script
_LANDING_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "landingpage.md")

# Helper functions for styling
_LIGHT_COLORS = [
    "#e6f7ff", "#e8f5e9", "#fff9c4", "#fff3e0", "#f3e5f5", "#fce4ec",
    "#e0f7fa", "#f1f8e9", "#ffe0f7", "#e0f2f1", "#ede7f6", "#fffde7",
    "#e3f2fd", "#f9fbe7", "#fce4ec", "#e8eaf6",
]


def _course_id_from_cell(value: str) -> str:
    """Extract course/subject id from a cell label."""
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if not v or v == "BREAK" or v.startswith("Total Hours/Week"):
        return ""
    for sep in [" ", "("]:
        if sep in v:
            return v.split(sep, 1)[0].strip()
    return v


def style_section_grid(df: pd.DataFrame) -> pd.io.formats.style.Styler:
    """Return a Styler with light background colors per course id."""
    course_ids = []
    for val in df.to_numpy().ravel().tolist():
        cid = _course_id_from_cell(val)
        if cid and cid not in course_ids:
            course_ids.append(cid)

    color_map = {}
    if course_ids:
        num_colors = len(_LIGHT_COLORS)
        for idx, cid in enumerate(course_ids):
            color_map[cid] = _LIGHT_COLORS[idx % num_colors]

    def _color_cell(val: str) -> str:
        cid = _course_id_from_cell(val)
        if not cid:
            return ""
        color = color_map.get(cid)
        if not color:
            return ""
        return f"background-color: {color}"

    return df.style.applymap(_color_cell)


def _parse_int(value: str) -> int:
    v = (value or "").strip()
    if not v:
        return 0
    try:
        return int(float(v))
    except ValueError:
        return 0


def _normalize_faculty_id(value: object) -> str:
    """Normalize faculty IDs across integer/float/string representations."""
    raw = str(value).strip()
    if not raw:
        return ""
    if raw.endswith(".0"):
        return raw[:-2]
    return raw


@st.cache_data
def build_section_assignment_summary(csv_bytes: bytes) -> Dict[str, List[Dict[str, str]]]:
    """Parse Final Data Format CSV and return section-wise assignment summaries."""
    sections: Dict[str, List[Dict[str, str]]] = {}
    if not csv_bytes:
        return sections

    text_stream = io.StringIO(csv_bytes.decode("utf-8"))
    reader = csv.reader(text_stream)
    next(reader, None)

    for row in reader:
        if not row or not str(row[0]).strip():
            continue
        faculty_id = str(row[0]).strip()
        faculty_name = str(row[1]).strip()
        idx = 3
        while idx + 4 < len(row):
            section_id = str(row[idx]).strip()
            subject = str(row[idx + 1]).strip()
            L = _parse_int(row[idx + 2])
            T = _parse_int(row[idx + 3])
            P = _parse_int(row[idx + 4])
            if section_id and subject and (L or T or P):
                entry = {
                    "Faculty ID": faculty_id,
                    "Faculty Name": faculty_name,
                    "Subject": subject,
                    "L": L,
                    "T": T,
                    "P": P,
                }
                sections.setdefault(section_id, []).append(entry)
            idx += 5
    for section_id in list(sections.keys()):
        sections[section_id] = sorted(
            sections[section_id],
            key=lambda row: (str(row.get("Subject", "")), _faculty_sort_key(row.get("Faculty ID", ""))),
        )
    return dict(sorted(sections.items(), key=lambda item: _section_sort_key(item[0])))


@st.cache_data
def build_section_assignment_summary_from_history(output_dir: str) -> Dict[str, List[Dict[str, str]]]:
    """Build section assignment summary from exported history files."""
    sections: Dict[str, List[Dict[str, str]]] = {}
    if not output_dir:
        return sections

    verification_path = os.path.join(output_dir, "faculty_assignments_verification.csv")
    if not os.path.exists(verification_path):
        return sections

    faculty_name_map: Dict[str, str] = {}
    faculty_timetable_path = os.path.join(output_dir, "faculty_timetable.csv")
    if os.path.exists(faculty_timetable_path):
        try:
            faculty_df = pd.read_csv(faculty_timetable_path)
            if "Faculty_ID" in faculty_df.columns and "Faculty_Name" in faculty_df.columns:
                mapping_df = faculty_df[["Faculty_ID", "Faculty_Name"]].dropna()
                mapping_df = mapping_df[mapping_df["Faculty_ID"].astype(str).str.strip() != ""]
                mapping_df = mapping_df[mapping_df["Faculty_Name"].astype(str).str.strip() != ""]
                faculty_name_map = {
                    _normalize_faculty_id(row["Faculty_ID"]): str(row["Faculty_Name"]).strip()
                    for _, row in mapping_df.drop_duplicates(subset=["Faculty_ID"]).iterrows()
                }
        except Exception:
            faculty_name_map = {}

    try:
        verification_df = pd.read_csv(verification_path)
    except Exception:
        return sections

    for _, row in verification_df.iterrows():
        section_id = str(row.get("Section_ID", "")).strip()
        subject = str(row.get("Course_ID", "")).strip()
        faculty_id = _normalize_faculty_id(row.get("Faculty_ID", ""))

        if not section_id or not subject or not faculty_id:
            continue

        L = _parse_int(str(row.get("Assigned_L", row.get("Scheduled_L", 0))))
        T = _parse_int(str(row.get("Assigned_T", row.get("Scheduled_T", 0))))
        P = _parse_int(str(row.get("Assigned_P", row.get("Scheduled_P", 0))))

        entry = {
            "Faculty ID": faculty_id,
            "Faculty Name": faculty_name_map.get(faculty_id, ""),
            "Subject": subject,
            "L": L,
            "T": T,
            "P": P,
        }
        sections.setdefault(section_id, []).append(entry)

    for section_id in list(sections.keys()):
        sections[section_id] = sorted(
            sections[section_id],
            key=lambda row: (str(row.get("Subject", "")), _faculty_sort_key(row.get("Faculty ID", ""))),
        )
    return dict(sorted(sections.items(), key=lambda item: _section_sort_key(item[0])))


def _section_sort_key(section_id: str) -> Tuple[int, str]:
    """Sort sections in natural order."""
    if not section_id:
        return (0, "")
    digits = "".join(ch for ch in section_id if ch.isdigit())
    letters = "".join(ch for ch in section_id if not ch.isdigit())
    num = int(digits) if digits.isdigit() else 0
    return (num, letters)


def _faculty_sort_key(faculty_id: object) -> Tuple[int, str]:
    """Sort faculty IDs numerically when possible, then by text."""
    value = _normalize_faculty_id(faculty_id)
    return (int(value), "") if value.isdigit() else (10**9, value.lower())


def _period_sort_key(period: object) -> Tuple[int, str]:
    value = str(period).strip()
    match = re.search(r"(\d+)", value)
    return (int(match.group(1)), value) if match else (10**9, value)


def _day_sort_key(day: object) -> Tuple[int, str]:
    order = {
        "Monday": 1,
        "Tuesday": 2,
        "Wednesday": 3,
        "Thursday": 4,
        "Friday": 5,
        "Saturday": 6,
        "Sunday": 7,
        "SUMMARY": 99,
    }
    value = str(day).strip()
    return (order.get(value, 50), value)


def _sort_verification_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    sorted_df = df.copy()
    if "Faculty_ID" in sorted_df.columns:
        sorted_df["_faculty_sort"] = sorted_df["Faculty_ID"].map(_faculty_sort_key)
    if "Section_ID" in sorted_df.columns:
        sorted_df["_section_sort"] = sorted_df["Section_ID"].astype(str).map(_section_sort_key)
    sort_cols = [col for col in ["_section_sort", "Course_ID", "_faculty_sort"] if col in sorted_df.columns]
    if sort_cols:
        sorted_df = sorted_df.sort_values(sort_cols, kind="stable")
    return sorted_df.drop(columns=[col for col in ["_faculty_sort", "_section_sort"] if col in sorted_df.columns])


def _sort_leave_plan_df(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    sorted_df = df.copy()
    if "Day" in sorted_df.columns:
        sorted_df["_day_sort"] = sorted_df["Day"].map(_day_sort_key)
    if "Period" in sorted_df.columns:
        sorted_df["_period_sort"] = sorted_df["Period"].map(_period_sort_key)
    if "Section" in sorted_df.columns:
        sorted_df["_section_sort"] = sorted_df["Section"].astype(str).map(_section_sort_key)
    sort_cols = [col for col in ["_day_sort", "_period_sort", "_section_sort", "Course"] if col in sorted_df.columns]
    if sort_cols:
        sorted_df = sorted_df.sort_values(sort_cols, kind="stable")
    return sorted_df.drop(columns=[col for col in ["_day_sort", "_period_sort", "_section_sort"] if col in sorted_df.columns])


def _format_component_string(row: Dict[str, int]) -> str:
    parts = []
    if row["L"]:
        parts.append(f"L={row['L']}")
    if row["T"]:
        parts.append(f"T={row['T']}")
    if row["P"]:
        parts.append(f"P={row['P']}")
    return ", ".join(parts) if parts else "No load"


def _uploaded_file_profile(uploaded_file) -> Dict[str, object]:
    profile = {"name": uploaded_file.name, "size_bytes": uploaded_file.size}
    try:
        df = pd.read_csv(io.BytesIO(uploaded_file.getvalue()))
        profile["rows"] = int(len(df))
        profile["column_count"] = int(len(df.columns))
        profile["columns"] = [str(column) for column in df.columns.tolist()]
    except Exception as error:
        profile["parse_error"] = str(error)
    return profile


def _build_upload_ai_context(
    faculty_upload,
    day_upload,
    rooms_upload,
    section_day_upload,
    p1_courses_upload,
) -> Dict[str, object]:
    context: Dict[str, object] = {
        "files": {},
        "loader_status": None,
        "feasibility": {"ok": None, "errors": [], "warnings": []},
    }

    for label, upload in [
        ("faculty", faculty_upload),
        ("day", day_upload),
        ("rooms", rooms_upload),
        ("section_day", section_day_upload),
        ("p1_courses", p1_courses_upload),
    ]:
        if upload is not None:
            context["files"][label] = _uploaded_file_profile(upload)

    if faculty_upload is None or day_upload is None:
        context["loader_status"] = "Required files are not fully uploaded yet."
        return context

    with tempfile.TemporaryDirectory() as temp_dir:
        faculty_path = os.path.join(temp_dir, faculty_upload.name)
        day_path = os.path.join(temp_dir, day_upload.name)

        with open(faculty_path, "wb") as handle:
            handle.write(faculty_upload.getbuffer())
        with open(day_path, "wb") as handle:
            handle.write(day_upload.getbuffer())

        rooms_path = None
        if rooms_upload:
            rooms_path = os.path.join(temp_dir, rooms_upload.name)
            with open(rooms_path, "wb") as handle:
                handle.write(rooms_upload.getbuffer())

        section_day_path = None
        if section_day_upload:
            section_day_path = os.path.join(temp_dir, section_day_upload.name)
            with open(section_day_path, "wb") as handle:
                handle.write(section_day_upload.getbuffer())

        p1_courses_path = None
        if p1_courses_upload:
            p1_courses_path = os.path.join(temp_dir, p1_courses_upload.name)
            with open(p1_courses_path, "wb") as handle:
                handle.write(p1_courses_upload.getbuffer())

        try:
            problem = load_problem_from_directory(
                "",
                faculty_file=faculty_path,
                day_file=day_path,
                rooms_file=rooms_path,
                section_specific_day_file=section_day_path,
                p1_courses_file=p1_courses_path,
            )
            report = pre_solve_feasibility_check(problem)
            context["loader_status"] = "Loaded successfully"
            context["feasibility"] = {
                "ok": report.ok(),
                "errors": report.errors,
                "warnings": report.warnings,
            }
        except Exception as error:
            context["loader_status"] = f"Load failed: {error}"

    return context


def _format_ai_context(context: Dict[str, object]) -> str:
    return json.dumps(context, indent=2, ensure_ascii=True, default=str)

try:
    from .ollama_ai import (
        build_project_system_prompt,
        build_upload_application_prompt,
        build_timetable_explanation_prompt,
        build_leave_replacement_prompt,
        build_timetable_query_prompt,
        build_auto_scheduler_prompt,
        build_quality_audit_prompt,
        build_admin_report_prompt,
        list_local_models,
        list_upload_ai_applications,
        list_timetable_ai_applications,
        chat_with_model,
    )
    from .gemini_ai import chat_with_gemini
except ImportError:
    from ollama_ai import (
        build_project_system_prompt,
        build_upload_application_prompt,
        build_timetable_explanation_prompt,
        build_leave_replacement_prompt,
        build_timetable_query_prompt,
        build_auto_scheduler_prompt,
        build_quality_audit_prompt,
        build_admin_report_prompt,
        list_local_models,
        list_upload_ai_applications,
        list_timetable_ai_applications,
        chat_with_model,
    )
    from gemini_ai import chat_with_gemini

# Initialize session state for AI Provider
if "ai_provider" not in st.session_state:
    st.session_state.ai_provider = "Google Gemini"

def _generate_ai_response(system_prompt: str, user_prompt: str, model_name: str) -> str:
    """Universal AI response generator supporting multiple providers with automatic fallback."""
    provider = st.session_state.get("ai_provider", "Google Gemini")
    
    if provider == "Google Gemini":
        try:
            return chat_with_gemini(system_prompt=system_prompt, user_prompt=user_prompt)
        except Exception as gemini_err:
            # Show a notification that Gemini is struggling
            st.toast(f"Gemini API rate limited or overloaded. Falling back to local Ollama...", icon="⚠️")
            time.sleep(2) # Brief pause before trying local provider
            
            try:
                return chat_with_model(model=model_name, system_prompt=system_prompt, user_prompt=user_prompt)
            except Exception as ollama_err:
                error_msg = (
                    f"### 🚨 All AI Agents Failed\n\n"
                    f"**Google Gemini Error:** {gemini_err}\n\n"
                    f"**Local Ollama Error:** {ollama_err}\n\n"
                    f"**Suggested Actions:**\n"
                    f"1. Wait 30 seconds and try again (Gemini Rate Limits).\n"
                    f"2. Ensure Ollama is running locally (`ollama serve`).\n"
                    f"3. Check your internet connection."
                )
                st.error(error_msg)
                raise RuntimeError("AI Provider failure")
    else:
        try:
            return chat_with_model(model=model_name, system_prompt=system_prompt, user_prompt=user_prompt)
        except Exception as e:
            st.error(f"Local Ollama failed: {e}")
            raise e



def _is_timetable_output_dir(path: str) -> bool:
    if not os.path.isdir(path):
        return False
    expected_files = ["master_timetable.csv", "sections_timetable.csv", "faculty_timetable.csv"]
    expected_dirs = ["sections_individual", "faculty_individual"]
    return any(os.path.exists(os.path.join(path, name)) for name in expected_files + expected_dirs)


def _list_timetable_outputs() -> List[Tuple[str, str, float]]:
    outputs: List[Tuple[str, str, float]] = []
    if not os.path.isdir(_OUTPUTS_DIR):
        return outputs
    for item in os.listdir(_OUTPUTS_DIR):
        item_path = os.path.join(_OUTPUTS_DIR, item)
        if _is_timetable_output_dir(item_path):
            outputs.append((item, item_path, os.path.getmtime(item_path)))
    outputs.sort(key=lambda row: (row[0].lower(), -row[2]))
    return outputs


def _safe_timetable_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9 _.-]+", "", name or "").strip().strip(".")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned[:80] if cleaned else ""


def _read_csv_if_exists(path: str, **kwargs) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame()
    try:
        return pd.read_csv(path, **kwargs)
    except Exception:
        return pd.DataFrame()


def _display_df(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize display tables so missing values render as blank cells."""
    if df.empty:
        return df
    return df.copy().fillna("").replace({"None": "", "nan": "", "NaN": ""})


def _clean_faculty_schedule_df(df: pd.DataFrame) -> pd.DataFrame:
    """Hide the generated faculty-name row and render blank cells cleanly."""
    if df.empty:
        return df
    clean = _display_df(df)
    keep_index = [idx for idx in clean.index if not str(idx).strip().lower().startswith("faculty:")]
    return clean.loc[keep_index]


def _df_to_records(df: pd.DataFrame, limit: int = 60) -> List[Dict[str, object]]:
    if df.empty:
        return []
    clean = _display_df(df)
    return clean.head(limit).to_dict(orient="records")


def _section_files(output_dir: str) -> Dict[str, str]:
    section_dir = os.path.join(output_dir, "sections_individual")
    if not os.path.isdir(section_dir):
        return {}
    files: Dict[str, str] = {}
    for name in os.listdir(section_dir):
        if name.startswith("section_") and name.endswith(".csv"):
            section_id = os.path.splitext(name)[0].replace("section_", "", 1)
            files[section_id] = os.path.join(section_dir, name)
    return dict(sorted(files.items(), key=lambda item: _section_sort_key(item[0])))


def _faculty_files(output_dir: str) -> Dict[str, str]:
    faculty_dir = os.path.join(output_dir, "faculty_individual")
    if not os.path.isdir(faculty_dir):
        return {}
    files: Dict[str, str] = {}
    for name in os.listdir(faculty_dir):
        if name.startswith("faculty_") and name.endswith(".csv"):
            faculty_id = os.path.splitext(name)[0].replace("faculty_", "", 1)
            files[_normalize_faculty_id(faculty_id)] = os.path.join(faculty_dir, name)
    return dict(sorted(files.items(), key=lambda item: _faculty_sort_key(item[0])))


def _build_faculty_name_map(output_dir: str) -> Dict[str, str]:
    faculty_df = _read_csv_if_exists(os.path.join(output_dir, "faculty_timetable.csv"))
    if faculty_df.empty or "Faculty_ID" not in faculty_df.columns or "Faculty_Name" not in faculty_df.columns:
        return {}
    rows = faculty_df[["Faculty_ID", "Faculty_Name"]].dropna()
    mapping: Dict[str, str] = {}
    for _, row in rows.iterrows():
        faculty_id = _normalize_faculty_id(row["Faculty_ID"])
        faculty_name = str(row["Faculty_Name"]).strip()
        if faculty_id and faculty_name and faculty_id not in mapping:
            mapping[faculty_id] = faculty_name
    return mapping


def _extract_ids_from_query(query: str, known_ids: List[str]) -> List[str]:
    normalized_query = f" {query.lower()} "
    matches = []
    for item_id in known_ids:
        candidate = str(item_id).strip()
        if not candidate:
            continue
        pattern = rf"(?<![A-Za-z0-9]){re.escape(candidate.lower())}(?![A-Za-z0-9])"
        if re.search(pattern, normalized_query):
            matches.append(candidate)
    return matches


def _compact_grid_from_file(path: str) -> Dict[str, Dict[str, str]]:
    df = _read_csv_if_exists(path, index_col=0)
    if df.empty:
        return {}
    df = df.fillna("")
    result: Dict[str, Dict[str, str]] = {}
    for idx, row in df.iterrows():
        row_name = str(idx).strip()
        if not row_name or row_name.upper() == "SUMMARY":
            continue
        result[row_name] = {str(col): str(value).strip() for col, value in row.items() if str(value).strip()}
    return result


def _build_manage_agent_context(output_dir: str, user_question: str) -> Dict[str, object]:
    section_paths = _section_files(output_dir)
    faculty_paths = _faculty_files(output_dir)
    verification_df = _sort_verification_df(
        _read_csv_if_exists(os.path.join(output_dir, "faculty_assignments_verification.csv"))
    )
    available_df = _read_csv_if_exists(os.path.join(output_dir, "available_lecturers.csv"))
    rooms_df = _read_csv_if_exists(os.path.join(output_dir, "rooms_timetable.csv"))
    faculty_name_map = _build_faculty_name_map(output_dir)

    # Detect subjects and rooms
    subjects = sorted(list(set(verification_df["Course_ID"].astype(str).tolist()))) if not verification_df.empty else []
    rooms = sorted(list(set(rooms_df["Room_ID"].astype(str).tolist()))) if not rooms_df.empty else []
    
    matched_sections = sorted(_extract_ids_from_query(user_question, list(section_paths.keys())), key=_section_sort_key)
    matched_faculty = sorted(_extract_ids_from_query(user_question, list(faculty_paths.keys())), key=_faculty_sort_key)
    matched_subjects = _extract_ids_from_query(user_question, subjects)
    matched_rooms = _extract_ids_from_query(user_question, rooms)
    
    query_lower = user_question.lower()
    wants_full_week = any(word in query_lower for word in ["full", "week", "entire", "all days"])
    wants_day_view = any(word in query_lower for word in ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow"])
    wants_availability = any(word in query_lower for word in ["free", "available", "leave", "substitute", "adjust", "cover"])
    wants_all = any(word in query_lower for word in ["all", "everything", "every", "complete", "summary"])
    wants_rooms = any(word in query_lower for word in ["room", "lab room", "classroom"]) or matched_rooms
    limit = 60 # Gemini 3 can handle more

    # Group sections by year (e.g. Y1, Y2, Y3, Y4)
    year_map: Dict[str, List[str]] = {}
    for sid in section_paths.keys():
        year_match = re.search(r"Y(\d+)", sid, re.IGNORECASE)
        year_key = year_match.group(0).upper() if year_match else "Unknown"
        if year_key not in year_map:
            year_map[year_key] = []
        year_map[year_key].append(sid)

    context: Dict[str, object] = {
        "timetable_name": os.path.basename(output_dir),
        "section_count": len(section_paths),
        "faculty_count": len(faculty_paths),
        "subject_count": len(subjects),
        "room_count": len(rooms),
        "sections": list(section_paths.keys()),
        "year_groups": year_map,
        "faculty_list": [{"faculty_id": fid, "faculty_name": faculty_name_map.get(fid, "")} for fid in faculty_paths.keys()],
        "subjects": subjects,
        "rooms": rooms,
        "matched_sections": matched_sections,
        "matched_faculty": [{"faculty_id": fid, "faculty_name": faculty_name_map.get(fid, "")} for fid in matched_faculty],
        "matched_subjects": matched_subjects,
        "matched_rooms": matched_rooms,
    }

    # If they want everything, give them more
    if wants_all or matched_subjects:
        limit = 150
        if not verification_df.empty:
            if matched_subjects:
                sub_rows = verification_df[verification_df["Course_ID"].astype(str).isin(matched_subjects)]
                context["subject_assignment_rows"] = _df_to_records(sub_rows, limit=limit)
            else:
                context["full_verification_summary"] = _df_to_records(verification_df, limit=limit)

    # Include detailed schedules for matched sections
    if matched_sections:
        context["section_schedules"] = {}
        for section_id in matched_sections[:10]: # Don't overwhelm, but give key ones
            context["section_schedules"][section_id] = _compact_grid_from_file(section_paths[section_id])
        
        if not verification_df.empty and "Section_ID" in verification_df.columns:
            rows = verification_df[verification_df["Section_ID"].astype(str).isin(matched_sections)]
            context["section_assignment_rows"] = _df_to_records(rows, limit=100)
    
    # Include detailed schedules for matched faculty
    if matched_faculty:
        context["faculty_schedules"] = {}
        for faculty_id in matched_faculty[:10]:
            context["faculty_schedules"][faculty_id] = _compact_grid_from_file(faculty_paths[faculty_id])
            
        if not verification_df.empty and "Faculty_ID" in verification_df.columns:
            rows = verification_df[verification_df["Faculty_ID"].astype(str).map(_normalize_faculty_id).isin(matched_faculty)]
            context["faculty_assignment_rows"] = _df_to_records(rows, limit=100)

    # Room-specific data
    if matched_rooms and not rooms_df.empty:
        room_rows = rooms_df[rooms_df["Room_ID"].astype(str).isin(matched_rooms)]
        context["matched_rooms_data"] = _df_to_records(room_rows)

    # If the user asks for a specific day, include a slice of data for that day
    if wants_day_view:
        days_found = [d for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] if d.lower() in query_lower]
        if not days_found: # default if they say "today" or similar
            days_found = ["Monday"] # fallback
        
        day_context = {}
        for day in days_found:
            day_context[day] = {"sections": {}, "faculty": {}}
            # Sample a few sections and faculty for that day if not already matched
            target_sections = matched_sections if matched_sections else list(section_paths.keys())[:15]
            for sid in target_sections:
                sched = _compact_grid_from_file(section_paths[sid])
                if day in sched:
                    day_context[day]["sections"][sid] = sched[day]
            
            target_faculty = matched_faculty if matched_faculty else list(faculty_paths.keys())[:15]
            for fid in target_faculty:
                sched = _compact_grid_from_file(faculty_paths[fid])
                if day in sched:
                    day_context[day]["faculty"][fid] = sched[day]
        
        context["day_view_context"] = day_context

    if not verification_df.empty and (wants_full_week or not matched_sections or wants_all):
        context["verification_summary"] = {
            "total_rows": int(len(verification_df)),
            "sample_rows": _df_to_records(verification_df, limit=80),
        }

    if wants_availability and not available_df.empty:
        # If the query mentions specific days/periods, extract that exact availability
        days_in_query = [d for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] if d.lower() in query_lower]
        periods_in_query = re.findall(r"P\d+", user_question, re.IGNORECASE)
        
        if days_in_query or periods_in_query:
            days_in_query = [d.capitalize() for d in days_in_query]
            periods_in_query = [p.upper() for p in periods_in_query]
            
            avail_subset = available_df.copy()
            if days_in_query:
                avail_subset = avail_subset[avail_subset.index.isin(days_in_query)]
            if periods_in_query:
                cols_to_keep = [c for c in periods_in_query if c in avail_subset.columns]
                if cols_to_keep:
                    avail_subset = avail_subset[cols_to_keep]
            
            context["specific_availability"] = avail_subset.to_dict(orient="index")
        else:
            context["available_lecturers_sample"] = _df_to_records(available_df, limit=100)

    if (wants_rooms or wants_all) and not rooms_df.empty:
        context["rooms_timetable_summary"] = _df_to_records(rooms_df, limit=100)

    return context


def _parse_available_faculty_cell(value: object) -> set:
    if pd.isna(value):
        return set()
    text = str(value).strip()
    if not text or text == "BREAK" or text == "(all occupied)":
        return set()
    return {_normalize_faculty_id(part) for part in text.split(",") if _normalize_faculty_id(part)}


def _extract_faculty_class(cell: object) -> Tuple[str, str, str]:
    text = "" if pd.isna(cell) else str(cell).strip()
    if not text or text == "BREAK" or text.startswith("Total Hours/Week"):
        return "", "", ""
    course_match = re.match(r"([^\s(]+)", text)
    section_match = re.search(r"\(Sec\s+([^)]+)\)", text)
    kind_match = re.search(r"\[([^\]]+)\]", text)
    course = course_match.group(1).strip() if course_match else ""
    section = section_match.group(1).strip() if section_match else ""
    kind = kind_match.group(1).strip() if kind_match else ""
    return course, section, kind


def _extract_section_cell(cell: object) -> Tuple[str, str, str, str]:
    """Parse a section timetable cell: COURSE (FACULTY) [kind] @room."""
    text = "" if pd.isna(cell) else str(cell).strip()
    if not text or text == "BREAK" or text.startswith("Total Hours/Week"):
        return "", "", "", ""
    course_match = re.match(r"([^\s(]+)", text)
    faculty_match = re.search(r"\(([^)]+)\)", text)
    kind_match = re.search(r"\[([^\]]+)\]", text)
    room_match = re.search(r"@(\S+)", text)
    course = course_match.group(1).strip() if course_match else ""
    faculty_id = _normalize_faculty_id(faculty_match.group(1)) if faculty_match else ""
    kind = kind_match.group(1).strip() if kind_match else ""
    room = room_match.group(1).strip() if room_match else ""
    return course, faculty_id, kind, room


def _faculty_assignment_detail(output_dir: str, section_id: str, faculty_id: str, course_id: str) -> pd.DataFrame:
    details_df = _section_faculty_details(output_dir, section_id)
    if details_df.empty:
        return pd.DataFrame()
    rows = details_df[
        (details_df["Faculty_ID"].astype(str).map(_normalize_faculty_id) == _normalize_faculty_id(faculty_id))
        & (details_df["Course_ID"].astype(str) == str(course_id))
    ]
    return _display_df(rows)


def _build_leave_plan(output_dir: str, absent_faculty_id: str, day_filter: str = "All days") -> pd.DataFrame:
    absent_faculty_id = _normalize_faculty_id(absent_faculty_id)
    faculty_paths = _faculty_files(output_dir)
    faculty_path = faculty_paths.get(absent_faculty_id)
    if not faculty_path:
        return pd.DataFrame()

    faculty_name_map = _build_faculty_name_map(output_dir)
    verification_df = _sort_verification_df(
        _read_csv_if_exists(os.path.join(output_dir, "faculty_assignments_verification.csv"))
    )
    available_df = _read_csv_if_exists(os.path.join(output_dir, "available_lecturers.csv"), index_col=0)
    schedule_df = _read_csv_if_exists(faculty_path, index_col=0).fillna("")
    if schedule_df.empty:
        return pd.DataFrame()

    section_to_faculty: Dict[str, List[str]] = {}
    section_faculty_to_subject: Dict[Tuple[str, str], str] = {}
    faculty_to_subject: Dict[str, str] = {}
    if not verification_df.empty and {"Section_ID", "Faculty_ID", "Course_ID"}.issubset(set(verification_df.columns)):
        for _, row in verification_df.iterrows():
            s_id = str(row.get("Section_ID", "")).strip()
            f_id = _normalize_faculty_id(row.get("Faculty_ID", ""))
            c_id = str(row.get("Course_ID", "")).strip()
            if f_id:
                if s_id:
                    section_to_faculty.setdefault(s_id, [])
                    if f_id != absent_faculty_id and f_id not in section_to_faculty[s_id]:
                        section_to_faculty[s_id].append(f_id)
                    if c_id:
                        section_faculty_to_subject[(s_id, f_id)] = c_id
                if c_id and f_id not in faculty_to_subject:
                    faculty_to_subject[f_id] = c_id

    rows: List[Dict[str, object]] = []
    period_columns = [col for col in schedule_df.columns if str(col).startswith("P")]
    for day_name, schedule_row in schedule_df.iterrows():
        day = str(day_name).strip()
        if not day or day.upper() == "SUMMARY" or day.startswith("Faculty:"):
            continue
        if day_filter != "All days" and day != day_filter:
            continue

        for period in period_columns:
            course, section_id, kind = _extract_faculty_class(schedule_row.get(period, ""))
            if not course or not section_id:
                continue

            same_section_faculty = sorted(section_to_faculty.get(section_id, []), key=_faculty_sort_key)
            available_faculty = set()
            if not available_df.empty and day in available_df.index and period in available_df.columns:
                available_faculty = _parse_available_faculty_cell(available_df.loc[day, period])
            elif available_df.empty:
                available_faculty = set(same_section_faculty)

            # Categories of candidates:
            # 1. Primary: Teaches in same section AND is free
            primary_candidates = sorted([fid for fid in same_section_faculty if fid in available_faculty], key=_faculty_sort_key)
            
            # 2. Section Peer: Teaches in same section (regardless of availability - for info)
            section_peers = [fid for fid in same_section_faculty if fid != absent_faculty_id]
            
            # 3. Backup: Anyone else who is free
            backup_candidates = sorted(
                [fid for fid in available_faculty if fid != absent_faculty_id and fid not in primary_candidates],
                key=_faculty_sort_key,
            )
            
            suggested = primary_candidates[0] if primary_candidates else ""
            if not suggested and backup_candidates:
                suggested = backup_candidates[0]
            
            sub_subject = ""
            if suggested:
                # Priority 1: Subject they teach in THIS section
                # Priority 2: Subject they teach generally
                sub_subject = section_faculty_to_subject.get((section_id, suggested), faculty_to_subject.get(suggested, "N/A"))

            rows.append({
                "Day": day,
                "Period": period,
                "Section": section_id,
                "Course": course,
                "Kind": kind,
                "Absent Faculty": f"{absent_faculty_id} - {faculty_name_map.get(absent_faculty_id, '')}".strip(" -"),
                "Suggested Substitute": (
                    f"{suggested} - {faculty_name_map.get(suggested, '')}".strip(" -") if suggested else "NONE FOUND"
                ),
                "Substitute Subject": sub_subject,
                "Same Section Free Faculty": ", ".join(
                    f"{fid} ({faculty_name_map.get(fid, '')})".strip() for fid in primary_candidates[:8]
                ),
                "Other Free Faculty": ", ".join(
                    f"{fid} ({faculty_name_map.get(fid, '')})".strip() for fid in backup_candidates[:8]
                ),
            })

    return _sort_leave_plan_df(pd.DataFrame(rows))


def _section_faculty_details(output_dir: str, section_id: str) -> pd.DataFrame:
    verification_df = _sort_verification_df(
        _read_csv_if_exists(os.path.join(output_dir, "faculty_assignments_verification.csv"))
    )
    if verification_df.empty or "Section_ID" not in verification_df.columns:
        return pd.DataFrame()
    faculty_name_map = _build_faculty_name_map(output_dir)
    rows = verification_df[verification_df["Section_ID"].astype(str) == str(section_id)].copy()
    if rows.empty:
        return rows
    rows["Faculty_Name"] = rows["Faculty_ID"].map(lambda value: faculty_name_map.get(_normalize_faculty_id(value), ""))
    preferred = [
        "Faculty_ID",
        "Faculty_Name",
        "Course_ID",
        "Assigned_L",
        "Assigned_T",
        "Assigned_P",
        "Scheduled_L",
        "Scheduled_T",
        "Scheduled_P",
        "Match",
    ]
    return _display_df(rows[[col for col in preferred if col in rows.columns]])


def _section_available_faculty_for_slot(
    output_dir: str,
    section_id: str,
    day: str,
    period: str,
    exclude_faculty_id: str = "",
    exclude_course_id: str = "",
) -> pd.DataFrame:
    details_df = _section_faculty_details(output_dir, section_id)
    available_df = _read_csv_if_exists(os.path.join(output_dir, "available_lecturers.csv"), index_col=0)
    if details_df.empty or available_df.empty or day not in available_df.index or period not in available_df.columns:
        return pd.DataFrame()

    faculty_name_map = _build_faculty_name_map(output_dir)
    available_ids = _parse_available_faculty_cell(available_df.loc[day, period])
    rows: List[Dict[str, str]] = []
    exclude_faculty_id = _normalize_faculty_id(exclude_faculty_id)
    exclude_course_id = str(exclude_course_id).strip()
    for _, row in details_df.iterrows():
        faculty_id = _normalize_faculty_id(row.get("Faculty_ID", ""))
        if not faculty_id or faculty_id not in available_ids:
            continue
        course_id = str(row.get("Course_ID", "")).strip()
        if exclude_faculty_id and faculty_id == exclude_faculty_id:
            continue
        if exclude_course_id and course_id == exclude_course_id:
            continue
        rows.append({
            "Faculty_ID": faculty_id,
            "Faculty_Name": faculty_name_map.get(faculty_id, ""),
            "Course_ID": course_id,
            "Reason": "Handles this section and is free in the selected period",
        })
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    result["_faculty_sort"] = result["Faculty_ID"].map(_faculty_sort_key)
    result = result.sort_values(["_faculty_sort", "Course_ID"], kind="stable").drop(columns=["_faculty_sort"])
    return _display_df(result)


def _build_manage_chat_prompt(context: Dict[str, object], user_question: str) -> str:
    return (
        "You are the ATS Timetable Management Agent. You are here to provide ANY type of timetable view, analysis, or report requested.\n\n"
        "GUIDELINES:\n"
        "1. If asked for a timetable, generate a full Markdown table.\n"
        "2. If asked for a summary, provide key statistics.\n"
        "3. If asked for specific faculty or sections, show their entire weekly schedule.\n"
        "4. Always use the data provided in the context.\n\n"
        f"User Question:\n{user_question}\n\n"
        f"Timetable Context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return a detailed, professional reply in Markdown."
    )


def _extract_total_hours_from_row(row: pd.Series) -> int:
    text = " ".join(str(value) for value in row.tolist())
    match = re.search(r"Total Hours/Week:\s*(\d+)", text)
    return int(match.group(1)) if match else 0


def _build_saved_timetable_context(output_dir: str, detail_limit: int = 30) -> Dict[str, object]:
    section_paths = _section_files(output_dir)
    faculty_paths = _faculty_files(output_dir)
    faculty_name_map = _build_faculty_name_map(output_dir)
    verification_df = _sort_verification_df(
        _read_csv_if_exists(os.path.join(output_dir, "faculty_assignments_verification.csv"))
    )
    faculty_df = _display_df(_read_csv_if_exists(os.path.join(output_dir, "faculty_timetable.csv")))
    sections_df = _display_df(_read_csv_if_exists(os.path.join(output_dir, "sections_timetable.csv")))
    rooms_df = _display_df(_read_csv_if_exists(os.path.join(output_dir, "rooms_timetable.csv")))

    section_hours: List[Dict[str, object]] = []
    for section_id, path in section_paths.items():
        df = _display_df(_read_csv_if_exists(path, index_col=0))
        total = 0
        if not df.empty and "SUMMARY" in df.index:
            total = _extract_total_hours_from_row(df.loc["SUMMARY"])
        section_hours.append({"section_id": section_id, "total_hours": total})

    faculty_hours: List[Dict[str, object]] = []
    for faculty_id, path in faculty_paths.items():
        df = _clean_faculty_schedule_df(_read_csv_if_exists(path, index_col=0))
        total = 0
        if not df.empty and "SUMMARY" in df.index:
            total = _extract_total_hours_from_row(df.loc["SUMMARY"])
        faculty_hours.append({
            "faculty_id": faculty_id,
            "faculty_name": faculty_name_map.get(faculty_id, ""),
            "total_hours": total,
        })
    faculty_hours.sort(key=lambda row: (-int(row["total_hours"]), _faculty_sort_key(row["faculty_id"])))

    verification_summary: Dict[str, object] = {"available": False}
    if not verification_df.empty:
        match_values = verification_df["Match"].astype(str) if "Match" in verification_df.columns else pd.Series([], dtype=str)
        verification_summary = {
            "available": True,
            "rows": int(len(verification_df)),
            "matches": int(match_values.isin(["✓", "âœ“", "True", "true"]).sum()) if len(match_values) else None,
            "mismatches": int(match_values.isin(["✗", "âœ—", "False", "false"]).sum()) if len(match_values) else None,
            "sample_rows": _df_to_records(verification_df, limit=detail_limit),
        }

    return {
        "timetable_name": os.path.basename(output_dir),
        "path": os.path.abspath(output_dir),
        "section_count": len(section_paths),
        "faculty_count": len(faculty_paths),
        "has_rooms_timetable": not rooms_df.empty,
        "has_sections_timetable": not sections_df.empty,
        "has_faculty_timetable": not faculty_df.empty,
        "sections": list(section_paths.keys()),
        "faculty": [{"faculty_id": fid, "faculty_name": faculty_name_map.get(fid, "")} for fid in faculty_paths.keys()],
        "section_hours": section_hours[:detail_limit],
        "faculty_hours_top": faculty_hours[:detail_limit],
        "verification_summary": verification_summary,
    }


def _build_audit_prompt(context: Dict[str, object], focus: str) -> str:
    return (
        "Audit this generated timetable using only the provided context. "
        "Look for LTP mismatches, unusually high/low faculty loads, missing room outputs, weak section coverage, "
        "and practical risks for operations.\n\n"
        f"Audit focus:\n{focus}\n\n"
        f"Timetable context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return:\n"
        "1. Overall health\n"
        "2. Highest-risk findings\n"
        "3. Concrete fixes or checks\n"
        "4. Next action\n"
    )


def _build_compare_prompt(context_a: Dict[str, object], context_b: Dict[str, object], focus: str) -> str:
    return (
        "Compare two generated timetables using only the provided contexts. "
        "Prefer the timetable with better verification, clearer faculty load distribution, complete outputs, and fewer operational risks.\n\n"
        f"Comparison focus:\n{focus}\n\n"
        f"Timetable A:\n{json.dumps(context_a, indent=2, ensure_ascii=True, default=str)}\n\n"
        f"Timetable B:\n{json.dumps(context_b, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return:\n"
        "1. Winner\n"
        "2. Why it wins\n"
        "3. Tradeoffs\n"
        "4. What to inspect manually\n"
    )


def _build_report_prompt(context: Dict[str, object], report_type: str, focus: str) -> str:
    return (
        "Generate a polished administrative timetable report using only the selected timetable context. "
        "Use clear headings and concrete numbers from the data.\n\n"
        f"Report type: {report_type}\n"
        f"Report focus:\n{focus}\n\n"
        f"Timetable context:\n{json.dumps(context, indent=2, ensure_ascii=True, default=str)}\n\n"
        "Return a report with: Executive summary, key statistics, notable risks, and recommended next actions."
    )


_TIMETABLE_ROLE_TITLE = "ATS timetable analyst"
_TIMETABLE_OBJECTIVE = "validate timetable CSV inputs, explain generation results, and identify the most important next action for this project"
_TIMETABLE_OUTPUT_CONTRACT = "Return concise markdown with short sections, only use the provided project data, and stay within the timetable-generation scope."


try:
    from .exporter import build_availability_grid, build_faculty_assignment_structure, build_grids_by_faculty, build_grids_by_room, build_grids_by_section, build_timetable_explanation_context, export_all
    from .feasibility import pre_solve_feasibility_check
    from .loader import load_problem_from_directory
    from .ollama_ai import (
        build_admin_report_prompt,
        build_auto_scheduler_prompt,
        build_leave_replacement_prompt,
        build_project_system_prompt,
        build_quality_audit_prompt,
        build_timetable_application_prompt,
        build_timetable_query_prompt,
        build_upload_application_prompt,
        chat_with_model,
        list_local_models,
        list_timetable_ai_applications,
        list_upload_ai_applications,
    )
    from .timetable_solver import solve
except ImportError:
    from exporter import build_availability_grid, build_faculty_assignment_structure, build_grids_by_faculty, build_grids_by_room, build_grids_by_section, build_timetable_explanation_context, export_all
    from feasibility import pre_solve_feasibility_check
    from loader import load_problem_from_directory
    from ollama_ai import (
        build_admin_report_prompt,
        build_auto_scheduler_prompt,
        build_leave_replacement_prompt,
        build_project_system_prompt,
        build_quality_audit_prompt,
        build_timetable_application_prompt,
        build_timetable_query_prompt,
        build_upload_application_prompt,
        chat_with_model,
        list_local_models,
        list_timetable_ai_applications,
        list_upload_ai_applications,
    )
    from timetable_solver import solve


# Page configuration
st.set_page_config(
    page_title="Timetable Generator",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state
if 'current_page' not in st.session_state:
    st.session_state.current_page = _PAGE_LANDING
if 'last_result' not in st.session_state:
    st.session_state.last_result = None
if 'last_problem' not in st.session_state:
    st.session_state.last_problem = None
if 'section_assignments' not in st.session_state:
    st.session_state.section_assignments = None
if 'ai_tools_chat_messages' not in st.session_state:
    st.session_state.ai_tools_chat_messages = []


def render_sidebar_navigation() -> None:
    """Render primary navigation in sidebar for all pages."""
    with st.sidebar:
        st.title("ATS Timetable")
        st.caption("AI-Powered Management System")
        
        st.markdown("---")
        st.subheader("AI Intelligence")
        provider_options = ["Google Gemini", "Local Ollama"]
        current_idx = provider_options.index(st.session_state.get("ai_provider", "Google Gemini"))
        st.session_state.ai_provider = st.selectbox(
            "Agent Provider",
            provider_options,
            index=current_idx,
            key="ai_provider_select"
        )
        
        if st.session_state.ai_provider == "Local Ollama":
            st.info("Using llama3.2:latest (Local). Ensure Ollama is running.")
        else:
            st.success("Using Google Gemini (gemini-3-flash-preview)")

        # --- AI DIAGNOSTICS ---
        with st.expander("🛠️ AI Diagnostics", expanded=False):
            st.caption("Verify connectivity for all services")
            if st.button("Check Service Status", key="diag_btn"):
                # 1. Check Gemini
                try:
                    chat_with_gemini(system_prompt="ping", user_prompt="ping", timeout=5.0)
                    st.success("✅ Gemini API: Connected")
                except Exception as e:
                    st.error(f"❌ Gemini API: Failed ({str(e)[:50]}...)")
                
                # 2. Check Ollama
                try:
                    chat_with_model(system_prompt="ping", user_prompt="ping", timeout=5.0)
                    st.success("✅ Ollama: Connected")
                except Exception as e:
                    st.error(f"❌ Ollama: Failed (Is it running?)")
            
        st.markdown("---")
        st.subheader("Navigation")
        col1, col2 = st.columns(2)
        with col1:
            if st.button("Generate", use_container_width=True, key="nav_generate"):
                st.session_state.current_page = _PAGE_GENERATOR
                st.rerun()
        with col2:
            if st.button("History", use_container_width=True, key="nav_history"):
                st.session_state.current_page = _PAGE_HISTORY
                st.rerun()
        col3, col4 = st.columns(2)
        with col3:
            if st.button("Manage", use_container_width=True, key="nav_manage"):
                st.session_state.current_page = _PAGE_MANAGE
                st.rerun()
        with col4:
            if st.button("AI Tools", use_container_width=True, key="nav_ai_tools"):
                st.session_state.current_page = _PAGE_AI_TOOLS
                st.rerun()
        st.markdown("---")


def show_landing_page():
    """Display the landing page with ASCII art and navigation buttons."""
    ascii_art = ""
    try:
        with open(_LANDING_PATH, "r", encoding="utf-8") as f:
            ascii_art = f.read()
    except OSError:
        ascii_art = "TIMETABLE GENERATOR"

    # Top spacer
    st.markdown("<div style='height:5vh'></div>", unsafe_allow_html=True)

    # ASCII art centered with gradient effect
    _, mid, _ = st.columns([0.5, 5, 0.5])
    with mid:
        st.markdown(
            """
            <div style='
                font-family: "Courier New", monospace;
                white-space: pre;
                font-size: 1.1rem;
                line-height: 1.4;
                background: linear-gradient(135deg, #ff8a00 0%, #ff4e50 45%, #e94057 100%);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
                background-clip: text;
                text-align: center;
                display: flex;
                justify-content: center;
                align-items: center;
                font-weight: bold;
                letter-spacing: 0.5px;
            '>"""
            f"{html.escape(ascii_art)}"
            """</div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("<div style='height:5vh'></div>", unsafe_allow_html=True)

        # Add button styling
        st.markdown("""
            <style>
            .stButton > button {
                width: 100%;
                height: 55px;
                font-size: 19px;
                font-weight: 600;
                border-radius: 10px;
                transition: all 0.3s ease;
            }
            .stButton > button:hover {
                transform: translateY(-2px);
                box-shadow: 0 4px 12px rgba(0,0,0,0.15);
            }
            </style>
        """, unsafe_allow_html=True)

        # Buttons with proper spacing
        st.markdown("<div style='height:2vh'></div>", unsafe_allow_html=True)
        btn_container = st.columns([1, 3, 3, 3, 3, 1])
        with btn_container[1]:
            if st.button("▶ Generator", use_container_width=True, type="primary"):
                st.session_state.current_page = _PAGE_GENERATOR
                st.rerun()
        with btn_container[2]:
            if st.button("⏱ History", use_container_width=True, type="secondary"):
                st.session_state.current_page = _PAGE_HISTORY
                st.rerun()
        with btn_container[3]:
            if st.button("Manage", use_container_width=True, type="secondary"):
                st.session_state.current_page = _PAGE_MANAGE
                st.rerun()
        with btn_container[4]:
            if st.button("AI Tools", use_container_width=True, type="secondary"):
                st.session_state.current_page = _PAGE_AI_TOOLS
                st.rerun()


def show_history_page():
    """Display the history page."""
    st.title("Timetable Generation History")

    # Back button
    if st.button("← Back to Home"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()

    st.markdown("---")
    st.caption("Browse and view previously generated timetables")

    outputs_dir = _OUTPUTS_DIR
    if not os.path.exists(outputs_dir):
        st.info(f"No history yet. The outputs directory will be created after your first generation.")
        return

    try:
        timetable_dirs = _list_timetable_outputs()

        if not timetable_dirs:
            st.info("No timetables found. Generate your first timetable from the Generator page.")
        else:
            st.success(f"Found {len(timetable_dirs)} previous timetable(s)")

            selected_idx = st.selectbox(
                "Select a timetable to view:",
                range(len(timetable_dirs)),
                format_func=lambda i: timetable_dirs[i][0] if i < len(timetable_dirs) else "None",
                key="history_select"
            )

            if selected_idx is not None and selected_idx < len(timetable_dirs):
                selected_dir = timetable_dirs[selected_idx][1]
                selected_name = timetable_dirs[selected_idx][0]
                history_section_assignments = build_section_assignment_summary_from_history(selected_dir)

                st.markdown("---")
                st.markdown(f"### Viewing: {selected_name}")
                st.caption(f"Location: {os.path.abspath(selected_dir)}")

                _entries = os.listdir(selected_dir)
                csv_files = [f for f in _entries if f.endswith('.csv')]
                has_subdirs = any(os.path.isdir(os.path.join(selected_dir, d)) for d in _entries)

                if csv_files or has_subdirs:
                    hist_tabs = st.tabs(["Master", "Sections", "Faculty", "Rooms", "Files"])

                    with hist_tabs[0]:
                        master_file = os.path.join(selected_dir, "master_timetable.csv")
                        if os.path.exists(master_file):
                            st.markdown("#### Master Timetable - All Sections")
                            try:
                                master_df = pd.read_csv(master_file, index_col=0)
                                st.dataframe(master_df, use_container_width=True, height=600)
                            except Exception as e:
                                st.error(f"Error loading master timetable: {e}")
                        else:
                            st.info("Master timetable file not found")

                    with hist_tabs[1]:
                        sections_dir = os.path.join(selected_dir, "sections_individual")
                        if os.path.isdir(sections_dir):
                            st.markdown("#### Section Timetables")
                            section_files = sorted([f for f in os.listdir(sections_dir) if f.endswith('.csv')])
                            if section_files:
                                for section_file in section_files:
                                    section_path = os.path.join(sections_dir, section_file)
                                    raw_section_id = os.path.splitext(section_file)[0]
                                    section_id = raw_section_id.replace("section_", "", 1)
                                    st.markdown(f"**Section {section_id}**")
                                    try:
                                        section_df = _display_df(pd.read_csv(section_path, index_col=0))
                                        styled_df = style_section_grid(section_df)
                                        st.dataframe(styled_df, use_container_width=True)
                                    except Exception as e:
                                        st.error(f"Error loading section timetable {section_file}: {e}")
                                        continue

                                    if section_id in history_section_assignments:
                                        st.markdown(f"*Faculty Assignments for {section_id}:*")
                                        entries = history_section_assignments[section_id]
                                        formatted_rows = []
                                        for entry in entries:
                                            formatted = entry.copy()
                                            formatted["Components"] = _format_component_string(entry)
                                            formatted_rows.append(formatted)
                                        display_df = pd.DataFrame(formatted_rows)[
                                            ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                                        ]
                                        st.dataframe(display_df, use_container_width=True, hide_index=True)

                                    st.markdown("---")
                            else:
                                st.info("No section files found")
                        else:
                            st.info("No sections directory found")

                    with hist_tabs[2]:
                        faculty_dir = os.path.join(selected_dir, "faculty_individual")
                        if os.path.isdir(faculty_dir):
                            st.markdown("#### Faculty Schedules")
                            faculty_files = sorted([f for f in os.listdir(faculty_dir) if f.endswith('.csv')])
                            if faculty_files:
                                for faculty_file in faculty_files:
                                    faculty_path = os.path.join(faculty_dir, faculty_file)
                                    faculty_id = os.path.splitext(faculty_file)[0].replace("faculty_", "", 1)
                                    try:
                                        faculty_df = _clean_faculty_schedule_df(pd.read_csv(faculty_path, index_col=0))
                                        faculty_name = None
                                        if "Faculty_Name" in faculty_df.columns:
                                            non_empty_names = faculty_df["Faculty_Name"].dropna().astype(str).str.strip()
                                            non_empty_names = non_empty_names[non_empty_names != ""]
                                            if not non_empty_names.empty:
                                                faculty_name = non_empty_names.iloc[0]
                                        if not faculty_name and not faculty_df.empty:
                                            first_label = str(faculty_df.index[0]).strip()
                                            if first_label.lower().startswith("faculty:"):
                                                faculty_name = first_label.split(":", 1)[1].strip()
                                        label = f"{faculty_id} - {faculty_name}" if faculty_name else faculty_id
                                        st.markdown(f"**Faculty {label}**")
                                        st.dataframe(faculty_df, use_container_width=True)
                                    except Exception as e:
                                        st.error(f"Error loading faculty timetable {faculty_file}: {e}")
                                    st.markdown("---")
                            else:
                                st.info("No faculty files found")
                        else:
                            st.info("No faculty directory found")

                    with hist_tabs[3]:
                        rooms_dir = os.path.join(selected_dir, "rooms_individual")
                        if os.path.isdir(rooms_dir):
                            st.markdown("#### Room Schedules")
                            room_files = sorted([f for f in os.listdir(rooms_dir) if f.endswith('.csv')])
                            if room_files:
                                for room_file in room_files:
                                    room_path = os.path.join(rooms_dir, room_file)
                                    room_id = os.path.splitext(room_file)[0]
                                    try:
                                        room_df = _display_df(pd.read_csv(room_path, index_col=0))
                                        st.markdown(f"**Room {room_id}**")
                                        st.dataframe(room_df, use_container_width=True)
                                    except Exception as e:
                                        st.error(f"Error loading room schedule {room_file}: {e}")
                                    st.markdown("---")
                            else:
                                st.info("No room files found")
                        else:
                            st.info("No rooms directory found")

                    with hist_tabs[4]:
                        st.markdown("#### All Generated Files")

                        # Key files to highlight
                        key_files = [
                            "master_timetable.csv",
                            "sections_timetable.csv",
                            "faculty_timetable.csv",
                            "rooms_timetable.csv",
                            "faculty_assignments_verification.csv",
                            "available_lecturers.csv",
                            "available_rooms.csv"
                        ]

                        # Show key files first with preview option
                        for key_file in key_files:
                            file_path = os.path.join(selected_dir, key_file)
                            if os.path.exists(file_path):
                                file_size = os.path.getsize(file_path)
                                with st.expander(f"📄 {key_file} ({file_size:,} bytes)"):
                                    try:
                                        df = _display_df(pd.read_csv(file_path))
                                        st.dataframe(df, use_container_width=True, height=400)
                                    except Exception as e:
                                        st.error(f"Error loading file: {e}")

                        # Show other CSV files
                        other_files = [f for f in sorted(csv_files) if f not in key_files]
                        if other_files:
                            st.markdown("**Other files:**")
                            for csv_file in other_files:
                                file_path = os.path.join(selected_dir, csv_file)
                                file_size = os.path.getsize(file_path)
                                col1, col2 = st.columns([3, 1])
                                with col1:
                                    st.text(f"• {csv_file}")
                                with col2:
                                    st.text(f"{file_size:,} bytes")
                else:
                    st.warning("No CSV files found")
    except Exception as e:
        st.error(f"Error reading outputs directory: {e}")


def show_manage_page():
    """Manage generated timetables and query them with a local agent."""
    st.title("Timetable Manager")

    if st.button("Back to Home"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()

    st.caption("Select a saved timetable, manage it, ask questions, and prepare faculty leave coverage.")
    timetable_dirs = _list_timetable_outputs()
    if not timetable_dirs:
        st.info("No generated timetables found in outputs.")
        return

    selected_idx = st.selectbox(
        "Saved timetable",
        range(len(timetable_dirs)),
        format_func=lambda i: timetable_dirs[i][0] if i < len(timetable_dirs) else "",
        key="manage_selected_timetable",
    )
    selected_name, selected_dir, _ = timetable_dirs[selected_idx]
    selected_abs_path = os.path.abspath(selected_dir)

    section_paths = _section_files(selected_dir)
    faculty_paths = _faculty_files(selected_dir)
    faculty_name_map = _build_faculty_name_map(selected_dir)

    st.markdown(f"### {selected_name}")
    st.caption(selected_abs_path)
    col_a, col_b, col_c = st.columns(3)
    col_a.metric("Sections", len(section_paths))
    col_b.metric("Faculty", len(faculty_paths))
    col_c.metric("Files", len([name for name in os.listdir(selected_dir) if name.endswith(".csv")]))

    manage_tabs = st.tabs(["Overview", "Leave Planner", "Rename/Delete"])

    with manage_tabs[0]:
        st.subheader("Section Timetable")
        section_id = st.selectbox("Section", list(section_paths.keys()), key="manage_section_lookup")
        if section_id:
            section_df = _display_df(_read_csv_if_exists(section_paths[section_id], index_col=0))
            if not section_df.empty:
                st.dataframe(style_section_grid(section_df), use_container_width=True)

    with manage_tabs[1]:
        st.subheader("Faculty Leave Planner")
        if not faculty_paths:
            st.info("No faculty schedules are available for this timetable.")
        else:
            faculty_labels = [
                f"{fid} - {faculty_name_map.get(fid, '')}".strip(" -") for fid in faculty_paths.keys()
            ]
            leave_col_1, leave_col_2 = st.columns(2)
            with leave_col_1:
                absent_label = st.selectbox("Faculty on leave", faculty_labels, key="leave_faculty")
            with leave_col_2:
                days = ["All days", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
                day_filter = st.selectbox("Leave day", days, key="leave_day")

            absent_id = absent_label.split(" - ", 1)[0] if absent_label else ""
            leave_key = f"leave::{selected_abs_path}::{absent_id}::{day_filter}"
            if st.session_state.get("leave_plan_key") != leave_key:
                st.session_state.leave_plan_key = leave_key
                st.session_state.leave_plan_df = None
            if st.button("Find coverage", type="primary", key="find_leave_coverage"):
                leave_plan = _build_leave_plan(selected_dir, absent_id, day_filter)
                st.session_state.leave_plan_df = leave_plan

            leave_plan_df = st.session_state.get("leave_plan_df")
            if isinstance(leave_plan_df, pd.DataFrame):
                if leave_plan_df.empty:
                    st.warning("No classes found for this faculty/day, or required files are missing.")
                else:
                    covered = int((leave_plan_df["Status"] == "Covered by same-section faculty").sum())
                    st.metric("Covered periods", f"{covered}/{len(leave_plan_df)}")
                    st.dataframe(leave_plan_df, use_container_width=True, hide_index=True)
                    st.caption("Primary suggestions are faculty already attached to the same section and free in that period.")

    with manage_tabs[2]:
        st.subheader("Rename or Delete")
        st.warning("These actions change the saved output folder on disk.")

        new_name = st.text_input("New timetable name", value=selected_name, key="rename_timetable_name")
        if st.button("Rename timetable", key="rename_timetable_button"):
            safe_name = _safe_timetable_name(new_name)
            if not safe_name:
                st.error("Enter a valid folder name.")
            else:
                target_dir = os.path.join(_OUTPUTS_DIR, safe_name)
                if os.path.abspath(target_dir) == selected_abs_path:
                    st.info("Name is unchanged.")
                elif os.path.exists(target_dir):
                    st.error("A timetable with that name already exists.")
                else:
                    os.rename(selected_dir, target_dir)
                    st.success(f"Renamed to {safe_name}")
                    st.rerun()

        confirm_delete = st.text_input(
            f"Type DELETE {selected_name} to delete this timetable",
            key="delete_confirm_text",
        )
        if st.button("Delete timetable", key="delete_timetable_button"):
            if confirm_delete != f"DELETE {selected_name}":
                st.error("Confirmation text did not match.")
            else:
                shutil.rmtree(selected_dir)
                st.success(f"Deleted {selected_name}")
                st.rerun()


def run_solver_ui(faculty_file: str, day_file: str, rooms_file: str, time_limit: int,
                  optimize_gaps: bool, section_specific_day_file: str = None,
                  p1_courses_file: str = None) -> None:
    """Run the timetable solver."""
    with st.spinner("Loading inputs and checking feasibility..."):
        problem = load_problem_from_directory(
            "",
            faculty_file=faculty_file,
            day_file=day_file,
            rooms_file=rooms_file,
            section_specific_day_file=section_specific_day_file,
            p1_courses_file=p1_courses_file
        )
        report = pre_solve_feasibility_check(problem)

    if not report.ok():
        st.error("Feasibility errors detected:")
        for e in report.errors:
            st.write(f"• {e}")
        if report.warnings:
            with st.expander("Warnings"):
                for w in report.warnings:
                    st.write(f"• {w}")
        return
    else:
        if report.warnings:
            st.warning("Feasibility warnings present")
            with st.expander("View warnings"):
                for w in report.warnings:
                    st.write(f"• {w}")

    progress_messages = []

    def progress_callback(message: str):
        progress_messages.append(message)
        print(f"[Solver] {message}")

    status_text = st.empty()
    try:
        status_text.info("⟳ Solving timetable (this may take several minutes)...")

        try:
            result = solve(problem, time_limit_sec=time_limit, optimize_gaps=optimize_gaps,
                         progress_callback=progress_callback)
        except KeyboardInterrupt:
            status_text.empty()
            st.warning("Solver was interrupted")
            return
        except Exception as solve_error:
            status_text.empty()
            st.error(f"Solver error: {str(solve_error)}")
            import traceback
            with st.expander("Error details"):
                st.code(traceback.format_exc())
            return

        status_text.empty()

    except Exception as e:
        status_text.empty()
        st.error(f"Error during generation: {str(e)}")
        import traceback
        with st.expander("Error details"):
            st.code(traceback.format_exc())
        return

    if progress_messages:
        with st.expander("Solver progress"):
            for msg in progress_messages[-10:]:
                st.text(msg)

    if result.status == "INFEASIBLE":
        st.error("Solver could not find a feasible timetable within time limit")
        return

    st.success(f"Solver status: {result.status}")

    st.session_state.last_result = result
    st.session_state.last_problem = problem
    st.session_state.timetable_ai_explanation = None

    try:
        from .exporter import export_all, create_timestamped_output_dir
    except ImportError:
        from exporter import export_all, create_timestamped_output_dir

    try:
        with st.spinner("Exporting results..."):
            timestamped_dir = create_timestamped_output_dir(_OUTPUTS_DIR)
            export_all(result, timestamped_dir, problem=problem)
            st.success(f"Results exported to: {timestamped_dir}")
            st.info(f"Location: {os.path.abspath(timestamped_dir)}")

            # Clean up __pycache__ directories
            src_dir = os.path.dirname(os.path.abspath(__file__))
            pycache_dir = os.path.join(src_dir, "__pycache__")
            if os.path.exists(pycache_dir):
                try:
                    shutil.rmtree(pycache_dir)
                except Exception:
                    pass  # Silently ignore if cleanup fails
    except Exception as e:
        st.warning(f"Export failed: {e}")

    sections_grids = build_grids_by_section(result)
    faculty_grids = build_grids_by_faculty(result)
    room_grids = build_grids_by_room(result)

    avail_rooms_grid = None
    avail_faculty_grid = None
    if result.available_rooms:
        avail_rooms_grid = build_availability_grid(result, resource_type="rooms")
    if result.available_faculty:
        avail_faculty_grid = build_availability_grid(result, resource_type="faculty")

    faculty_assignments_df = None
    try:
        faculty_assignments_df = build_faculty_assignment_structure(result, problem)
    except Exception as e:
        st.warning(f"Could not build verification: {e}")

    tabs = st.tabs([
        "Sections",
        "Faculty",
        "Rooms",
        "Available Rooms",
        "Available Faculty",
        "Assignments",
        "Verification",
        "Explain this timetable",
        "Export",
    ])

    with tabs[0]:
        st.subheader("Section Timetables")
        if room_grids:
            st.caption("Schedule includes room assignments (@RoomID)")
        for sid in sorted(sections_grids.keys(), key=_section_sort_key):
            df = sections_grids[sid]
            st.markdown(f"**Section {sid}**")
            styled_df = style_section_grid(df)
            st.dataframe(styled_df, use_container_width=True)

            # Display faculty assignments below each section's timetable
            if st.session_state.section_assignments and sid in st.session_state.section_assignments:
                st.markdown(f"*Faculty Assignments for {sid}:*")
                entries = st.session_state.section_assignments[sid]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.dataframe(display_df, use_container_width=True, hide_index=True)
                st.markdown("---")

    faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}

    with tabs[1]:
        st.subheader("Faculty Schedules")
        for fid, df in faculty_grids.items():
            display_name = faculty_name_map.get(fid)
            label = f"{fid} - {display_name}" if display_name else fid
            st.markdown(f"**Faculty {label}**")
            st.dataframe(df, use_container_width=True)

    with tabs[2]:
        st.subheader("Room Schedules")
        if room_grids:
            for rid, df in room_grids.items():
                st.markdown(f"**Room {rid}**")
                st.dataframe(df, use_container_width=True)
        else:
            st.info("No room schedules available")

    with tabs[3]:
        st.subheader("Available Rooms Per Timeslot")
        if avail_rooms_grid is not None:
            st.dataframe(avail_rooms_grid, use_container_width=True)
        else:
            st.info("No room availability data")

    with tabs[4]:
        st.subheader("Available Faculty Per Timeslot")
        if avail_faculty_grid is not None:
            st.dataframe(avail_faculty_grid, use_container_width=True)
        else:
            st.info("No faculty availability data")

    with tabs[5]:
        st.subheader("Section Assignments Summary")
        if st.session_state.section_assignments:
            for section_id in sorted(st.session_state.section_assignments.keys(), key=_section_sort_key):
                st.markdown(f"**Section {section_id}**")
                entries = st.session_state.section_assignments[section_id]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.dataframe(display_df, use_container_width=True)

    with tabs[6]:
        st.subheader("Faculty Assignment Verification")
        if faculty_assignments_df is not None and len(faculty_assignments_df) > 0:
            st.dataframe(faculty_assignments_df, use_container_width=True)
            total = len(faculty_assignments_df)
            if "Match" in faculty_assignments_df.columns:
                matched = len(faculty_assignments_df[faculty_assignments_df["Match"] == "✓"])
                if total > 0:
                    st.metric("Match", f"{matched}/{total}", f"{100*matched//total}%")

    with tabs[7]:
        st.subheader("Explain this timetable")
        st.caption("Uses your local Ollama model for project-specific timetable analysis.")

        model_options = list_local_models()
        default_model = model_options[0] if model_options else "llama3.2:latest"
        model_name = st.text_input("Ollama model", value=st.session_state.get("ollama_model", default_model), key="timetable_ai_model")
        st.session_state.ollama_model = model_name

        timetable_apps = list_timetable_ai_applications()
        selected_timetable_app = st.selectbox("AI application", timetable_apps, index=0, key="timetable_ai_app_select")
        timetable_focus = st.text_input(
            "Focus",
            value="Prioritize high-impact issues and concrete next actions.",
            key="timetable_ai_focus",
        )

        if st.button("Run AI analysis", key="generate_timetable_explanation", type="primary"):
            try:
                explanation_context = build_timetable_explanation_context(result, problem, faculty_assignments_df)
                system_prompt = build_project_system_prompt(_TIMETABLE_ROLE_TITLE, _TIMETABLE_OBJECTIVE, _TIMETABLE_OUTPUT_CONTRACT)
                user_prompt = build_timetable_application_prompt(selected_timetable_app, explanation_context, timetable_focus)
                st.session_state.timetable_ai_explanation = _generate_ai_response(system_prompt, user_prompt, model_name)
            except Exception as error:
                st.session_state.timetable_ai_explanation = f"AI explanation failed: {error}"

        if st.session_state.get("timetable_ai_explanation"):
            st.markdown(st.session_state.timetable_ai_explanation)

    with tabs[8]:
        st.subheader("Export Options")
        st.info("Results are auto-exported to timestamped folder")
        export_root = st.text_input("Custom output directory", value=_OUTPUTS_DIR)
        if st.button("Export to custom location", type="secondary"):
            try:
                from .exporter import export_all
            except ImportError:
                from exporter import export_all
            os.makedirs(export_root, exist_ok=True)
            export_all(result, export_root, problem=problem)
            st.success(f"Exported to: {export_root}")


def show_generator_page():
    """Display the generator page."""
    st.title("Timetable Generator")

    # Back button
    if st.button("← Back to Home"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()

    st.markdown("---")

    with st.sidebar:
        st.header("File Upload")

        st.subheader("Required Files")
        faculty_upload = st.file_uploader("Faculty Data (CSV)", type=["csv"], key="faculty")
        day_upload = st.file_uploader("Day Worksheet (CSV)", type=["csv"], key="day")

        st.subheader("Optional Files")
        rooms_upload = st.file_uploader("Rooms (CSV)", type=["csv"], key="rooms")

        st.markdown("---")
        st.subheader("Advanced Options")

        with st.expander("First Period Priority"):
            p1_courses_upload = st.file_uploader("P1 Priority Courses (CSV)", type=["csv"], key="p1")

        with st.expander("Freeze Periods"):
            section_day_upload = st.file_uploader("Section Day Worksheet (CSV)", type=["csv"], key="section_day")

        st.markdown("---")
        st.subheader("Upload Status")
        files_ready = faculty_upload is not None and day_upload is not None

        if faculty_upload:
            st.success(f"Faculty: {faculty_upload.name}")
        else:
            st.error("Faculty file required")

        if day_upload:
            st.success(f"Day worksheet: {day_upload.name}")
        else:
            st.error("Day worksheet required")

        if rooms_upload:
            st.success(f"Rooms: {rooms_upload.name}")
        else:
            st.info("No rooms file")

        st.markdown("---")
        st.subheader("AI Assistant")
        st.caption("Ask a local Ollama model to inspect the uploaded CSVs before solving.")

        model_options = list_local_models()
        default_model = model_options[0] if model_options else "llama3.2:latest"
        ai_model = st.text_input("Ollama model", value=st.session_state.get("ollama_model", default_model), key="sidebar_ollama_model")
        st.session_state.ollama_model = ai_model

        if model_options:
            st.caption(f"Detected models: {', '.join(model_options)}")
        else:
            st.caption("No Ollama models detected through the local API. You can still type a model name manually.")

        ai_request = st.text_area(
            "What should the assistant check?",
            value="Check the uploaded files for missing columns, suspicious data, and any likely issues before I generate the timetable.",
            height=110,
            key="sidebar_ai_request",
        )

        upload_apps = list_upload_ai_applications()
        selected_upload_app = st.selectbox("AI application", upload_apps, index=0, key="upload_ai_app_select")

        if st.button("Analyze uploads", key="analyze_uploads_button", use_container_width=True):
            try:
                context = _build_upload_ai_context(faculty_upload, day_upload, rooms_upload, section_day_upload, p1_courses_upload)
                system_prompt = build_project_system_prompt(
                    _TIMETABLE_ROLE_TITLE,
                    _TIMETABLE_OBJECTIVE,
                    _TIMETABLE_OUTPUT_CONTRACT,
                )
                user_prompt = build_upload_application_prompt(selected_upload_app, context, ai_request)
                st.session_state.sidebar_ai_response = _generate_ai_response(system_prompt, user_prompt, ai_model)
            except Exception as error:
                st.session_state.sidebar_ai_response = f"AI analysis failed: {error}"

        if st.session_state.get("sidebar_ai_response"):
            st.markdown(st.session_state.sidebar_ai_response)

        st.markdown("---")
        st.subheader("Solver Settings")
        time_limit = st.number_input("Time limit (seconds)", min_value=1, max_value=3600, value=600, step=30)
        optimize_gaps = st.checkbox("Optimize gaps", value=False)

        st.markdown("---")
        if files_ready:
            run_btn = st.button("▶ Generate Timetable", type="primary", use_container_width=True)
        else:
            st.button("▶ Generate Timetable", type="primary", disabled=True, use_container_width=True)
            st.caption("Upload required files first")
            run_btn = False

        if faculty_upload:
            try:
                st.session_state.section_assignments = build_section_assignment_summary(faculty_upload.getvalue())
            except Exception:
                pass

    # Execute solver outside of sidebar context so results display in main area
    if run_btn and files_ready:
        with tempfile.TemporaryDirectory() as temp_dir:
            faculty_path = os.path.join(temp_dir, faculty_upload.name)
            day_path = os.path.join(temp_dir, day_upload.name)

            with open(faculty_path, "wb") as f:
                f.write(faculty_upload.getbuffer())
            with open(day_path, "wb") as f:
                f.write(day_upload.getbuffer())

            rooms_path = None
            if rooms_upload:
                rooms_path = os.path.join(temp_dir, rooms_upload.name)
                with open(rooms_path, "wb") as f:
                    f.write(rooms_upload.getbuffer())

            section_day_path = None
            if section_day_upload:
                section_day_path = os.path.join(temp_dir, section_day_upload.name)
                with open(section_day_path, "wb") as f:
                    f.write(section_day_upload.getbuffer())

            p1_courses_path = None
            if p1_courses_upload:
                p1_courses_path = os.path.join(temp_dir, p1_courses_upload.name)
                with open(p1_courses_path, "wb") as f:
                    f.write(p1_courses_upload.getbuffer())

            run_solver_ui(faculty_path, day_path, rooms_path, int(time_limit), optimize_gaps,
                        section_specific_day_file=section_day_path, p1_courses_file=p1_courses_path)

    if not files_ready:
        st.markdown("### Getting Started")
        st.markdown("""
        Upload your CSV files in the sidebar to begin:

        **Required:**
        - Faculty Data (consolidated assignments)
        - Day Worksheet (period schedule)

        **Optional:**
        - Rooms (for room assignment)
        - P1 Priority Courses
        - Section-specific schedules
        """)


def _format_sched_as_md(sched: Dict[str, Dict[str, str]]) -> str:
    """Helper to format a schedule dictionary into a markdown table."""
    if not sched: return "No data available."
    # Use standard day order
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    # Extract periods present in the data
    periods_set = set()
    for day_data in sched.values():
        periods_set.update(day_data.keys())
    periods = sorted([p for p in periods_set if p.startswith("P")], key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)
    
    if not periods: return "No periods found in schedule."
    
    header = "| Day | " + " | ".join(periods) + " |"
    sep = "| --- | " + " | ".join(["---"] * len(periods)) + " |"
    rows = []
    for day in days:
        if day in sched:
            row_cells = [sched[day].get(p, "-") for p in periods]
            rows.append(f"| **{day}** | " + " | ".join(row_cells) + " |")
    
    return "\n".join([header, sep] + rows)

def try_handle_agent_query_traditionally(query: str, context: Dict[str, Any]) -> Optional[str]:
    """Pattern match common queries to provide instant traditional responses."""
    query_l = query.lower()
    
    # 1. Faculty Timetable Pattern
    if any(p in query_l for p in ["faculty timetable", "timetable of", "schedule of"]):
        matched = context.get("matched_faculty", [])
        if matched:
            fid = matched[0]["faculty_id"]
            name = matched[0]["faculty_name"]
            sched = context.get("faculty_schedules", {}).get(fid, {})
            if sched:
                return f"### 🗓️ AI-Verified Faculty Timetable: {name} ({fid})\n\n{_format_sched_as_md(sched)}"

    # 2. Section Timetable Pattern
    if any(p in query_l for p in ["section timetable", "timetable for section", "class schedule"]):
        matched = context.get("matched_sections", [])
        if matched:
            sid = matched[0]
            sched = context.get("section_schedules", {}).get(sid, {})
            if sched:
                return f"### 🗓️ AI-Verified Section Timetable: {sid}\n\n{_format_sched_as_md(sched)}"
                
    # 3. Availability Pattern
    if any(p in query_l for p in ["who is free", "available lecturers", "can cover", "available faculty"]):
        days = [d for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"] if d.lower() in query_l]
        periods = re.findall(r"P\d+", query, re.IGNORECASE)
        if days:
            day = days[0].capitalize()
            avail = context.get("specific_availability", {})
            if not avail: 
                # Try to get from general sample
                avail = context.get("available_lecturers_sample", [])
            
            if periods:
                period = periods[0].upper()
                # Check specific_availability first
                specific = context.get("specific_availability", {})
                if day in specific and period in specific[day]:
                    lecturers = specific[day][period]
                    return f"### ✅ AI-Verified Availability\n**Day:** {day} | **Period:** {period}\n\n**Free Lecturers:**\n{lecturers}"
            else:
                # Show all periods for that day
                specific = context.get("specific_availability", {})
                if day in specific:
                    res = [f"### ✅ AI-Verified Availability for {day}"]
                    for p, l in specific[day].items():
                        res.append(f"**{p}:** {l}")
                    return "\n\n".join(res)

    # 4. Workload / Load Analysis
    if any(p in query_l for p in ["load", "classes", "how many hours", "workload"]):
        matched = context.get("matched_faculty", [])
        if matched:
            fid = matched[0]["faculty_id"]
            name = matched[0]["faculty_name"]
            # Look into verification summary for load data
            rows = context.get("faculty_assignment_rows", [])
            if rows:
                total_classes = len(rows)
                subjects = ", ".join(set(str(r.get("Subject", "Unknown")) for r in rows))
                return f"### 📊 Workload Analysis: {name}\n- **Total Weekly Classes:** {total_classes}\n- **Subjects Taught:** {subjects}\n\n*Note: Use 'faculty timetable' for the full grid view.*"

    # 5. Room Schedule
    if "room" in query_l:
        # Try to find a room ID (e.g., R1, LAB1)
        room_matches = re.findall(r"(?:R\d+|LAB\d+)", query, re.IGNORECASE)
        if room_matches:
            room_id = room_matches[0].upper()
            rooms_data = context.get("rooms_timetable_summary", [])
            if rooms_data:
                relevant = [r for r in rooms_data if str(r.get("Room_ID")).upper() == room_id]
                if relevant:
                    df_rel = pd.DataFrame(relevant)
                    return f"### 🏠 Room Schedule: {room_id}\n\n{df_rel.to_markdown(index=False)}"

    # 6. Year-wise Analysis
    if any(p in query_l for p in ["year wise", "by year", "year-wise"]):
        year_groups = context.get("year_groups", {})
        if year_groups:
            res = ["### 📅 Year-wise Timetable Breakdown"]
            for year, sections in sorted(year_groups.items()):
                res.append(f"**{year}:** {len(sections)} sections ({', '.join(sections[:5])}{'...' if len(sections) > 5 else ''})")
            return "\n\n".join(res)
    
    # Match specific year (e.g. "Year 2" or "Y2")
    year_match = re.search(r"(?:year|y)\s*(\d)", query_l)
    if year_match:
        year_num = year_match.group(1)
        year_key = f"Y{year_num}"
        year_groups = context.get("year_groups", {})
        if year_key in year_groups:
            sections = year_groups[year_key]
            return f"### 🎓 Academic Year: {year_key}\nThis year has **{len(sections)} sections**: {', '.join(sections)}. \n\n*You can ask for a specific section timetable from this list.*"

    # 7. Summary / Project Stats
    if any(p in query_l for p in ["summary", "overview", "stats", "statistics"]):
        sections = context.get("section_count", 0)
        faculty = context.get("faculty_count", 0)
        name = context.get("timetable_name", "Unknown")
        return f"### 📈 Project Overview: {name}\n- **Total Sections:** {sections}\n- **Total Faculty:** {faculty}\n- **Status:** Timetable solved and verified."
    
    return None

def show_ai_tools_page():
    """Specialized AI Agents page for advanced operations."""
    st.title("AI Agents Workshop")
    
    if st.button("← Back to Home", key="ai_tools_back"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()
    
    st.markdown("---")
    st.caption("Deploy specialized AI agents to automate complex timetable tasks.")
    
    # Model selection
    model_options = list_local_models()
    default_model = "llama3.2:latest"
    if model_options and default_model not in model_options:
        default_model = model_options[0]
    model_name = st.sidebar.text_input(
        "Agent Intelligence Model",
        value=st.session_state.get("ollama_model", default_model),
        key="ai_agents_model",
    )
    st.session_state.ollama_model = model_name

    # Select saved timetable for context
    timetable_dirs = _list_timetable_outputs()
    if not timetable_dirs:
        st.warning("No generated timetables found. Some agents require a generated timetable to function.")
        selected_dir = None
    else:
        selected_idx = st.selectbox(
            "Target Timetable Context",
            range(len(timetable_dirs)),
            format_func=lambda i: timetable_dirs[i][0],
            key="ai_agents_timetable_select",
        )
        _, selected_dir, _ = timetable_dirs[selected_idx]

    agent_tabs = st.tabs([
        "Leave Replacement",
        "Timetable Query",
        "Quality Audit",
        "Admin Report",
        "Auto Scheduler (Autopilot)"
    ])

    with agent_tabs[0]:
        st.subheader("Leave Replacement Agent")
        st.info("AI-powered substitute selection based on real-time availability.")
        
        if not selected_dir:
            st.error("Select a timetable context first.")
        else:
            faculty_paths = _faculty_files(selected_dir)
            faculty_name_map = _build_faculty_name_map(selected_dir)
            faculty_labels = [f"{fid} - {faculty_name_map.get(fid, '')}".strip(" -") for fid in faculty_paths.keys()]
            
            col1, col2 = st.columns(2)
            with col1:
                absent_label = st.selectbox("Faculty on leave", faculty_labels, key="agent_leave_faculty")
                absent_id = absent_label.split(" - ", 1)[0] if absent_label else ""
            with col2:
                days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
                day = st.selectbox("Leave day", days, key="agent_leave_day")
            
            # Show current schedule to pick periods
            schedule_df = _read_csv_if_exists(faculty_paths.get(absent_id), index_col=0)
            if not schedule_df.empty:
                st.caption(f"Current schedule for {absent_label}:")
                st.dataframe(schedule_df.loc[[day]] if day in schedule_df.index else pd.DataFrame(), use_container_width=True)
                
                period_cols = [c for c in schedule_df.columns if str(c).startswith("P")]
                periods = st.multiselect("Periods to cover", period_cols, default=period_cols, key="agent_leave_periods")
                
                if st.button("Calculate Replacements", type="primary"):
                    with st.spinner("Calculating coverage..."):
                        # 1. Run traditional logic first
                        calculated_plan_df = _build_leave_plan(selected_dir, absent_id, day)
                        st.session_state.last_leave_plan = calculated_plan_df
                        st.session_state.last_absent_label = absent_label
                        st.session_state.last_leave_day = day
                        st.session_state.last_leave_periods = periods

                # Always show the traditional results if they exist
                if st.session_state.get("last_leave_plan") is not None:
                    plan_df = st.session_state.last_leave_plan
                    if plan_df.empty:
                        st.warning("No classes found for this faculty/day.")
                    else:
                        st.markdown("### 📋 Traditional Substitution Plan")
                        st.dataframe(plan_df, use_container_width=True, hide_index=True)
                        

    with agent_tabs[1]:
        st.subheader("🤖 Timetable Chat Agent")
        st.caption("Ask questions, generate reports, or just chat about your timetable data.")
        
        if not selected_dir:
            st.error("Select a timetable context first.")
        else:
            # Initialize Chat History for Agent
            if "agent_messages" not in st.session_state:
                st.session_state.agent_messages = []
            
            # Display chat messages
            for msg in st.session_state.agent_messages:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])
            
            # Chat input
            if prompt := st.chat_input("Ask me anything about your timetables...", key="agent_chat_input"):
                # Display user message
                with st.chat_message("user"):
                    st.markdown(prompt)
                st.session_state.agent_messages.append({"role": "user", "content": prompt})
                
                # Generate response
                with st.chat_message("assistant"):
                    with st.spinner("🤖 Analyzing and thinking..."):
                        # Build context with conversation history
                        context = _build_manage_agent_context(selected_dir, prompt)
                        
                        # Build a conversational prompt that includes history
                        history_text = "\n".join([f"{m['role']}: {m['content']}" for m in st.session_state.agent_messages[-5:]])
                        
                        system_prompt = build_project_system_prompt(
                            "ATS Timetable Expert", 
                            "engage in a professional conversation and provide requested timetable views/analysis", 
                            "Professional Markdown with tables"
                        )
                        
                        # Check for traditional data first
                        traditional_data = try_handle_agent_query_traditionally(prompt, context)
                        
                        if traditional_data:
                            # Use AI to polish the traditional data
                            hybrid_user_prompt = (
                                f"Previous Conversation:\n{history_text}\n\n"
                                f"Current Query: {prompt}\n\n"
                                f"The system extracted this verified data:\n{traditional_data}\n\n"
                                "Please present this data conversationally. Answer the user's question directly using this data."
                            )
                            response = _generate_ai_response(system_prompt, hybrid_user_prompt, model_name)
                        else:
                            # General conversational analysis
                            base_user_prompt = build_timetable_query_prompt(context, prompt)
                            final_user_prompt = f"Previous Conversation History:\n{history_text}\n\n{base_user_prompt}"
                            response = _generate_ai_response(system_prompt, final_user_prompt, model_name)
                        
                        st.markdown(response)
                        st.session_state.agent_messages.append({"role": "assistant", "content": response})
                
            if st.button("🗑️ Clear Conversation", key="clear_chat"):
                st.session_state.agent_messages = []
                st.rerun()

    with agent_tabs[2]:
        st.subheader("Quality Audit Agent")
        st.info("Deep-dive review of timetable health and operational risks.")
        
        if not selected_dir:
            st.error("Select a timetable context first.")
        else:
            if st.button("Run AI Audit", type="primary"):
                with st.spinner("🤖 AI Auditor is analyzing project data..."):
                    context = _build_manage_agent_context(selected_dir, "Full health audit")
                    system_prompt = build_project_system_prompt("Quality Auditor", "identify risks and fixes", "Markdown")
                    user_prompt = build_quality_audit_prompt(context)
                    response = _generate_ai_response(system_prompt, user_prompt, model_name)
                    
                    st.markdown("### 🔍 🤖 AI-Generated Health Audit")
                    st.info("This audit was generated by analyzing current timetable constraints and distribution.")
                    st.markdown(response)

    with agent_tabs[3]:
        st.subheader("Admin Report Generator")
        st.info("Generate professional summaries for department heads and management.")
        
        if not selected_dir:
            st.error("Select a timetable context first.")
        else:
            if st.button("Generate AI Executive Report", type="primary"):
                with st.spinner("🤖 AI is compiling departmental statistics..."):
                    context = _build_manage_agent_context(selected_dir, "Executive Report")
                    system_prompt = build_project_system_prompt("Report Specialist", "create summaries", "Professional Markdown")
                    user_prompt = build_admin_report_prompt(context, "Executive Summary")
                    response = _generate_ai_response(system_prompt, user_prompt, model_name)
                    
                    st.markdown("### 📑 🤖 AI-Generated Executive Report")
                    st.markdown(response)

    with agent_tabs[4]:
        st.subheader("Auto Scheduler (Autopilot)")
        st.info("The one-click pipeline to validate, solve, and audit.")
        
        steps = ["validate", "explain", "suggest", "audit", "report"]
        selected_step = st.select_slider("Select Pipeline Stage", options=steps)
        
        if st.button("Run Autopilot Stage", type="primary"):
            with st.spinner(f"Autopilot is running {selected_step}..."):
                # Use last problem if available, or load from context
                context = {}
                if selected_dir:
                    context = _build_saved_timetable_context(selected_dir)
                
                system_prompt = build_project_system_prompt("Auto Scheduler Agent", "manage pipeline stages", "Operational markdown")
                user_prompt = build_auto_scheduler_prompt(context, selected_step)
                response = _generate_ai_response(system_prompt, user_prompt, model_name)
                st.markdown(response)


# Main application router
render_sidebar_navigation()

if st.session_state.current_page == _PAGE_LANDING:
    show_landing_page()
elif st.session_state.current_page == _PAGE_GENERATOR:
    show_generator_page()
elif st.session_state.current_page == _PAGE_HISTORY:
    show_history_page()
elif st.session_state.current_page == _PAGE_MANAGE:
    show_manage_page()
elif st.session_state.current_page == _PAGE_AI_TOOLS:
    show_ai_tools_page()
