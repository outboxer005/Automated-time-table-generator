#!/usr/bin/env python3
"""
Final Data Format Loader
Loads data from the consolidated faculty assignment format where everything is in one file.

Format: Fac_id, Name of Faculty, Prescribed Load, Section-1, Subject-1, L, T, P, Section-2, Subject-2, L, T, P, ...
"""

import os
from collections import defaultdict
from typing import Dict, List, Set, Tuple

import pandas as pd

try:
    from .models import ProblemData, Course, Section, Faculty, SectionCourseRequirement, FacultyCourseAssignment, Room, DayPeriod
except ImportError:
    from models import ProblemData, Course, Section, Faculty, SectionCourseRequirement, FacultyCourseAssignment, Room, DayPeriod


def load_final_format_data(directory_path: str, faculty_file: str = None, day_file: str = None, rooms_file: str = None, section_specific_day_file: str = None, p1_courses_file: str = None) -> ProblemData:
    """
    Load data from explicitly provided file paths only.
    NO automatic file detection or creation.
    Rooms file is optional - default rooms will be created if not provided.
    """
    
    # Require explicit file paths for faculty and day files
    if not faculty_file:
        raise FileNotFoundError("Faculty file path must be explicitly provided")
    if not day_file:
        raise FileNotFoundError("Day worksheet file path must be explicitly provided")
        
    # Load required files
    if not os.path.exists(faculty_file):
        raise FileNotFoundError(f"Faculty file not found: {faculty_file}")
    if not os.path.exists(day_file):
        raise FileNotFoundError(f"Day worksheet file not found: {day_file}")
    
    df_faculty_raw = pd.read_csv(faculty_file)
    df_days = pd.read_csv(day_file)
    
    # Handle optional rooms file - only use rooms if explicitly provided
    if rooms_file and os.path.exists(rooms_file):
        print(f"📄 Using provided rooms file: {rooms_file}")
        df_rooms = pd.read_csv(rooms_file)
        use_rooms = True
    else:
        print("🚫 No rooms file provided - room assignment will be skipped")
        df_rooms = None
        use_rooms = False
    
    # Parse the consolidated data
    courses, sections, faculty, section_requirements, faculty_courses = _parse_consolidated_data(df_faculty_raw)
    
    # Convert day worksheet (standard global day worksheet)
    day_periods = []
    day_name_to_index = {"Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3, "Friday": 4, "Saturday": 5}
    
    for _, row in df_days.iterrows():
        day_name = str(row["day_name"]).strip()
        day_index = day_name_to_index.get(day_name, 0)
        
        day_periods.append(DayPeriod(
            day_index=day_index,
            day_name=day_name,
            period_index=int(row["period_index"]),
            is_break=bool(int(row["is_break"]))
        ))
    
    # Load optional section-specific day worksheet (for freezing periods)
    section_day_periods = None
    if section_specific_day_file and os.path.exists(section_specific_day_file):
        try:
            from section_day_loader import load_section_specific_day_worksheet
            section_day_periods = load_section_specific_day_worksheet(section_specific_day_file)
            print(f"✅ Loaded optional section-specific day worksheet: {len(section_day_periods)} sections")
            print(f"   This will freeze periods marked as 0 for each section")
        except Exception as e:
            print(f"⚠️  Warning: Could not load section-specific day worksheet: {e}")
            print(f"   Continuing with standard day worksheet only")
            section_day_periods = None
    
    # Convert rooms only if provided
    if use_rooms and df_rooms is not None:
        # Check if rooms file has required columns
        required_cols = {"room_id", "room_name", "capacity", "is_lab"}
        missing_cols = required_cols - set(df_rooms.columns)
        if missing_cols:
            print(f"⚠️  Warning: Rooms file missing required columns: {sorted(missing_cols)}")
            print(f"   Available columns: {sorted(df_rooms.columns)}")
            print("   Skipping room assignment")
            rooms = None
        elif len(df_rooms) == 0:
            print("⚠️  Warning: Rooms file is empty - skipping room assignment")
            rooms = None
        else:
            rooms = []
            seen_room_ids: set = set()
            for _, row in df_rooms.iterrows():
                try:
                    room_id = str(row["room_id"]).strip()
                    room_name = str(row["room_name"]).strip()
                    # Fix duplicate room IDs: e.g. both floor-4 (401) and floor-3 (301)
                    # may share the same ID "N401". Use "N" + room_name for duplicates.
                    if room_id in seen_room_ids:
                        room_id = "N" + room_name
                    if room_id in seen_room_ids:
                        print(f"⚠️  Warning: Skipping duplicate room entry (ID: {room_id}, name: {room_name})")
                        continue
                    seen_room_ids.add(room_id)
                    rooms.append(Room(
                        room_id=room_id,
                        room_name=room_name,
                        capacity=int(row["capacity"]),
                        is_lab=bool(int(row["is_lab"])) if str(row["is_lab"]).strip() != "" else False
                    ))
                except (KeyError, ValueError) as e:
                    print(f"⚠️  Warning: Error parsing room row: {e}")
                    print(f"   Row data: {dict(row)}")
                    continue
            if rooms:
                print(f"✅ Loaded {len(rooms)} rooms for assignment (after deduplication)")
            else:
                print("⚠️  Warning: No valid rooms loaded - skipping room assignment")
                rooms = None
    else:
        rooms = None
        print("🚫 No room assignment - rooms set to None")
    
    # Load P1 priority courses if file provided
    p1_required, p1_optional = None, None
    if p1_courses_file and os.path.exists(p1_courses_file):
        try:
            from .loader import load_p1_courses
        except ImportError:
            from loader import load_p1_courses
        p1_required, p1_optional = load_p1_courses(p1_courses_file)
        if p1_required or p1_optional:
            print(f"✅ Loaded P1 priority courses: {len(p1_required or [])} required, {len(p1_optional or [])} optional")
    elif directory_path:
        # Try to find p1_courses.csv in the directory
        p1_file_path = os.path.join(directory_path, "p1_courses.csv")
        if os.path.exists(p1_file_path):
            try:
                from .loader import load_p1_courses
            except ImportError:
                from loader import load_p1_courses
            p1_required, p1_optional = load_p1_courses(p1_file_path)
            if p1_required or p1_optional:
                print(f"✅ Loaded P1 priority courses from directory: {len(p1_required or [])} required, {len(p1_optional or [])} optional")
    
    return ProblemData(
        day_periods=day_periods,
        sections=sections,
        faculty=faculty,
        courses=courses,
        section_requirements=section_requirements,
        faculty_courses=faculty_courses,
        rooms=rooms,
        section_day_periods=section_day_periods,
        p1_required_courses=p1_required,
        p1_optional_courses=p1_optional
    )


def _parse_consolidated_data(df: pd.DataFrame) -> Tuple[List[Course], List[Section], List[Faculty], List[SectionCourseRequirement], List[FacultyCourseAssignment]]:
    """Parse the consolidated faculty assignment data."""
    
    sections_set: Set[str] = set()
    faculty_list: List[Faculty] = []
    section_requirement_totals: Dict[Tuple[str, str], Dict[str, int]] = defaultdict(lambda: {"L": 0, "T": 0, "P": 0})
    faculty_assignments: List[FacultyCourseAssignment] = []
    
    print(f"📋 Parsing {len(df)} faculty records...")
    
    for _, row in df.iterrows():
        if pd.isna(row.iloc[0]) or str(row.iloc[0]).strip() == "":
            continue
            
        fac_id = str(row.iloc[0]).strip()
        fac_name = str(row.iloc[1]).strip() if not pd.isna(row.iloc[1]) else fac_id
        prescribed_load = int(row.iloc[2]) if not pd.isna(row.iloc[2]) else 18

        faculty_list.append(
            Faculty(
            faculty_id=fac_id,
            faculty_name=fac_name,
                max_hours_per_week=prescribed_load,
            )
        )

        assignment_idx = 3
        while assignment_idx + 4 < len(row):
            section_id = row.iloc[assignment_idx] if not pd.isna(row.iloc[assignment_idx]) else ""
            subject_id = row.iloc[assignment_idx + 1] if not pd.isna(row.iloc[assignment_idx + 1]) else ""
            
            if not section_id or not subject_id:
                assignment_idx += 5
                continue
                
            section_id = str(section_id).strip()
            subject_id = str(subject_id).strip()
            
            try:
                L = int(row.iloc[assignment_idx + 2]) if not pd.isna(row.iloc[assignment_idx + 2]) else 0
                T = int(row.iloc[assignment_idx + 3]) if not pd.isna(row.iloc[assignment_idx + 3]) else 0  
                P = int(row.iloc[assignment_idx + 4]) if not pd.isna(row.iloc[assignment_idx + 4]) else 0
            except (ValueError, TypeError):
                L = T = P = 0
            
            if L == 0 and T == 0 and P == 0:
                assignment_idx += 5
                continue

            sections_set.add(section_id)
            
            if P > 0 and P % 2 != 0:
                    raise ValueError(
                        f"ERROR: {subject_id} (Section {section_id}) has odd P value ({P}). "
                        f"Practice/Lab must be in continuous 2-hour blocks (even number of periods). "
                        f"Please correct P to be an even number (e.g., {P+1} or {P-1})."
                    )

            totals = section_requirement_totals[(section_id, subject_id)]
            totals["L"] += L
            totals["T"] += T
            totals["P"] += P

            faculty_assignments.append(
                FacultyCourseAssignment(
                faculty_id=fac_id,
                course_id=subject_id,
                    section_id=section_id,
                    lecture_periods=L,
                    tutorial_periods=T,
                    lab_sessions=(P // 2) if P > 0 else 0,
                )
            )
            
            assignment_idx += 5

    sections = [
        Section(section_id=section_id, section_name=section_id, num_students=60)
        for section_id in sorted(sections_set)
    ]

    section_requirements: List[SectionCourseRequirement] = []
    for (section_id, course_id), totals in section_requirement_totals.items():
        lab_periods = totals["P"]
        if lab_periods and lab_periods % 2 != 0:
            raise ValueError(
                f"ERROR: Aggregate lab periods for {course_id} (Section {section_id}) are odd ({lab_periods}). "
                "Ensure combined P values are even."
            )
        lab_sessions = lab_periods // 2 if lab_periods else 0
        section_requirements.append(
            SectionCourseRequirement(
                section_id=section_id,
                course_id=course_id,
                weekly_lectures=totals["L"],
                weekly_tutorials=totals["T"],
                weekly_lab_sessions=lab_sessions,
                lab_block_size=2 if lab_sessions > 0 else 0,
            )
        )

    course_signatures: Dict[str, Dict[str, int]] = {}
    for req in section_requirements:
        signature = course_signatures.setdefault(
            req.course_id,
            {
                "lecture_periods_per_week": req.weekly_lectures + req.weekly_tutorials,
                "lab_sessions_per_week": req.weekly_lab_sessions,
                "lab_block_size": req.lab_block_size if req.lab_block_size else 0,
            },
        )
        if (
            signature["lecture_periods_per_week"] != req.weekly_lectures + req.weekly_tutorials
            or signature["lab_sessions_per_week"] != req.weekly_lab_sessions
        ):
            print(
                f"⚠️ Course {req.course_id} has varying L/T/P requirements across sections. "
                "Using the first occurrence as the canonical course definition."
            )
        
    courses: List[Course] = []
    for course_id, info in course_signatures.items():
        courses.append(
            Course(
            course_id=course_id,
                course_name=course_id,
                is_lab=info["lab_sessions_per_week"] > 0,
                lecture_periods_per_week=info["lecture_periods_per_week"],
                lab_sessions_per_week=info["lab_sessions_per_week"],
                lab_block_size=info["lab_block_size"],
            )
        )
    
    print(
        f"✅ Extracted: {len(courses)} courses, {len(sections)} sections, {len(faculty_list)} faculty"
    )
    print(
        f"✅ Generated: {len(section_requirements)} section requirements, {len(faculty_assignments)} faculty assignments"
    )
    
    return courses, sections, faculty_list, section_requirements, faculty_assignments


def _create_default_rooms() -> pd.DataFrame:
    """Create default room configuration."""
    rooms = []
    
    # Create lecture rooms
    for i in range(1, 31):  # 30 lecture rooms
        rooms.append({
            "room_id": f"LR{i:02d}",
            "room_name": f"Lecture Room {i}",
            "capacity": 70,
            "is_lab": 0
        })
    
    # Create lab rooms
    for i in range(1, 16):  # 15 lab rooms  
        rooms.append({
            "room_id": f"LAB{i:02d}",
            "room_name": f"Lab {i}",
            "capacity": 30,
            "is_lab": 1
        })
    
    return pd.DataFrame(rooms)


def export_final_format_to_standard(input_dir: str, output_dir: str) -> None:
    """
    Convert Final Data Format to standard CSV format for compatibility.
    """
    os.makedirs(output_dir, exist_ok=True)
    
    # Load using final format loader
    problem = load_final_format_data(input_dir)
    
    # Export to standard CSV files
    # Day worksheet
    day_data = []
    for dp in problem.day_periods:
        day_data.append({
            "day_name": dp.day_name,
            "period_index": dp.period_index,
            "is_break": int(dp.is_break)
        })
    pd.DataFrame(day_data).to_csv(os.path.join(output_dir, "day_worksheet.csv"), index=False)
    
    # Sections
    section_data = []
    for section in problem.sections:
        section_data.append({
            "section_id": section.section_id,
            "section_name": section.section_name,
            "num_students": section.num_students
        })
    pd.DataFrame(section_data).to_csv(os.path.join(output_dir, "sections.csv"), index=False)
    
    # Faculty
    faculty_data = []
    for faculty in problem.faculty:
        faculty_data.append({
            "faculty_id": faculty.faculty_id,
            "faculty_name": faculty.faculty_name,
            "max_hours_per_week": faculty.max_hours_per_week
        })
    pd.DataFrame(faculty_data).to_csv(os.path.join(output_dir, "faculty.csv"), index=False)
    
    # Courses (LTP format)
    course_data = []
    for course in problem.courses:
        # Convert back to L,T,P format
        L = course.lecture_periods_per_week - (1 if course.lecture_periods_per_week > 3 and not course.is_lab else 0)
        T = 1 if course.lecture_periods_per_week > 3 and not course.is_lab else 0
        # Convert lab sessions (blocks) back to periods: P = sessions * 2 (each block is 2 periods)
        P = course.lab_sessions_per_week * 2 if course.is_lab else 0
        
        # Adjust for common patterns
        if course.course_id in ["DS", "DBMS", "OOP"] and course.lecture_periods_per_week == 4:
            L, T = 2, 2
        elif course.course_id in ["DMS", "DLD"] and course.lecture_periods_per_week == 3:
            L, T = 3, 0
        elif course.course_id == "FEAD" and course.lecture_periods_per_week == 0:
            L, T = 0, 0
        
        course_data.append({
            "course_id": course.course_id,
            "course_name": course.course_name,
            "L": L,
            "T": T,
            "P": P
        })
    pd.DataFrame(course_data).to_csv(os.path.join(output_dir, "courses.csv"), index=False)
    
    # Section Course Requirements
    req_data = []
    for req in problem.section_course_requirements:
        req_data.append({
            "section_id": req.section_id,
            "course_id": req.course_id,
            "weekly_lectures": req.weekly_lectures,
            "weekly_lab_sessions": req.weekly_lab_sessions,
            "lab_block_size": req.lab_block_size if req.lab_block_size > 0 else ""
        })
    pd.DataFrame(req_data).to_csv(os.path.join(output_dir, "section_course_requirements.csv"), index=False)
    
    # Faculty Course Assignments
    assign_data = []
    for assign in problem.faculty_course_assignments:
        assign_data.append({
            "faculty_id": assign.faculty_id,
            "course_id": assign.course_id,
            "section_id": assign.section_id
        })
    pd.DataFrame(assign_data).to_csv(os.path.join(output_dir, "faculty_courses.csv"), index=False)
    
    # Rooms (only if provided)
    if problem.rooms:
        room_data = []
        for room in problem.rooms:
            room_data.append({
                "room_id": room.room_id,
                "room_name": room.room_name,
                "capacity": room.capacity,
                "is_lab": int(room.is_lab)
            })
        pd.DataFrame(room_data).to_csv(os.path.join(output_dir, "rooms.csv"), index=False)
        print(f"📄 Exported rooms.csv with {len(problem.rooms)} rooms")
    else:
        print("🚫 No rooms.csv exported (no rooms provided)")
    
    print(f"✅ Exported Final Data Format to standard CSV files in: {output_dir}")


if __name__ == "__main__":
    import sys
    import argparse
    
    parser = argparse.ArgumentParser(description="Final Data Format Loader")
    parser.add_argument("--input", required=True, help="Input directory with Final Data Format")
    parser.add_argument("--export", help="Export to standard format directory")
    parser.add_argument("--test", action="store_true", help="Test loading the data")
    
    args = parser.parse_args()
    
    if args.test or args.export:
        try:
            problem = load_final_format_data(args.input)
            print(f"✅ Successfully loaded Final Data Format!")
            print(f"   - {len(problem.courses)} courses")
            print(f"   - {len(problem.sections)} sections") 
            print(f"   - {len(problem.faculty)} faculty")
            print(f"   - {len(problem.section_requirements)} section requirements")
            print(f"   - {len(problem.faculty_courses)} faculty assignments")
            
            if args.export:
                export_final_format_to_standard(args.input, args.export)
                
        except Exception as e:
            print(f"❌ Error: {e}")
            sys.exit(1)
