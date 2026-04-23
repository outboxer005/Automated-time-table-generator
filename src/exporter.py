from __future__ import annotations

import os
from collections import defaultdict
from typing import Dict, List, Tuple
from datetime import datetime

import pandas as pd

try:
    from .models import ProblemData, Timeslot
    from .timetable_solver import SolveResult
except ImportError:
    from models import ProblemData, Timeslot
    from timetable_solver import SolveResult


def _ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def build_grids_by_section(result: SolveResult) -> Dict[str, pd.DataFrame]:
    # Build a grid day x period_index per section
    timeslots = result.timeslots
    days = sorted({(t.day_index, t.day_name) for t in timeslots}, key=lambda x: x[0])
    periods_by_day: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        periods_by_day[t.day_index].append(t.period_index)
    for k in periods_by_day:
        periods_by_day[k] = sorted(sorted(set(periods_by_day[k])))

    grids: Dict[str, pd.DataFrame] = {}
    for section_id, by_t in result.schedule_by_section.items():
        # Build a table with rows=day, columns=periods present in that day
        # We'll fill cells with "COURSE (FACULTY) [kind]" or blank for break/no class
        rows = []
        index = []
        total_hours = 0  # Track total class hours
        
        for day_idx, day_name in days:
            cols: List[str] = []
            for p in periods_by_day[day_idx]:
                # find timeslot_id
                tid = next(t.timeslot_id for t in timeslots if t.day_index == day_idx and t.period_index == p)
                entry = by_t.get(tid)
                label = ""
                if entry is not None:
                    course_id, faculty_id, room_id, kind = entry
                    parts: List[str] = [course_id]
                    if faculty_id:
                        parts.append(f"({faculty_id})")
                    parts.append(f"[{kind}]")
                    if room_id:
                        parts.append(f"@{room_id}")
                    label = " ".join(parts)
                    total_hours += 1  # Count class period
                else:
                    # break or free
                    if next(t for t in timeslots if t.timeslot_id == tid).is_break:
                        label = "BREAK"
                    else:
                        label = ""
                cols.append(label)
            rows.append(cols)
            index.append(day_name)
        
        # Add summary row with total hours
        max_cols = max((len(r) for r in rows), default=0)
        summary_row = [""] * max_cols
        if max_cols > 0:
            summary_row[-1] = f"Total Hours/Week: {total_hours}"
        rows.append(summary_row)
        index.append("SUMMARY")
        
        # Create DataFrame; columns are like P1, P2, ... but per-day may differ
        col_names = [f"P{i+1}" for i in range(max_cols)]
        df = pd.DataFrame(rows, index=index, columns=col_names)
        grids[section_id] = df
    return grids


def build_grids_by_faculty(result: SolveResult, problem: ProblemData = None) -> Dict[str, pd.DataFrame]:
    # Similar to section grids, but include faculty name in schedule
    timeslots = result.timeslots
    days = sorted({(t.day_index, t.day_name) for t in timeslots}, key=lambda x: x[0])
    periods_by_day: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        periods_by_day[t.day_index].append(t.period_index)
    for k in periods_by_day:
        periods_by_day[k] = sorted(sorted(set(periods_by_day[k])))

    # Get faculty names if available
    faculty_name_map = {}
    if problem:
        faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}

    grids: Dict[str, pd.DataFrame] = {}
    for faculty_id, by_t in result.schedule_by_faculty.items():
        rows = []
        index = []
        total_hours = 0  # Track total teaching hours
        
        # Add faculty name row at the top
        faculty_name = faculty_name_map.get(faculty_id, "")
        max_cols = 0
        for day_idx, day_name in days:
            cols: List[str] = []
            for p in periods_by_day[day_idx]:
                tid = next(t.timeslot_id for t in timeslots if t.day_index == day_idx and t.period_index == p)
                entry = by_t.get(tid)
                label = ""
                if entry is not None:
                    course_id, section_id, room_id, kind = entry
                    parts: List[str] = [course_id, f"(Sec {section_id})", f"[{kind}]"]
                    if room_id:
                        parts.append(f"@{room_id}")
                    label = " ".join(parts)
                    total_hours += 1  # Count teaching period
                else:
                    if next(t for t in timeslots if t.timeslot_id == tid).is_break:
                        label = "BREAK"
                    else:
                        label = ""
                cols.append(label)
            rows.append(cols)
            index.append(day_name)
            max_cols = max(max_cols, len(cols))
        
        # Add summary row with total hours
        summary_row = [""] * max_cols
        if max_cols > 0:
            summary_row[-1] = f"Total Hours/Week: {total_hours}"
        rows.append(summary_row)
        index.append("SUMMARY")
        
        col_names = [f"P{i+1}" for i in range(max_cols)]
        df = pd.DataFrame(rows, index=index, columns=col_names)
        grids[faculty_id] = df
    return grids


def build_availability_grid(result: SolveResult, resource_type: str = "rooms") -> pd.DataFrame:
    """Build a grid showing available rooms or faculty per timeslot.
    
    Args:
        result: SolveResult with availability data
        resource_type: 'rooms' or 'faculty'
    
    Returns:
        DataFrame with days as rows, periods as columns, cells show available resources
    """
    timeslots = result.timeslots
    days = sorted({(t.day_index, t.day_name) for t in timeslots}, key=lambda x: x[0])
    periods_by_day: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        periods_by_day[t.day_index].append(t.period_index)
    for k in periods_by_day:
        periods_by_day[k] = sorted(set(periods_by_day[k]))
    
    availability_map = result.available_rooms if resource_type == "rooms" else result.available_faculty
    if availability_map is None:
        availability_map = {}
    
    rows = []
    index = []
    for day_idx, day_name in days:
        row: List[str] = []
        for p in periods_by_day[day_idx]:
            tid = next(t.timeslot_id for t in timeslots if t.day_index == day_idx and t.period_index == p)
            if next(t for t in timeslots if t.timeslot_id == tid).is_break:
                row.append("BREAK")
            else:
                available = availability_map.get(tid, [])
                row.append(", ".join(available) if available else "(all occupied)")
        rows.append(row)
        index.append(day_name)
    
    max_cols = max((len(r) for r in rows), default=0)
    col_names = [f"P{i+1}" for i in range(max_cols)]
    df = pd.DataFrame(rows, index=index, columns=col_names)
    return df


def build_grids_by_room(result: SolveResult) -> Dict[str, pd.DataFrame]:
    """Build schedule grids for each room, similar to section grids."""
    timeslots = result.timeslots
    days = sorted({(t.day_index, t.day_name) for t in timeslots}, key=lambda x: x[0])
    periods_by_day: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        periods_by_day[t.day_index].append(t.period_index)
    for k in periods_by_day:
        periods_by_day[k] = sorted(set(periods_by_day[k]))
    
    # Collect all rooms from schedule
    all_rooms = set()
    for by_t in result.schedule_by_section.values():
        for entry in by_t.values():
            _, _, room_id, _ = entry
            if room_id:
                all_rooms.add(room_id)
    
    grids: Dict[str, pd.DataFrame] = {}
    for room_id in sorted(all_rooms):
        rows = []
        index = []
        
        for day_idx, day_name in days:
            cols: List[str] = []
            for p in periods_by_day[day_idx]:
                tid = next(t.timeslot_id for t in timeslots if t.day_index == day_idx and t.period_index == p)
                if next(t for t in timeslots if t.timeslot_id == tid).is_break:
                    cols.append("BREAK")
                    continue
                
                # Find which section/course is using this room at this time
                label = ""
                for sec_id, by_t in result.schedule_by_section.items():
                    if tid in by_t:
                        course_id, faculty_id, r_id, kind = by_t[tid]
                        if r_id == room_id:
                            parts = [course_id, f"(Sec {sec_id})"]
                            if faculty_id:
                                parts.append(f"({faculty_id})")
                            parts.append(f"[{kind}]")
                            label = " ".join(parts)
                            break
                cols.append(label)
            rows.append(cols)
            index.append(day_name)
        
        max_cols = max((len(r) for r in rows), default=0)
        col_names = [f"P{i+1}" for i in range(max_cols)]
        df = pd.DataFrame(rows, index=index, columns=col_names)
        grids[room_id] = df
    
    return grids


def build_faculty_assignment_structure(result: SolveResult, problem: ProblemData) -> pd.DataFrame:
    """Build a detailed structure showing exact L, T, P assignments per faculty per section/course."""
    req_map = problem.section_course_requirements_map()
    lab_block_size_map: Dict[Tuple[str, str], int] = {}
    for req in problem.section_requirements:
        key = (req.section_id, req.course_id)
        lab_block_size_map[key] = req.lab_block_size if req.lab_block_size else 2

    actual_counts: Dict[Tuple[str, str, str], Dict[str, int]] = defaultdict(lambda: {"L": 0, "T": 0, "P": 0})
    for section_id, schedule in result.schedule_by_section.items():
        for _, (course_id, faculty_id, _, kind) in schedule.items():
            key = (section_id, course_id, faculty_id)
            if kind == "lecture":
                actual_counts[key]["L"] += 1
            elif kind == "tutorial":
                actual_counts[key]["T"] += 1
            elif kind == "lab":
                actual_counts[key]["P"] += 1
    
    rows = []
    for assignment in problem.faculty_courses:
        key = (assignment.section_id, assignment.course_id, assignment.faculty_id)
        actual = actual_counts.get(key, {"L": 0, "T": 0, "P": 0})
        block_size = lab_block_size_map.get((assignment.section_id, assignment.course_id), 2)
        assigned_p_periods = assignment.lab_sessions * block_size
        rows.append({
            "Faculty_ID": assignment.faculty_id,
            "Section_ID": assignment.section_id,
            "Course_ID": assignment.course_id,
            "Assigned_L": assignment.lecture_periods,
            "Assigned_T": assignment.tutorial_periods,
            "Assigned_P": assigned_p_periods,
            "Scheduled_L": actual["L"],
            "Scheduled_T": actual["T"],
            "Scheduled_P": actual["P"],
            "Match": "✓" if (actual["L"] == assignment.lecture_periods and actual["T"] == assignment.tutorial_periods and actual["P"] == assigned_p_periods) else "✗"
        })
    
    # Ensure DataFrame has all expected columns even if empty
    if not rows:
        return pd.DataFrame(columns=["Faculty_ID", "Section_ID", "Course_ID", "Assigned_L", "Assigned_T", "Assigned_P", "Scheduled_L", "Scheduled_T", "Scheduled_P", "Match"])
    
    return pd.DataFrame(rows)


def build_timetable_explanation_context(
    result: SolveResult,
    problem: ProblemData,
    faculty_assignments_df: pd.DataFrame = None,
) -> Dict[str, object]:
    """Build a compact factual summary that a local LLM can explain to the user."""
    req_map = problem.section_course_requirements_map()
    course_by_id = problem.course_by_id()
    faculty_by_id = {f.faculty_id: f for f in problem.faculty}

    actual_counts: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(lambda: {"L": 0, "T": 0, "P": 0})
    faculty_hours: Dict[str, int] = defaultdict(int)
    roomless_entries: List[Dict[str, str]] = []

    for section_id, schedule in result.schedule_by_section.items():
        for timeslot_id, (course_id, faculty_id, room_id, kind) in schedule.items():
            key = (section_id, course_id)
            if kind == "lecture":
                actual_counts[key]["L"] += 1
            elif kind == "tutorial":
                actual_counts[key]["T"] += 1
            elif kind == "lab":
                actual_counts[key]["P"] += 1

            if faculty_id:
                faculty_hours[faculty_id] += 1

            if not room_id:
                roomless_entries.append(
                    {
                        "section": section_id,
                        "course": course_id,
                        "faculty": faculty_id or "",
                        "kind": kind,
                        "timeslot": str(timeslot_id),
                    }
                )

    section_rows: List[Dict[str, object]] = []
    section_totals: Dict[str, Dict[str, int]] = defaultdict(lambda: {"expected": 0, "actual": 0})
    mismatched_rows = 0

    for (section_id, course_id), expected in req_map.items():
        actual = actual_counts.get((section_id, course_id), {"L": 0, "T": 0, "P": 0})
        expected_p = expected.weekly_lab_sessions * 2
        expected_total = expected.weekly_lectures + expected.weekly_tutorials + expected_p
        actual_total = actual["L"] + actual["T"] + actual["P"]
        is_match = (
            actual["L"] == expected.weekly_lectures
            and actual["T"] == expected.weekly_tutorials
            and actual["P"] == expected_p
        )

        if not is_match:
            mismatched_rows += 1

        section_rows.append(
            {
                "section_id": section_id,
                "course_id": course_id,
                "expected_L": expected.weekly_lectures,
                "expected_T": expected.weekly_tutorials,
                "expected_P": expected_p,
                "actual_L": actual["L"],
                "actual_T": actual["T"],
                "actual_P": actual["P"],
                "expected_total": expected_total,
                "actual_total": actual_total,
                "match": is_match,
            }
        )
        section_totals[section_id]["expected"] += expected_total
        section_totals[section_id]["actual"] += actual_total

    faculty_rows: List[Dict[str, object]] = []
    overloads: List[Dict[str, object]] = []
    for faculty_id, total_hours in sorted(faculty_hours.items()):
        faculty = faculty_by_id.get(faculty_id)
        max_hours = faculty.max_hours_per_week if faculty else None
        excess = total_hours - max_hours if max_hours is not None else 0
        if max_hours is not None and total_hours > max_hours:
            overloads.append(
                {
                    "faculty_id": faculty_id,
                    "faculty_name": faculty.faculty_name if faculty else "",
                    "assigned_hours": total_hours,
                    "max_hours": max_hours,
                    "excess": excess,
                }
            )
        faculty_rows.append(
            {
                "faculty_id": faculty_id,
                "faculty_name": faculty.faculty_name if faculty else "",
                "assigned_hours": total_hours,
                "max_hours": max_hours,
                "excess": excess if max_hours is not None else None,
            }
        )

    verification_summary = None
    if faculty_assignments_df is not None and len(faculty_assignments_df) > 0:
        verification_summary = {
            "rows": int(len(faculty_assignments_df)),
            "matches": int((faculty_assignments_df["Match"] == "✓").sum()) if "Match" in faculty_assignments_df.columns else None,
            "mismatches": int((faculty_assignments_df["Match"] == "✗").sum()) if "Match" in faculty_assignments_df.columns else None,
        }

    return {
        "status": result.status,
        "objective_value": result.objective_value,
        "section_count": len(problem.sections),
        "faculty_count": len(problem.faculty),
        "course_count": len(problem.courses),
        "timeslot_count": len(result.timeslots),
        "section_totals": [
            {
                "section_id": section_id,
                "expected_hours": totals["expected"],
                "actual_hours": totals["actual"],
                "match": totals["expected"] == totals["actual"],
            }
            for section_id, totals in sorted(section_totals.items())
        ],
        "section_course_rows": section_rows,
        "mismatched_section_course_rows": mismatched_rows,
        "faculty_loads": faculty_rows,
        "faculty_overloads": overloads,
        "roomless_entries": roomless_entries[:20],
        "roomless_entry_count": len(roomless_entries),
        "verification_summary": verification_summary,
        "has_rooms": bool(problem.rooms),
        "has_section_day_periods": bool(problem.section_day_periods),
        "course_names": {course.course_id: course.course_name for course in problem.courses},
    }


def create_timestamped_output_dir(base_dir: str = "outputs") -> str:
    """Create a timestamped output directory and return its path."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = os.path.join(base_dir, f"timetable_{timestamp}")
    _ensure_dir(output_dir)
    return output_dir


def _section_sort_key(section_id: str) -> Tuple[int, str]:
    """Sort sections in natural order like 2A1, 2A2, ..., 2A22, 3A1, etc."""
    if not section_id:
        return (0, "")
    digits = "".join(ch for ch in section_id if ch.isdigit())
    letters = "".join(ch for ch in section_id if not ch.isdigit())
    num = int(digits) if digits.isdigit() else 0
    return (num, letters)


def build_consolidated_sections_csv(result: SolveResult) -> pd.DataFrame:
    """Build a single CSV with all sections' timetables stacked vertically with 2 blank rows between sections."""
    section_grids = build_grids_by_section(result)
    all_rows = []
    
    # Sort sections using natural sort
    sorted_section_ids = sorted(section_grids.keys(), key=_section_sort_key)
    
    for idx, section_id in enumerate(sorted_section_ids):
        df = section_grids[section_id]
        # Add section ID as first column
        df_with_section = df.copy()
        df_with_section.insert(0, "Section", section_id)
        all_rows.append(df_with_section)
        
        # Add 2 blank rows between sections (except after the last one)
        if idx < len(sorted_section_ids) - 1:
            max_cols = len(df_with_section.columns)
            blank_row = pd.DataFrame([[""] * max_cols], columns=df_with_section.columns, index=[""])
            all_rows.append(blank_row)
            all_rows.append(blank_row.copy())
    
    if all_rows:
        consolidated = pd.concat(all_rows, ignore_index=False)
        return consolidated
    return pd.DataFrame()


def build_consolidated_faculty_csv(result: SolveResult, problem: ProblemData = None) -> pd.DataFrame:
    """Build a single CSV with all faculty timetables stacked vertically with 2 blank rows between faculty, sorted by faculty ID."""
    faculty_grids = build_grids_by_faculty(result, problem)
    all_rows = []
    
    # Get faculty names if available
    faculty_name_map = {}
    if problem:
        faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}
    
    # Sort faculty by ID (natural sort)
    sorted_faculty_ids = sorted(faculty_grids.keys())
    
    for idx, faculty_id in enumerate(sorted_faculty_ids):
        df = faculty_grids[faculty_id]
        # Add faculty ID and name as first columns
        df_with_faculty = df.copy()
        df_with_faculty.insert(0, "Faculty_ID", faculty_id)
        faculty_name = faculty_name_map.get(faculty_id, "")
        df_with_faculty.insert(1, "Faculty_Name", faculty_name)
        all_rows.append(df_with_faculty)
        
        # Add 2 blank rows between faculty (except after the last one)
        if idx < len(sorted_faculty_ids) - 1:
            max_cols = len(df_with_faculty.columns)
            blank_row = pd.DataFrame([[""] * max_cols], columns=df_with_faculty.columns, index=[""])
            all_rows.append(blank_row)
            all_rows.append(blank_row.copy())
    
    if all_rows:
        consolidated = pd.concat(all_rows, ignore_index=False)
        return consolidated
    return pd.DataFrame()


def build_consolidated_rooms_csv(result: SolveResult) -> pd.DataFrame:
    """Build a single CSV with all room timetables stacked vertically."""
    room_grids = build_grids_by_room(result)
    all_rows = []
    
    for room_id in sorted(room_grids.keys()):
        df = room_grids[room_id]
        # Add room ID as first column
        df_with_room = df.copy()
        df_with_room.insert(0, "Room_ID", room_id)
        all_rows.append(df_with_room)
    
    if all_rows:
        consolidated = pd.concat(all_rows, ignore_index=False)
        return consolidated
    return pd.DataFrame()


def export_all(result: SolveResult, output_dir: str, problem: ProblemData = None) -> None:
    """Export all timetable data to CSV files in the specified directory."""
    _ensure_dir(output_dir)
    
    # Build all grids (pass problem to faculty grids to include names)
    section_grids = build_grids_by_section(result)
    faculty_grids = build_grids_by_faculty(result, problem)
    room_grids = build_grids_by_room(result)

    # Export consolidated CSVs (one file per data type)
    # 1. All sections in one CSV
    consolidated_sections = build_consolidated_sections_csv(result)
    if not consolidated_sections.empty:
        consolidated_sections.to_csv(os.path.join(output_dir, "sections_timetable.csv"), index_label="Day")
    
    # 2. All faculty in one CSV
    consolidated_faculty = build_consolidated_faculty_csv(result, problem)
    if not consolidated_faculty.empty:
        consolidated_faculty.to_csv(os.path.join(output_dir, "faculty_timetable.csv"), index_label="Day")
    
    # 3. All rooms in one CSV
    consolidated_rooms = build_consolidated_rooms_csv(result)
    if not consolidated_rooms.empty:
        consolidated_rooms.to_csv(os.path.join(output_dir, "rooms_timetable.csv"), index_label="Day")
    
    # 4. Available rooms
    if result.available_rooms:
        avail_rooms_df = build_availability_grid(result, resource_type="rooms")
        avail_rooms_df.to_csv(os.path.join(output_dir, "available_rooms.csv"), index_label="Day")
    
    # 5. Available lecturers
    if result.available_faculty:
        avail_faculty_df = build_availability_grid(result, resource_type="faculty")
        avail_faculty_df.to_csv(os.path.join(output_dir, "available_lecturers.csv"), index_label="Day")
    
    # 6. Master timetable (all sections combined view) with 2 blank rows between sections
    timeslots = result.timeslots
    days = sorted({(t.day_index, t.day_name) for t in timeslots}, key=lambda x: x[0])
    periods = sorted(set(t.period_index for t in timeslots))
    
    # Sort sections using natural sort
    sorted_section_ids = sorted(result.schedule_by_section.keys(), key=_section_sort_key)
    
    all_master_rows = []
    all_master_index = []
    
    for section_idx, section_id in enumerate(sorted_section_ids):
        section_rows = []
        section_index = []
        
        for day_idx, day_name in days:
            row: List[str] = []
            for p in periods:
                matches = [t for t in timeslots if t.day_index == day_idx and t.period_index == p]
                if not matches:
                    row.append("N/A")
                    continue
                tid = matches[0].timeslot_id
                if matches[0].is_break:
                    row.append("BREAK")
                    continue
                
                # Check if this section has a class at this time
                by_t = result.schedule_by_section.get(section_id, {})
                if tid in by_t:
                    course_id, _, _, _ = by_t[tid]
                    row.append(f"{course_id}")
                else:
                    row.append("")
            section_rows.append(row)
            section_index.append(day_name)
        
        # Add section header row
        header_row = [section_id] + [""] * (len(periods) - 1)
        all_master_rows.append(header_row)
        all_master_index.append("Section")
        
        # Add section schedule rows
        all_master_rows.extend(section_rows)
        all_master_index.extend(section_index)
        
        # Add 2 blank rows between sections (except after the last one)
        if section_idx < len(sorted_section_ids) - 1:
            blank_row = [""] * len(periods)
            all_master_rows.append(blank_row)
            all_master_index.append("")
            all_master_rows.append(blank_row.copy())
            all_master_index.append("")
    
    master_df = pd.DataFrame(all_master_rows, index=all_master_index, columns=[f"P{i+1}" for i in range(len(periods))])
    master_df.to_csv(os.path.join(output_dir, "master_timetable.csv"), index_label="Day")
    
    # 7. Faculty assignment verification
    if problem is not None:
        faculty_assignments_df = build_faculty_assignment_structure(result, problem)
        faculty_assignments_df.to_csv(os.path.join(output_dir, "faculty_assignments_verification.csv"), index=False)
    
    # Also keep individual files for backward compatibility (in subdirectories)
    sections_dir = os.path.join(output_dir, "sections_individual")
    faculty_dir = os.path.join(output_dir, "faculty_individual")
    rooms_dir = os.path.join(output_dir, "rooms_individual")
    _ensure_dir(sections_dir)
    _ensure_dir(faculty_dir)
    _ensure_dir(rooms_dir)
    
    # Export individual files in sorted order
    sorted_section_ids = sorted(section_grids.keys(), key=_section_sort_key)
    for section_id in sorted_section_ids:
        df = section_grids[section_id]
        df.to_csv(os.path.join(sections_dir, f"section_{section_id}.csv"), index_label="Day")
    
    # Get faculty names if available
    faculty_name_map = {}
    if problem:
        faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}
    
    sorted_faculty_ids = sorted(faculty_grids.keys())
    for faculty_id in sorted_faculty_ids:
        df = faculty_grids[faculty_id]
        # Add faculty name as first row if available
        faculty_name = faculty_name_map.get(faculty_id, "")
        if faculty_name:
            # Create a name row
            name_row = pd.DataFrame([[""] * len(df.columns)], columns=df.columns, index=[f"Faculty: {faculty_name}"])
            df_with_name = pd.concat([name_row, df], ignore_index=False)
        else:
            df_with_name = df
        df_with_name.to_csv(os.path.join(faculty_dir, f"faculty_{faculty_id}.csv"), index_label="Day")
    
    for room_id, df in room_grids.items():
        df.to_csv(os.path.join(rooms_dir, f"room_{room_id}.csv"), index_label="Day")


