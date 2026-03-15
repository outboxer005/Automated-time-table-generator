from __future__ import annotations

from collections import defaultdict
from typing import Dict, List, Tuple

try:
    from .models import ProblemData, Timeslot
except ImportError:
    from models import ProblemData, Timeslot


class FeasibilityReport:
    def __init__(self) -> None:
        self.errors: List[str] = []
        self.warnings: List[str] = []

    def ok(self) -> bool:
        return len(self.errors) == 0

    def add_error(self, msg: str) -> None:
        self.errors.append(msg)

    def add_warning(self, msg: str) -> None:
        self.warnings.append(msg)


def compute_valid_lab_starts(timeslots: List[Timeslot], block_size: int) -> Dict[int, List[int]]:
    # Returns: day_index -> list of starting timeslot_ids that can fit block_size within day and non-break periods
    starts_by_day: Dict[int, List[int]] = defaultdict(list)
    # Group timeslots by day
    by_day: Dict[int, List[Timeslot]] = defaultdict(list)
    for t in timeslots:
        by_day[t.day_index].append(t)

    for day_idx, day_slots in by_day.items():
        # ensure sorted by period within day
        day_slots = sorted(day_slots, key=lambda x: x.period_index)
        n = len(day_slots)
        for i in range(0, n - block_size + 1):
            window = day_slots[i : i + block_size]
            if any(s.is_break for s in window):
                continue
            # consecutive within the same day by construction
            starts_by_day[day_idx].append(window[0].timeslot_id)
    return starts_by_day


def verify_exact_ltp_allocation(problem: ProblemData) -> FeasibilityReport:
    """Verify that each section gets EXACTLY the prescribed L, T, P hours per week based on actual course assignments."""
    report = FeasibilityReport()
    
    # Calculate expected total hours per section based on actual LTP assignments
    section_expected_hours = defaultdict(int)
    req_map = problem.section_course_requirements_map()
    
    print("📊 Calculating expected hours per section from LTP assignments:")
    
    for (section_id, course_id), req in req_map.items():
        # Calculate hours: L + T + P
        # Note: req.weekly_lab_sessions = P/2 (number of 2-hour sessions from input P)
        # So total lab periods = req.weekly_lab_sessions * 2 = P
        lab_periods = req.weekly_lab_sessions * 2  # Convert sessions back to periods
        course_hours = req.weekly_lectures + req.weekly_tutorials + lab_periods
        section_expected_hours[section_id] += course_hours
        
        print(f"  {section_id} - {course_id}: L={req.weekly_lectures}, T={req.weekly_tutorials}, P={lab_periods} = {course_hours}h")
    
    print("\n📈 Expected total hours per section:")
    for section_id in sorted(section_expected_hours.keys()):
        total = section_expected_hours[section_id]
        print(f"  {section_id}: {total} hours/week")
    
    # Store expected hours for later use (no fixed constraint)
    report.section_expected_hours = dict(section_expected_hours)
    
    # Verify L, T, P are preserved exactly as input
    for (section_id, course_id), req in req_map.items():
        if req.weekly_lab_sessions > 0 and req.lab_block_size != 2:
            report.add_error(f"Course {course_id} for section {section_id}: Lab block size must be exactly 2 hours")
    
    return report


def pre_solve_feasibility_check(problem: ProblemData) -> FeasibilityReport:
    report = FeasibilityReport()
    timeslots = problem.build_timeslots()
    
    # First verify exact LTP allocation
    ltp_report = verify_exact_ltp_allocation(problem)
    report.errors.extend(ltp_report.errors)
    report.warnings.extend(ltp_report.warnings)
    non_break_slots_by_day: Dict[int, int] = defaultdict(int)
    non_break_slots_total = 0
    for t in timeslots:
        if not t.is_break:
            non_break_slots_by_day[t.day_index] += 1
            non_break_slots_total += 1

    # Aggregate required periods per section
    req_map = problem.section_course_requirements_map()
    course_defaults = problem.course_by_id()
    per_section_required_periods: Dict[str, int] = defaultdict(int)
    per_section_lab_blocks: Dict[Tuple[str, int], int] = defaultdict(int)  # (section_id, block_size) -> count

    # Only check courses that are actually assigned to each section
    for section in problem.sections:
        # Get only courses that have requirements for this section
        section_courses = {course_id for (sec_id, course_id) in req_map.keys() if sec_id == section.section_id}
        for course in problem.courses:
            # Skip courses not assigned to this section
            if course.course_id not in section_courses:
                continue
                
            r = req_map.get((section.section_id, course.course_id))
            if r is None:
                # If not specified, use course defaults (could be zeros)
                weekly_lectures = course.lecture_periods_per_week
                weekly_lab_sessions = course.lab_sessions_per_week if course.is_lab else 0
                block_size = course.lab_block_size if course.is_lab else 0
            else:
                weekly_lectures = r.weekly_lectures
                weekly_lab_sessions = r.weekly_lab_sessions
                block_size = r.lab_block_size if r.lab_block_size is not None else (
                    course.lab_block_size if course.is_lab else 0
                )

            per_section_required_periods[section.section_id] += weekly_lectures
            if weekly_lab_sessions and block_size:
                per_section_required_periods[section.section_id] += weekly_lab_sessions * block_size
                per_section_lab_blocks[(section.section_id, block_size)] += weekly_lab_sessions

    # Check availability vs demand per section
    for section in problem.sections:
        if per_section_required_periods[section.section_id] > non_break_slots_total:
            report.add_error(
                f"Section {section.section_id} requires {per_section_required_periods[section.section_id]} periods but only "
                f"{non_break_slots_total} non-break timeslots exist in the week."
            )

    # Check lab start feasibility per day by block size
    # Coarse check: ensure total possible starts across week >= required sessions
    # This is conservative but catches obvious infeasibility
    max_block_size = 0
    for (_, block_size), sessions in per_section_lab_blocks.items():
        if block_size > max_block_size:
            max_block_size = block_size
    if max_block_size:
        starts_cache: Dict[int, List[int]] = {}
        for bsize in sorted({bs for (_, bs) in per_section_lab_blocks.keys()}):
            # count valid starts across all days
            by_day_starts = compute_valid_lab_starts(timeslots, bsize)
            starts_cache[bsize] = [t for day in by_day_starts.values() for t in day]

        for (section_id, block_size), sessions in per_section_lab_blocks.items():
            possible_starts = len(starts_cache.get(block_size, []))
            if possible_starts < sessions:
                report.add_error(
                    f"Section {section_id} needs {sessions} lab blocks of size {block_size}, "
                    f"but only {possible_starts} valid starting positions exist in the week."
                )

    # Assignment coverage check: each (section,course) with nonzero requirement must have a faculty assignment
    # Only check courses that are actually assigned to each section
    assignments_by_pair = problem.assignments_by_section_course()
    for section in problem.sections:
        # Get only courses that have requirements for this section
        section_courses = {course_id for (sec_id, course_id) in req_map.keys() if sec_id == section.section_id}
        for course in problem.courses:
            # Skip courses not assigned to this section
            if course.course_id not in section_courses:
                continue
                
            req = req_map.get((section.section_id, course.course_id))
            if req is None:
                weekly_lectures = course.lecture_periods_per_week
                weekly_lab_sessions = course.lab_sessions_per_week if course.is_lab else 0
                weekly_tutorials = 0
                block_size_eff = course.lab_block_size if course.is_lab else 0
            else:
                weekly_lectures = req.weekly_lectures
                weekly_tutorials = req.weekly_tutorials
                weekly_lab_sessions = req.weekly_lab_sessions
                block_size_eff = req.lab_block_size if req.lab_block_size is not None else (course.lab_block_size if course.is_lab else 0)

            assignments = assignments_by_pair.get((section.section_id, course.course_id), [])
            assigned_lectures = sum(a.lecture_periods for a in assignments)
            assigned_tutorials = sum(a.tutorial_periods for a in assignments)
            assigned_labs = sum(a.lab_sessions for a in assignments)

            if weekly_lectures != assigned_lectures:
                report.add_error(
                    f"Lecture allocation mismatch for Section {section.section_id}, Course {course.course_id}: "
                    f"expected {weekly_lectures}, assigned {assigned_lectures} across faculty."
                )
            if weekly_tutorials != assigned_tutorials:
                report.add_error(
                    f"Tutorial allocation mismatch for Section {section.section_id}, Course {course.course_id}: "
                    f"expected {weekly_tutorials}, assigned {assigned_tutorials}."
                )
            if weekly_lab_sessions != assigned_labs:
                report.add_error(
                    f"Lab allocation mismatch for Section {section.section_id}, Course {course.course_id}: "
                    f"expected {weekly_lab_sessions} sessions, assigned {assigned_labs}."
                )

            if weekly_lab_sessions and course.is_lab:
                if block_size_eff != 2:
                    report.add_error(
                        f"Lab block size must be 2 periods for Section {section.section_id}, Course {course.course_id} (found {block_size_eff})."
                    )

    # Faculty workload checks
    faculty_by_id = {f.faculty_id: f for f in problem.faculty}
    faculty_total_hours: Dict[str, int] = defaultdict(int)
    
    for assignment in problem.faculty_courses:
        key = (assignment.section_id, assignment.course_id)
        req = req_map.get(key)
        course = course_defaults.get(assignment.course_id)
        block_size_eff = req.lab_block_size if req and req.lab_block_size else (course.lab_block_size if course else 2)
        total_hours = assignment.lecture_periods + assignment.tutorial_periods + assignment.lab_sessions * (block_size_eff or 2)
        faculty_total_hours[assignment.faculty_id] += total_hours
    
    overloaded_faculty = []
    for faculty_id, total_hours in faculty_total_hours.items():
        faculty = faculty_by_id.get(faculty_id)
        if faculty and total_hours > faculty.max_hours_per_week:
            excess = total_hours - faculty.max_hours_per_week
            overloaded_faculty.append((faculty_id, total_hours, faculty.max_hours_per_week, excess))
            report.add_warning(
                f"Faculty {faculty_id} is assigned {total_hours} hours/week, exceeding max limit of {faculty.max_hours_per_week} hours/week (excess: {excess}h). "
                f"Consider redistributing load or increasing faculty capacity."
            )
    
    # Add smart redistribution suggestions if faculty are overloaded
    if overloaded_faculty:
        try:
            from .smart_load_redistributor import suggest_lecture_lab_split
            suggestions = suggest_lecture_lab_split(problem)
            
            if suggestions:
                report.add_warning(
                    f"\n💡 SMART SUGGESTION: Found {len(suggestions)} lecture/lab split opportunities. "
                    f"Run: python -m src.smart_load_redistributor --inputs <dir> --apply"
                )
                for i, sug in enumerate(suggestions[:5], 1):  # Show first 5
                    report.add_warning(
                        f"  {i}. Move {sug.course_id} {sug.component} (Section {sug.section_id}): "
                        f"{sug.from_faculty} → {sug.to_faculty} ({sug.hours}h)"
                    )
                if len(suggestions) > 5:
                    report.add_warning(f"  ... and {len(suggestions) - 5} more. Run redistributor for full list.")
        except ImportError:
            pass  # Smart redistributor not available
    
    # Room feasibility checks (if rooms provided): warn when rooms are insufficient
    # Rooms are optional - sections can be scheduled without rooms if needed
    if problem.rooms:
        nonlab_rooms = [rm for rm in problem.rooms if not rm.is_lab]
        lab_rooms = [rm for rm in problem.rooms if rm.is_lab]
        sections_without_lecture_rooms = []
        sections_without_lab_rooms = []
        
        # Quick lookup per section for capacity-feasible rooms
        for section in problem.sections:
            # If any lectures required for this section across courses, check for suitable rooms
            # Only check courses that are actually assigned to this section
            section_courses = {course_id for (sec_id, course_id) in req_map.keys() if sec_id == section.section_id}
            needs_lecture = False
            needs_lab = False
            for course in problem.courses:
                # Skip courses not assigned to this section
                if course.course_id not in section_courses:
                    continue
                    
                r = req_map.get((section.section_id, course.course_id))
                if r is None:
                    weekly_lectures = course.lecture_periods_per_week
                    weekly_lab_sessions = course.lab_sessions_per_week if course.is_lab else 0
                else:
                    weekly_lectures = r.weekly_lectures
                    weekly_lab_sessions = r.weekly_lab_sessions
                needs_lecture = needs_lecture or (weekly_lectures > 0)
                needs_lab = needs_lab or (weekly_lab_sessions > 0)
            
            if needs_lecture:
                possible = any(rm.capacity >= section.num_students for rm in nonlab_rooms)
                if not possible:
                    sections_without_lecture_rooms.append(section.section_id)
            
            if needs_lab:
                possible = any(rm.capacity >= section.num_students for rm in lab_rooms)
                if not possible:
                    sections_without_lab_rooms.append(section.section_id)
        
        # Warn (not error) when rooms are insufficient - sections will be scheduled without rooms
        if sections_without_lecture_rooms:
            report.add_warning(
                f"{len(sections_without_lecture_rooms)} section(s) need lecture rooms but no suitable room available "
                f"(capacity >= section size). Sections: {', '.join(sections_without_lecture_rooms[:10])}"
                f"{'...' if len(sections_without_lecture_rooms) > 10 else ''}. "
                f"These sections will be scheduled without room assignments."
            )
        
        if sections_without_lab_rooms:
            report.add_warning(
                f"{len(sections_without_lab_rooms)} section(s) need lab rooms but no suitable room available "
                f"(capacity >= section size). Sections: {', '.join(sections_without_lab_rooms[:10])}"
                f"{'...' if len(sections_without_lab_rooms) > 10 else ''}. "
                f"These sections will be scheduled without room assignments."
            )
        
        # Warn if total rooms are less than sections
        total_rooms = len(problem.rooms)
        total_sections = len(problem.sections)
        if total_rooms < total_sections:
            report.add_warning(
                f"Only {total_rooms} room(s) available for {total_sections} section(s). "
                f"Some sections will be scheduled without room assignments. "
                f"Only feasible rooms (capacity >= section size) will be used."
            )

    return report


