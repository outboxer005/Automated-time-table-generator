#!/usr/bin/env python3
"""
LTP Validator - Ensures exact L, T, P allocation matching input requirements.
"""

from collections import defaultdict
from typing import Dict, List, Tuple

try:
    from .models import ProblemData
    from .timetable_solver import SolveResult
except ImportError:
    from models import ProblemData
    from timetable_solver import SolveResult


def validate_exact_ltp_output(result: SolveResult, problem: ProblemData) -> Dict[str, Dict[str, int]]:
    """
    Validate that the generated schedule exactly matches the L, T, P requirements.
    
    Returns:
        Dictionary with section_id -> course_id -> {"L": actual_L, "T": actual_T, "P": actual_P}
    """
    
    # Get expected requirements
    req_map = problem.section_course_requirements_map()
    
    # Count actual allocations from result
    actual_counts = defaultdict(lambda: defaultdict(lambda: {"L": 0, "T": 0, "P": 0}))
    
    for section_id, schedule in result.schedule_by_section.items():
        for timeslot_id, (course_id, faculty_id, room_id, kind) in schedule.items():
            if kind == "lecture":
                actual_counts[section_id][course_id]["L"] += 1
            elif kind == "tutorial":  
                actual_counts[section_id][course_id]["T"] += 1
            elif kind == "lab":
                actual_counts[section_id][course_id]["P"] += 1  # Count lab periods (not sessions)
    
    # Validation report
    validation_errors = []
    
    for (section_id, course_id), expected in req_map.items():
        actual = actual_counts[section_id][course_id]
        
        expected_L = expected.weekly_lectures
        expected_T = expected.weekly_tutorials  
        expected_P = expected.weekly_lab_sessions * 2  # Convert sessions to periods
        
        actual_L = actual["L"]
        actual_T = actual["T"]
        actual_P = actual["P"]
        
        # Check exact match
        if actual_L != expected_L:
            validation_errors.append(
                f"Section {section_id}, Course {course_id}: Expected {expected_L} lecture periods, got {actual_L}"
            )
        
        if actual_T != expected_T:
            validation_errors.append(
                f"Section {section_id}, Course {course_id}: Expected {expected_T} tutorial periods, got {actual_T}"
            )
            
        if actual_P != expected_P:
            validation_errors.append(
                f"Section {section_id}, Course {course_id}: Expected {expected_P} lab periods ({expected.weekly_lab_sessions} sessions × 2), got {actual_P}"
            )
    
    # Check total hours per section (based on actual LTP requirements)
    section_totals = defaultdict(int)
    section_expected = defaultdict(int)
    
    # Calculate actual totals
    for section_id in actual_counts:
        for course_id in actual_counts[section_id]:
            section_totals[section_id] += (
                actual_counts[section_id][course_id]["L"] + 
                actual_counts[section_id][course_id]["T"] + 
                actual_counts[section_id][course_id]["P"]
            )
    
    # Calculate expected totals from requirements
    for (section_id, course_id), expected in req_map.items():
        # Convert lab sessions back to periods: P = lab_sessions * 2
        lab_periods = expected.weekly_lab_sessions * 2  # Original P value
        expected_total = expected.weekly_lectures + expected.weekly_tutorials + lab_periods
        section_expected[section_id] += expected_total
    
    # Compare actual vs expected for each section
    for section_id in section_expected:
        expected_total = section_expected[section_id]
        actual_total = section_totals.get(section_id, 0)
        if actual_total != expected_total:
            validation_errors.append(f"Section {section_id}: Expected {expected_total} hours/week, got {actual_total}")
    
    if validation_errors:
        print("\n🚨 LTP VALIDATION ERRORS:")
        for error in validation_errors:
            print(f"   ❌ {error}")
        return None
    else:
        print("✅ LTP Validation PASSED: All sections have exactly the prescribed L, T, P allocation!")
        return dict(actual_counts)


def validate_lab_continuity(result: SolveResult, problem: ProblemData) -> List[str]:
    """
    Validate that lab sessions are scheduled as continuous 2-hour blocks.
    """
    errors = []
    req_map = problem.section_course_requirements_map()
    
    # Group timeslots by day for each section
    for section_id, schedule in result.schedule_by_section.items():
        lab_timeslots_by_day = defaultdict(list)
        
        for timeslot_id, (course_id, faculty_id, room_id, kind) in schedule.items():
            if kind == "lab":
                # Find the timeslot details
                timeslot = next(t for t in result.timeslots if t.timeslot_id == timeslot_id)
                lab_timeslots_by_day[(timeslot.day_index, course_id)].append(timeslot)
        
        # Check each lab course for continuity
        for (day_idx, course_id), lab_slots in lab_timeslots_by_day.items():
            # Sort by period index
            lab_slots.sort(key=lambda x: x.period_index)
            
            # Check if they form continuous 2-hour blocks
            i = 0
            while i < len(lab_slots):
                if i + 1 < len(lab_slots):
                    current_period = lab_slots[i].period_index
                    next_period = lab_slots[i + 1].period_index
                    
                    if next_period != current_period + 1:
                        errors.append(
                            f"Section {section_id}, Course {course_id}: "
                            f"Lab periods {current_period} and {next_period} are not continuous on day {day_idx}"
                        )
                    i += 2  # Skip the next slot as it's part of this 2-hour block
                else:
                    errors.append(
                        f"Section {section_id}, Course {course_id}: "
                        f"Incomplete lab block on day {day_idx} (odd number of lab periods)"
                    )
                    i += 1
    
    return errors
