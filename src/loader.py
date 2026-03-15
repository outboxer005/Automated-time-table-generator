from __future__ import annotations

import os
from typing import Dict, List, Optional, Tuple

import pandas as pd

try:
    from .models import (
        Course,
        DayPeriod,
        Faculty,
        FacultyCourseAssignment,
        ProblemData,
        Room,
        Section,
        SectionCourseRequirement,
    )
    from .final_format_loader import load_final_format_data
except ImportError:
    from models import (
        Course,
        DayPeriod,
        Faculty,
        FacultyCourseAssignment,
        ProblemData,
        Room,
        Section,
        SectionCourseRequirement,
    )
    from final_format_loader import load_final_format_data


def _read_csv(path: str) -> pd.DataFrame:
    if not os.path.exists(path):
        raise FileNotFoundError(f"Missing required CSV: {path}")
    df = pd.read_csv(path)
    # Normalize column names
    df.columns = [str(c).strip() for c in df.columns]
    return df


def load_p1_courses(p1_file_path: Optional[str]) -> Tuple[Optional[List[str]], Optional[List[str]]]:
    """
    Load P1 (First Period) priority courses from a CSV file.
    
    File format (CSV):
        course_id,priority_type
        OS,required
        DAA,required
        COA,required
        UHV,optional
        FSD,optional
    
    priority_type can be: "required" or "optional"
    - required: Course MUST get a first period (hard constraint)
    - optional: Course PREFERS first period (soft preference)
    
    Returns: (required_courses_list, optional_courses_list) or (None, None) if file not provided
    """
    if not p1_file_path or not os.path.exists(p1_file_path):
        return None, None
    
    try:
        df = pd.read_csv(p1_file_path)
        # Normalize column names
        df.columns = [str(c).strip().lower() for c in df.columns]
        
        if "course_id" not in df.columns or "priority_type" not in df.columns:
            raise ValueError("P1 courses file must have columns: course_id, priority_type")
        
        required_courses = []
        optional_courses = []
        
        for _, row in df.iterrows():
            course_id = str(row["course_id"]).strip()
            priority_type = str(row["priority_type"]).strip().lower()
            
            if not course_id:
                continue
            
            if priority_type == "required":
                required_courses.append(course_id)
            elif priority_type == "optional":
                optional_courses.append(course_id)
            else:
                print(f"Warning: Unknown priority_type '{priority_type}' for course {course_id}, skipping")
        
        return required_courses if required_courses else None, optional_courses if optional_courses else None
    
    except Exception as e:
        print(f"Warning: Could not load P1 courses file '{p1_file_path}': {e}")
        print("Continuing with default P1 courses (if any)")
        return None, None


def load_problem_from_directory(inputs_dir: str, optional_rooms: bool = True, faculty_file: str = None, day_file: str = None, rooms_file: str = None, section_specific_day_file: str = None, p1_courses_file: str = None) -> ProblemData:
    # If explicit files provided, use Final Data Format loader (rooms is optional)
    if faculty_file and day_file:
        print("🔍 Using explicitly provided files...")
        return load_final_format_data(inputs_dir, faculty_file, day_file, rooms_file, section_specific_day_file=section_specific_day_file)
    
    # Standard format loading
    day_df = _read_csv(os.path.join(inputs_dir, "day_worksheet.csv"))
    sections_df = _read_csv(os.path.join(inputs_dir, "sections.csv"))
    faculty_df = _read_csv(os.path.join(inputs_dir, "faculty.csv"))
    courses_df = _read_csv(os.path.join(inputs_dir, "courses.csv"))
    sec_req_df = _read_csv(os.path.join(inputs_dir, "section_course_requirements.csv"))
    fac_course_df = _read_csv(os.path.join(inputs_dir, "faculty_courses.csv"))

    rooms_df: Optional[pd.DataFrame] = None
    if optional_rooms:
        rooms_path = os.path.join(inputs_dir, "rooms.csv")
        if os.path.exists(rooms_path):
            rooms_df = _read_csv(rooms_path)

    day_periods: List[DayPeriod] = []
    required_cols = {"day_name", "period_index", "is_break"}
    missing = required_cols - set(day_df.columns)
    if missing:
        raise ValueError(f"day_worksheet.csv missing columns: {sorted(missing)}")
    # Normalize day_name values to avoid KeyError due to whitespace/case inconsistencies
    day_df["day_name"] = day_df["day_name"].astype(str).str.strip()
    
    # Define natural weekday order (Monday -> Sunday)
    weekday_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    unique_day_names_set = set(day_df["day_name"].tolist())
    
    # Order days by natural weekday sequence, then any remaining alphabetically
    unique_day_names = [d for d in weekday_order if d in unique_day_names_set]
    remaining_days = sorted([d for d in unique_day_names_set if d not in weekday_order])
    unique_day_names.extend(remaining_days)
    
    unique_days = {name: idx for idx, name in enumerate(unique_day_names)}
    for _, row in day_df.iterrows():
        day_periods.append(
            DayPeriod(
                day_index=unique_days[str(row["day_name"]).strip()],
                day_name=str(row["day_name"]).strip(),
                period_index=int(row["period_index"]),
                is_break=bool(int(row["is_break"])) if str(row["is_break"]).strip() != "" else False,
            )
        )

    sections: List[Section] = []
    required_cols = {"section_id", "section_name", "num_students"}
    missing = required_cols - set(sections_df.columns)
    if missing:
        raise ValueError(f"sections.csv missing columns: {sorted(missing)}")
    for _, row in sections_df.iterrows():
        sections.append(
            Section(
                section_id=str(row["section_id"]).strip(),
                section_name=str(row["section_name"]).strip(),
                num_students=int(row["num_students"]),
            )
        )

    faculty: List[Faculty] = []
    required_cols = {"faculty_id", "faculty_name"}
    missing = required_cols - set(faculty_df.columns)
    if missing:
        raise ValueError(f"faculty.csv missing columns: {sorted(missing)}")
    for _, row in faculty_df.iterrows():
        # max_hours_per_week is optional, defaults to 8
        max_hours = 8
        if "max_hours_per_week" in faculty_df.columns and pd.notna(row.get("max_hours_per_week")):
            max_hours = int(row["max_hours_per_week"])
        faculty.append(
            Faculty(
                faculty_id=str(row["faculty_id"]).strip(),
                faculty_name=str(row["faculty_name"]).strip(),
                max_hours_per_week=max_hours,
            )
        )

    courses: List[Course] = []
    
    # Check if using new LTP format or old format
    cols = set(courses_df.columns)
    if {"L", "T", "P"}.issubset(cols):
        # New LTP format: L=Lectures, T=Tutorial, P=Practice(Lab)
        required_cols = {"course_id", "course_name", "L", "T", "P"}
        missing = required_cols - cols
        if missing:
            raise ValueError(f"courses.csv missing columns for LTP format: {sorted(missing)}")
        
        for _, row in courses_df.iterrows():
            L = int(row["L"])  # Lectures per week
            T = int(row["T"])  # Tutorial periods per week
            P = int(row["P"])  # Practice (lab) periods per week (not sessions)
            
            # L = Lecture periods per week
            # T = Tutorial periods per week (treated as lecture periods)
            # P = Practice/Lab periods per week (must be even, each block is 2 hours = 2 periods)
            is_lab = P > 0
            total_lectures = L + T  # L + T = total lecture/tutorial periods
            
            # Validate P: must be even for 2-hour continuous blocks
            if P > 0:
                if P % 2 != 0:
                    raise ValueError(
                        f"ERROR: Course {row['course_id']} has odd P value ({P}). "
                        f"Practice/Lab must be in continuous 2-hour blocks (even number of periods). "
                        f"Please correct P to be an even number (e.g., {P+1} or {P-1})."
                    )
                lab_sessions = P // 2  # Convert periods to number of 2-hour blocks
            else:
                lab_sessions = 0
            
            courses.append(
                Course(
                    course_id=str(row["course_id"]).strip(),
                    course_name=str(row["course_name"]).strip(),
                    is_lab=is_lab,
                    lecture_periods_per_week=total_lectures,
                    lab_sessions_per_week=lab_sessions,  # Number of 2-hour continuous blocks
                    lab_block_size=2 if is_lab else 0,  # Each lab block is exactly 2 periods = 2 hours continuous
                )
            )
    else:
        # Old format
        required_cols = {
            "course_id",
            "course_name",
            "is_lab",
            "lecture_periods_per_week",
            "lab_sessions_per_week",
            "lab_block_size",
        }
        missing = required_cols - cols
        if missing:
            raise ValueError(f"courses.csv missing columns for old format: {sorted(missing)}")
        
        for _, row in courses_df.iterrows():
            courses.append(
                Course(
                    course_id=str(row["course_id"]).strip(),
                    course_name=str(row["course_name"]).strip(),
                    is_lab=bool(int(row["is_lab"])) if str(row["is_lab"]).strip() != "" else False,
                    lecture_periods_per_week=int(row["lecture_periods_per_week"]),
                    lab_sessions_per_week=int(row["lab_sessions_per_week"]),
                    lab_block_size=int(row["lab_block_size"]) if str(row["lab_block_size"]).strip() != "" else 2,
                )
            )

    section_requirements: List[SectionCourseRequirement] = []
    # Check if using new format with weekly_tutorials or old format
    has_tutorials = "weekly_tutorials" in sec_req_df.columns
    if has_tutorials:
        required_cols = {"section_id", "course_id", "weekly_lectures", "weekly_tutorials", "weekly_lab_sessions", "lab_block_size"}
    else:
        required_cols = {"section_id", "course_id", "weekly_lectures", "weekly_lab_sessions", "lab_block_size"}
    missing = required_cols - set(sec_req_df.columns)
    if missing:
        raise ValueError(f"section_course_requirements.csv missing columns: {sorted(missing)}")
    for _, row in sec_req_df.iterrows():
        lab_block_size_val = row["lab_block_size"]
        lab_bs: Optional[int] = None
        if pd.notna(lab_block_size_val) and str(lab_block_size_val).strip() != "":
            try:
                parsed = int(lab_block_size_val)
            except Exception:
                parsed = None
            # Treat non-positive values as unspecified (inherit defaults)
            if parsed is not None and parsed > 0:
                lab_bs = parsed
        weekly_tutorials = int(row["weekly_tutorials"]) if has_tutorials else 0
        section_requirements.append(
            SectionCourseRequirement(
                section_id=str(row["section_id"]).strip(),
                course_id=str(row["course_id"]).strip(),
                weekly_lectures=int(row["weekly_lectures"]),
                weekly_tutorials=weekly_tutorials,
                weekly_lab_sessions=int(row["weekly_lab_sessions"]),
                lab_block_size=lab_bs,
            )
        )

    req_lookup: Dict[Tuple[str, str], SectionCourseRequirement] = {}
    for req in section_requirements:
        key = (req.section_id, req.course_id)
        req_lookup[key] = req

    faculty_courses: List[FacultyCourseAssignment] = []
    required_cols = {"faculty_id", "course_id", "section_id"}
    missing = required_cols - set(fac_course_df.columns)
    if missing:
        raise ValueError(f"faculty_courses.csv missing columns: {sorted(missing)}")
    for _, row in fac_course_df.iterrows():
        section_id = str(row["section_id"]).strip()
        course_id = str(row["course_id"]).strip()
        faculty_id = str(row["faculty_id"]).strip()
        req = req_lookup.get((section_id, course_id))
        lectures = req.weekly_lectures if req else 0
        tutorials = req.weekly_tutorials if req else 0
        lab_sessions = req.weekly_lab_sessions if req else 0
        faculty_courses.append(
            FacultyCourseAssignment(
                faculty_id=faculty_id,
                course_id=course_id,
                section_id=section_id,
                lecture_periods=lectures,
                tutorial_periods=tutorials,
                lab_sessions=lab_sessions,
            )
        )

    rooms: Optional[List[Room]] = None
    if rooms_df is not None:
        required_cols = {"room_id", "room_name", "capacity", "is_lab"}
        missing = required_cols - set(rooms_df.columns)
        if missing:
            raise ValueError(f"rooms.csv missing columns: {sorted(missing)}")
        rooms = []
        seen_room_ids: set = set()
        for _, row in rooms_df.iterrows():
            room_id = str(row["room_id"]).strip()
            room_name = str(row["room_name"]).strip()
            # Fix duplicate room IDs: use "N" + room_name for duplicates so
            # floor-3 rooms (name "301") get unique IDs like "N301" instead of "N401".
            if room_id in seen_room_ids:
                room_id = "N" + room_name
            if room_id in seen_room_ids:
                continue  # skip true duplicates
            seen_room_ids.add(room_id)
            rooms.append(
                Room(
                    room_id=room_id,
                    room_name=room_name,
                    capacity=int(row["capacity"]),
                    is_lab=bool(int(row["is_lab"])) if str(row["is_lab"]).strip() != "" else False,
                )
            )

    # Load P1 priority courses if file provided
    p1_required, p1_optional = None, None
    if p1_courses_file:
        p1_required, p1_optional = load_p1_courses(p1_courses_file)
    elif inputs_dir:
        # Try to find p1_courses.csv in the inputs directory
        p1_file_path = os.path.join(inputs_dir, "p1_courses.csv")
        if os.path.exists(p1_file_path):
            p1_required, p1_optional = load_p1_courses(p1_file_path)

    return ProblemData(
        day_periods=day_periods,
        sections=sections,
        faculty=faculty,
        courses=courses,
        section_requirements=section_requirements,
        faculty_courses=faculty_courses,
        rooms=rooms,
        p1_required_courses=p1_required,
        p1_optional_courses=p1_optional,
    )


