from __future__ import annotations

import os
import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Callable

from ortools.sat.python import cp_model

try:
    from .feasibility import compute_valid_lab_starts
    from .models import ProblemData, Timeslot
except ImportError:
    from feasibility import compute_valid_lab_starts
    from models import ProblemData, Timeslot


@dataclass
class SolveResult:
    status: str
    schedule_by_section: Dict[str, Dict[int, Tuple[str, str, str, str]]]  # section_id -> timeslot_id -> (course_id, faculty_id, room_id, kind)
    schedule_by_faculty: Dict[str, Dict[int, Tuple[str, str, str, str]]]  # faculty_id -> timeslot_id -> (course_id, section_id, room_id, kind)
    timeslots: List[Timeslot]
    objective_value: Optional[int] = None
    available_rooms: Dict[int, List[str]] = None  # timeslot_id -> list of available room_ids
    available_faculty: Dict[int, List[str]] = None  # timeslot_id -> list of available faculty_ids


@dataclass(frozen=True)
class LectureAssignmentSpec:
    idx: int
    section_id: str
    course_id: str
    faculty_id: str
    periods: int


@dataclass(frozen=True)
class TutorialAssignmentSpec:
    idx: int
    section_id: str
    course_id: str
    faculty_id: str
    periods: int


@dataclass(frozen=True)
class LabAssignmentSpec:
    idx: int
    section_id: str
    course_id: str
    faculty_id: str
    sessions: int
    block_size: int


def _build_assignment_specs(problem: ProblemData) -> Tuple[List[LectureAssignmentSpec], List[TutorialAssignmentSpec], List[LabAssignmentSpec]]:
    req_map = problem.section_course_requirements_map()
    assignments_by_pair = problem.assignments_by_section_course()
    course_by_id = problem.course_by_id()

    lecture_specs: List[LectureAssignmentSpec] = []
    tutorial_specs: List[TutorialAssignmentSpec] = []
    lab_specs: List[LabAssignmentSpec] = []
    lec_idx = tut_idx = lab_idx = 0

    for key, req in req_map.items():
        section_id, course_id = key
        faculty_assignments = assignments_by_pair.get(key, [])
        if not faculty_assignments:
            raise ValueError(
                f"No faculty assignment found for Section {section_id}, Course {course_id}. "
                "Each section-course pair must have at least one faculty in the input."
            )

        def _extract(portions: List[Tuple[str, int]], total: int, component_name: str) -> List[Tuple[str, int]]:
            if total == 0:
                return []
            valid = [(fac_id, count) for fac_id, count in portions if count > 0]
            if not valid:
                # Fallback: assign entire load to the first faculty entry
                valid = [(faculty_assignments[0].faculty_id, total)]
            assigned = sum(count for _, count in valid)
            if assigned != total:
                raise ValueError(
                    f"{component_name} periods mismatch for Section {section_id}, Course {course_id}. "
                    f"Input assigns {assigned} but requirement is {total}."
                )
            return valid

        lecture_portions = _extract(
            [(fa.faculty_id, fa.lecture_periods) for fa in faculty_assignments],
            req.weekly_lectures,
            "Lecture",
        )
        for faculty_id, periods in lecture_portions:
            lecture_specs.append(
                LectureAssignmentSpec(
                    idx=lec_idx,
                    section_id=section_id,
                    course_id=course_id,
                    faculty_id=faculty_id,
                    periods=periods,
                )
            )
            lec_idx += 1

        tutorial_portions = _extract(
            [(fa.faculty_id, fa.tutorial_periods) for fa in faculty_assignments],
            req.weekly_tutorials,
            "Tutorial",
        )
        for faculty_id, periods in tutorial_portions:
            tutorial_specs.append(
                TutorialAssignmentSpec(
                    idx=tut_idx,
                    section_id=section_id,
                    course_id=course_id,
                    faculty_id=faculty_id,
                    periods=periods,
                )
            )
            tut_idx += 1

        course = course_by_id.get(course_id)
        lab_block_size = req.lab_block_size or (course.lab_block_size if course else 2)
        if req.weekly_lab_sessions > 0 and (not lab_block_size or lab_block_size <= 0):
            raise ValueError(
                f"Lab block size missing for Section {section_id}, Course {course_id}."
            )

        lab_portions = _extract(
            [(fa.faculty_id, fa.lab_sessions) for fa in faculty_assignments],
            req.weekly_lab_sessions,
            "Lab",
        )
        for faculty_id, sessions in lab_portions:
            lab_specs.append(
                LabAssignmentSpec(
                    idx=lab_idx,
                    section_id=section_id,
                    course_id=course_id,
                    faculty_id=faculty_id,
                    sessions=sessions,
                    block_size=lab_block_size,
                )
            )
            lab_idx += 1

    return lecture_specs, tutorial_specs, lab_specs


def _assign_home_rooms(sections, rooms):
    """Assign a dedicated home room to each section.

    Sections are sorted and assigned rooms in order:
      1. Non-lab (classroom) rooms first — those sections stay in their classroom
         for lectures/tutorials and travel to a lab only for lab sessions.
      2. Lab rooms for remaining sections — those sections stay in their lab room
         for BOTH lectures and lab sessions (no movement needed for labs).

    Returns:
        home_room_by_section : Dict[section_id, room_id]
        home_is_lab_by_section : Dict[section_id, bool]  True when home is a lab
    """
    non_lab = sorted([r for r in rooms if not r.is_lab], key=lambda r: r.room_id)
    lab_rooms = sorted([r for r in rooms if r.is_lab], key=lambda r: r.room_id)
    sorted_sections = sorted(sections, key=lambda s: s.section_id)

    home_room: Dict[str, str] = {}
    home_is_lab: Dict[str, bool] = {}
    nl_idx = 0
    l_idx = 0

    for s_obj in sorted_sections:
        s = s_obj.section_id
        # Skip rooms that have insufficient capacity
        while nl_idx < len(non_lab) and non_lab[nl_idx].capacity < s_obj.num_students:
            nl_idx += 1
        if nl_idx < len(non_lab):
            home_room[s] = non_lab[nl_idx].room_id
            home_is_lab[s] = False
            nl_idx += 1
            continue
        while l_idx < len(lab_rooms) and lab_rooms[l_idx].capacity < s_obj.num_students:
            l_idx += 1
        if l_idx < len(lab_rooms):
            home_room[s] = lab_rooms[l_idx].room_id
            home_is_lab[s] = True
            l_idx += 1
        # If no room found for a section, it simply won't appear in home_room dict
        # and will fall back to the flexible candidate-based assignment.

    return home_room, home_is_lab


def _identify_continuous_blocks(timeslots: List[Timeslot]) -> Dict[int, List[Tuple[int, List[int]]]]:
    """Identify continuous blocks of non-break periods separated by breaks, per day.
    Returns: day_index -> [(block_id, [timeslot_ids])]"""
    blocks_by_day: Dict[int, List[Tuple[int, List[int]]]] = defaultdict(list)
    by_day: Dict[int, List[Timeslot]] = defaultdict(list)
    for t in timeslots:
        by_day[t.day_index].append(t)
    
    block_counter = 0
    for day_idx, day_slots in by_day.items():
        day_slots = sorted(day_slots, key=lambda x: x.period_index)
        current_block = []
        for t in day_slots:
            if t.is_break:
                if current_block:
                    blocks_by_day[day_idx].append((block_counter, current_block))
                    block_counter += 1
                    current_block = []
            else:
                current_block.append(t.timeslot_id)
        if current_block:
            blocks_by_day[day_idx].append((block_counter, current_block))
            block_counter += 1
    return blocks_by_day


# Removed CPU optimization and adaptive time limit functions - using simple, straightforward settings


def solve(problem: ProblemData, time_limit_sec: int = 60, optimize_gaps: bool = False, 
          progress_callback: Optional[Callable[[str], None]] = None) -> SolveResult:
    model = cp_model.CpModel()

    # Build global timeslots (union of all section timeslots for result extraction)
    timeslots = problem.build_timeslots()
    T = [t.timeslot_id for t in timeslots]
    T_non_break = [t.timeslot_id for t in timeslots if not t.is_break]
    timeslot_by_id = {t.timeslot_id: t for t in timeslots}
    
    # Build section-specific timeslots if available
    section_timeslots: Dict[str, List[Timeslot]] = {}
    section_T_non_break: Dict[str, List[int]] = {}
    if problem.section_day_periods:
        for section_id in problem.section_ids():
            section_ts = problem.get_section_timeslots(section_id)
            section_timeslots[section_id] = section_ts
            # Map section timeslots to global timeslot IDs by matching day_index, period_index, is_break
            section_available = []
            for st in section_ts:
                if not st.is_break:
                    # Find matching global timeslot
                    for gt in timeslots:
                        if (gt.day_index == st.day_index and 
                            gt.period_index == st.period_index and 
                            gt.is_break == st.is_break):
                            section_available.append(gt.timeslot_id)
                            break
            section_T_non_break[section_id] = section_available
    else:
        # No section-specific timeslots, use global for all sections
        global_T_non_break = T_non_break
        for section_id in problem.section_ids():
            section_T_non_break[section_id] = global_T_non_break
    
    # Identify continuous blocks for room stickiness
    blocks_by_day = _identify_continuous_blocks(timeslots)
    all_blocks = [(day, blk_id, tids) for day, blks in blocks_by_day.items() for blk_id, tids in blks]

    section_ids = problem.section_ids()
    faculty_ids = problem.faculty_ids()
    course_ids = problem.course_ids()
    course_by_id = problem.course_by_id()
    req_map = problem.section_course_requirements_map()

    lecture_specs, tutorial_specs, lab_specs = _build_assignment_specs(problem)

    lecture_specs_by_section: Dict[str, List[LectureAssignmentSpec]] = defaultdict(list)
    lecture_specs_by_faculty: Dict[str, List[LectureAssignmentSpec]] = defaultdict(list)
    for lec in lecture_specs:
        lecture_specs_by_section[lec.section_id].append(lec)
        lecture_specs_by_faculty[lec.faculty_id].append(lec)

    tutorial_specs_by_section: Dict[str, List[TutorialAssignmentSpec]] = defaultdict(list)
    tutorial_specs_by_faculty: Dict[str, List[TutorialAssignmentSpec]] = defaultdict(list)
    for tut in tutorial_specs:
        tutorial_specs_by_section[tut.section_id].append(tut)
        tutorial_specs_by_faculty[tut.faculty_id].append(tut)

    lab_specs_by_section: Dict[str, List[LabAssignmentSpec]] = defaultdict(list)
    lab_specs_by_faculty: Dict[str, List[LabAssignmentSpec]] = defaultdict(list)
    for lab in lab_specs:
        lab_specs_by_section[lab.section_id].append(lab)
        lab_specs_by_faculty[lab.faculty_id].append(lab)

    lecture_spec_by_idx = {lec.idx: lec for lec in lecture_specs}
    tutorial_spec_by_idx = {tut.idx: tut for tut in tutorial_specs}
    lab_spec_by_idx = {lab.idx: lab for lab in lab_specs}

    # Variables
    X_lec: Dict[Tuple[str, str, int], cp_model.IntVar] = {}  # L: Lecture periods
    X_tut: Dict[Tuple[str, str, int], cp_model.IntVar] = {}  # T: Tutorial periods
    Y_lab_start: Dict[Tuple[str, str, int], cp_model.IntVar] = {}  # P: Lab sessions (2-hour blocks)

    # Rooms
    rooms = problem.rooms or []
    have_rooms = len(rooms) > 0
    candidate_rooms_by_section: Dict[str, List[str]] = {}
    candidate_lab_rooms_by_section: Dict[str, List[str]] = {}
    candidate_lecture_rooms_by_section: Dict[str, List[str]] = {}
    if have_rooms:
        room_by_id = {r.room_id: r for r in rooms}
        for s_obj in problem.sections:
            s = s_obj.section_id
            # Separate lab rooms and lecture rooms based on capacity
            lab_rooms = [r.room_id for r in rooms if r.is_lab and r.capacity >= s_obj.num_students]
            lecture_rooms = [r.room_id for r in rooms if not r.is_lab and r.capacity >= s_obj.num_students]
            
            candidate_lab_rooms_by_section[s] = lab_rooms
            candidate_lecture_rooms_by_section[s] = lecture_rooms
            # All rooms (for backward compatibility)
            candidate_rooms_by_section[s] = lab_rooms + lecture_rooms

    # ── Home Room Assignment ──────────────────────────────────────────────────
    # Each section is given a dedicated "home" room.
    # • Sections with a classroom home: lectures/tutorials held there; labs travel
    #   to any available lab room.
    # • Sections with a lab home: all sessions (lectures + labs) held in that room.
    home_room_by_section: Dict[str, str] = {}
    home_is_lab_by_section: Dict[str, bool] = {}
    if have_rooms:
        home_room_by_section, home_is_lab_by_section = _assign_home_rooms(problem.sections, rooms)
        if progress_callback:
            progress_callback(f"Home rooms assigned to {len(home_room_by_section)}/{len(problem.sections)} sections")
            for s_id, rm in sorted(home_room_by_section.items()):
                kind = "lab" if home_is_lab_by_section.get(s_id, False) else "classroom"
                progress_callback(f"  {s_id} → {rm} ({kind})")

    R_lec: Dict[Tuple[int, int, str], cp_model.IntVar] = {}  # (lec_idx, t, room_id) -> Room assignments for lectures
    R_tut: Dict[Tuple[int, int, str], cp_model.IntVar] = {}  # (tut_idx, t, room_id) -> Room assignments for tutorials
    R_lab_start: Dict[Tuple[int, int, str], cp_model.IntVar] = {}  # (lab_idx, start_t, room_id) -> Room assignments for labs
    
    # Block-level room assignment for stickiness removed to allow separate lecture/lab rooms
    valid_starts_cache: Dict[int, List[int]] = {}
    needed_block_sizes = sorted({lab.block_size for lab in lab_specs})
    for block_size in needed_block_sizes:
        starts_by_day = compute_valid_lab_starts(timeslots, block_size)
        valid_starts_cache[block_size] = [ts for v in starts_by_day.values() for ts in v]

    X_lec: Dict[Tuple[int, int], cp_model.IntVar] = {}
    for lec in lecture_specs:
        # Use section-specific timeslots if available
        available_timeslots = section_T_non_break.get(lec.section_id, T_non_break)
        for t in available_timeslots:
            X_lec[(lec.idx, t)] = model.NewBoolVar(f"lec_assign{lec.idx}_t{t}")
            if have_rooms:
                if lec.section_id in home_room_by_section:
                    # Lectures are always held in the section's dedicated home room.
                    room_candidates = [home_room_by_section[lec.section_id]]
                else:
                    course_obj = course_by_id.get(lec.course_id)
                    if course_obj and course_obj.is_lab:
                        room_candidates = candidate_rooms_by_section.get(lec.section_id, [])
                    else:
                        room_candidates = candidate_lecture_rooms_by_section.get(lec.section_id, [])
                if room_candidates:
                    for room_id in room_candidates:
                        R_lec[(lec.idx, t, room_id)] = model.NewBoolVar(f"rlec_assign{lec.idx}_t{t}_r{room_id}")

    # Separate tutorials: 2-period tutorials use start variables (like labs), 1-period use individual variables
    X_tut: Dict[Tuple[int, int], cp_model.IntVar] = {}  # For 1-period tutorials
    Y_tut_start: Dict[Tuple[int, int], cp_model.IntVar] = {}  # For 2-period tutorials (like labs)
    
    # Compute valid starts for 2-period tutorials (block_size = 2)
    tut_block_size = 2
    tut_starts_by_day = compute_valid_lab_starts(timeslots, tut_block_size)
    valid_tut_starts = [ts for v in tut_starts_by_day.values() for ts in v]
    
    for tut in tutorial_specs:
        if tut.periods == 2:
            # 2-period tutorials: use start variables (like labs) - ensures consecutive scheduling
            available_timeslots = section_T_non_break.get(tut.section_id, T_non_break)
            available_starts = [st for st in valid_tut_starts if st in available_timeslots or any(
                timeslot_by_id[st].day_index == timeslot_by_id[t].day_index and 
                timeslot_by_id[st].period_index == timeslot_by_id[t].period_index
                for t in available_timeslots
            )]
            for start_t in available_starts:
                Y_tut_start[(tut.idx, start_t)] = model.NewBoolVar(f"tut_start{tut.idx}_t{start_t}")
                if have_rooms:
                    if tut.section_id in home_room_by_section:
                        room_candidates = [home_room_by_section[tut.section_id]]
                    else:
                        room_candidates = candidate_lecture_rooms_by_section.get(tut.section_id, [])
                    if room_candidates:
                        for room_id in room_candidates:
                            R_tut[(tut.idx, start_t, room_id)] = model.NewBoolVar(f"rtut_start{tut.idx}_t{start_t}_r{room_id}")
        else:
            # 1-period tutorials: use individual period variables
            available_timeslots = section_T_non_break.get(tut.section_id, T_non_break)
            for t in available_timeslots:
                X_tut[(tut.idx, t)] = model.NewBoolVar(f"tut_assign{tut.idx}_t{t}")
                if have_rooms:
                    if tut.section_id in home_room_by_section:
                        room_candidates = [home_room_by_section[tut.section_id]]
                    else:
                        room_candidates = candidate_lecture_rooms_by_section.get(tut.section_id, [])
                    if room_candidates:
                        for room_id in room_candidates:
                            R_tut[(tut.idx, t, room_id)] = model.NewBoolVar(f"rtut_assign{tut.idx}_t{t}_r{room_id}")

    Y_lab_start: Dict[Tuple[int, int], cp_model.IntVar] = {}
    for lab in lab_specs:
        starts = valid_starts_cache.get(lab.block_size, [])
        # Filter starts to only include timeslots available for this section
        available_timeslots = section_T_non_break.get(lab.section_id, T_non_break)
        available_starts = [st for st in starts if st in available_timeslots or any(
            timeslot_by_id[st].day_index == timeslot_by_id[t].day_index and 
            timeslot_by_id[st].period_index == timeslot_by_id[t].period_index
            for t in available_timeslots
        )]
        for start_t in available_starts:
            Y_lab_start[(lab.idx, start_t)] = model.NewBoolVar(f"lab_assign{lab.idx}_t{start_t}")
            if have_rooms:
                if lab.section_id in home_room_by_section:
                    if home_is_lab_by_section.get(lab.section_id, False):
                        # Home is a lab: section stays in home room for lab sessions too.
                        lab_room_candidates = [home_room_by_section[lab.section_id]]
                    else:
                        # Home is a classroom: section travels to any available lab room.
                        lab_room_candidates = candidate_lab_rooms_by_section.get(lab.section_id, [])
                else:
                    lab_room_candidates = candidate_lab_rooms_by_section.get(lab.section_id, [])
                if lab_room_candidates:
                    for room_id in lab_room_candidates:
                        R_lab_start[(lab.idx, start_t, room_id)] = model.NewBoolVar(f"rlab_assign{lab.idx}_t{start_t}_r{room_id}")

    # Assignment-level requirements
    for lec in lecture_specs:
        available_timeslots = section_T_non_break.get(lec.section_id, T_non_break)
        lec_vars = [X_lec.get((lec.idx, t)) for t in available_timeslots if (lec.idx, t) in X_lec]
        model.Add(sum(lec_vars) == lec.periods)

    # Assignment-level requirements for tutorials
    two_period_tutorials_count = 0
    one_period_tutorials_count = 0
    
    for tut in tutorial_specs:
        if tut.periods == 2:
            # 2-period tutorials: use start variables (each start = 1 block of 2 consecutive periods)
            two_period_tutorials_count += 1
            available_timeslots = section_T_non_break.get(tut.section_id, T_non_break)
            available_starts = [st for st in valid_tut_starts if (tut.idx, st) in Y_tut_start and (
                st in available_timeslots or any(
                    timeslot_by_id[st].day_index == timeslot_by_id[t].day_index
                    for t in available_timeslots
                )
            )]
            tut_start_vars = [Y_tut_start[(tut.idx, start_t)] for start_t in available_starts]
            # Each start variable represents 1 block (2 periods), so sum should equal number of blocks needed
            # Since tutorial has 2 periods = 1 block, we need exactly 1 start
            model.Add(sum(tut_start_vars) == 1)
        else:
            # 1-period tutorials: use individual period variables
            one_period_tutorials_count += 1
            available_timeslots = section_T_non_break.get(tut.section_id, T_non_break)
            tut_vars = [X_tut.get((tut.idx, t)) for t in available_timeslots if (tut.idx, t) in X_tut]
            model.Add(sum(tut_vars) == tut.periods)
    
    if two_period_tutorials_count > 0 and progress_callback:
        progress_callback(f"Modeling {two_period_tutorials_count} tutorials with 2 periods as continuous blocks (like labs) - HARD CONSTRAINT")
    if one_period_tutorials_count > 0 and progress_callback:
        progress_callback(f"Modeling {one_period_tutorials_count} tutorials with 1 period as individual periods")
    
    # Constraint: UHV courses should only be in periods 1-6 (not period 7, 8, 9, etc.)
    # UHV can be in periods 1-6 only
    periods_1_to_6 = [t.timeslot_id for t in timeslots if 1 <= t.period_index <= 6 and not t.is_break]
    periods_7_and_above = [t.timeslot_id for t in timeslots if t.period_index >= 7 and not t.is_break]
    
    if periods_7_and_above:
        for lec in lecture_specs:
            if lec.course_id == "UHV":
                for t in periods_7_and_above:
                    var = X_lec.get((lec.idx, t))
                    if var is not None:
                        model.Add(var == 0)  # UHV cannot be in periods 7+
        
        for tut in tutorial_specs:
            if tut.course_id == "UHV":
                if tut.periods == 2:
                    # 2-period tutorial: forbid starts in periods 7+
                    for start_t in periods_7_and_above:
                        var = Y_tut_start.get((tut.idx, start_t))
                        if var is not None:
                            model.Add(var == 0)  # UHV tutorial cannot start in periods 7+
                    # Also check if tutorial starting in period 6 would extend to period 7+
                    for start_t in periods_1_to_6:
                        if (tut.idx, start_t) in Y_tut_start:
                            start_ts = timeslot_by_id[start_t]
                            # Check if tutorial block would extend beyond period 6
                            if start_ts.period_index + tut_block_size - 1 > 6:
                                var = Y_tut_start.get((tut.idx, start_t))
                                if var is not None:
                                    model.Add(var == 0)  # UHV tutorial cannot extend beyond period 6
                else:
                    # 1-period tutorial: forbid in periods 7+
                    for t in periods_7_and_above:
                        var = X_tut.get((tut.idx, t))
                        if var is not None:
                            model.Add(var == 0)  # UHV cannot be in periods 7+
        
        for lab in lab_specs:
            if lab.course_id == "UHV":
                # For labs, check if any part of the lab block would be in period 7+
                for start_t in periods_7_and_above:
                    var = Y_lab_start.get((lab.idx, start_t))
                    if var is not None:
                        model.Add(var == 0)  # UHV labs cannot start in periods 7+
                # Also check if lab starting in period 6 would extend to period 7+
                for start_t in periods_1_to_6:
                    if start_t in Y_lab_start:
                        start_ts = timeslot_by_id[start_t]
                        # Check if lab block would extend beyond period 6
                        if start_ts.period_index + lab.block_size - 1 > 6:
                            var = Y_lab_start.get((lab.idx, start_t))
                            if var is not None:
                                model.Add(var == 0)  # UHV lab cannot extend beyond period 6

    for lab in lab_specs:
        # Get available starts for this section
        starts = valid_starts_cache.get(lab.block_size, [])
        available_timeslots = section_T_non_break.get(lab.section_id, T_non_break)
        available_starts = [st for st in starts if (lab.idx, st) in Y_lab_start]
        lab_vars = [Y_lab_start[(lab.idx, start_t)] for start_t in available_starts]
        model.Add(sum(lab_vars) == lab.sessions)

    # Precompute coverage mapping for labs
    # Group timeslots by day for efficient lookup
    timeslots_by_day: Dict[int, List[Timeslot]] = defaultdict(list)
    for t in timeslots:
        timeslots_by_day[t.day_index].append(t)
    for day_idx in timeslots_by_day:
        timeslots_by_day[day_idx].sort(key=lambda x: x.period_index)
    
    cover_by_block_size: Dict[int, Dict[int, List[int]]] = {}
    for block_size, start_list in valid_starts_cache.items():
        cover_map: Dict[int, List[int]] = defaultdict(list)
        for start_t in start_list:
            start_ts = timeslot_by_id[start_t]
            day_slots = timeslots_by_day[start_ts.day_index]
            # Find the index of the start timeslot in the sorted day list
            start_idx = next(i for i, ts in enumerate(day_slots) if ts.timeslot_id == start_t)
            # Get the consecutive block_size timeslots starting from start_idx
            for k in range(block_size):
                if start_idx + k < len(day_slots):
                    tid = day_slots[start_idx + k].timeslot_id
                    cover_map[tid].append(start_t)
        cover_by_block_size[block_size] = cover_map

    # Create coverage map for 2-period tutorials (like labs)
    tut_cover_map: Dict[int, List[int]] = defaultdict(list)
    for start_t in valid_tut_starts:
        start_ts = timeslot_by_id[start_t]
        day_slots = timeslots_by_day[start_ts.day_index]
        start_idx = next(i for i, ts in enumerate(day_slots) if ts.timeslot_id == start_t)
        # Tutorial block covers 2 consecutive periods
        for k in range(tut_block_size):
            if start_idx + k < len(day_slots):
                tid = day_slots[start_idx + k].timeslot_id
                tut_cover_map[tid].append(start_t)

    # No overlaps per section per timeslot (L, T, P cannot overlap)
    for s in section_ids:
        section_lec = lecture_specs_by_section.get(s, [])
        section_tut = tutorial_specs_by_section.get(s, [])
        section_lab = lab_specs_by_section.get(s, [])
        # Use section-specific timeslots
        available_timeslots = section_T_non_break.get(s, T_non_break)
        for t in available_timeslots:
            lec_terms = [X_lec.get((lec.idx, t)) for lec in section_lec if (lec.idx, t) in X_lec]
            # Tutorial terms: 1-period tutorials (X_tut) and 2-period tutorials (Y_tut_start)
            tut_terms = [X_tut.get((tut.idx, t)) for tut in section_tut if tut.periods != 2 and (tut.idx, t) in X_tut]
            tut_start_terms: List[cp_model.IntVar] = []
            for tut in section_tut:
                if tut.periods == 2 and t in tut_cover_map:
                    for start_t in tut_cover_map[t]:
                        var = Y_tut_start.get((tut.idx, start_t))
                        if var is not None:
                            tut_start_terms.append(var)
            lab_terms: List[cp_model.IntVar] = []
            for lab in section_lab:
                cover_map = cover_by_block_size.get(lab.block_size, {})
                if t in cover_map:
                    for start_t in cover_map[t]:
                        var = Y_lab_start.get((lab.idx, start_t))
                        if var is not None:
                            lab_terms.append(var)
            if lec_terms or tut_terms or tut_start_terms or lab_terms:
                model.Add(sum(lec_terms + tut_terms + tut_start_terms + lab_terms) <= 1)

    # Daily limit per section-course: Maximum 2 periods (2 hours) per day for any subject
    # This applies to ALL types combined: lectures + tutorials + labs
    # - Each lecture period = 1 period
    # - Each tutorial period = 1 period  
    # - Each lab session = 2 periods (since labs are 2-hour continuous blocks)
    # Total: sum(lectures) + sum(tutorials) + 2 * sum(lab_sessions) <= 2 per day
    # Group timeslot IDs by day for section-course constraints
    timeslot_ids_by_day: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        if not t.is_break:
            timeslot_ids_by_day[t.day_index].append(t.timeslot_id)
    
    # For each section and each course, enforce daily limit of max 2 periods total
    for s in section_ids:
        section_lec = lecture_specs_by_section.get(s, [])
        section_tut = tutorial_specs_by_section.get(s, [])
        section_lab = lab_specs_by_section.get(s, [])
        
        # Group by course_id
        lec_by_course: Dict[str, List[LectureAssignmentSpec]] = defaultdict(list)
        tut_by_course: Dict[str, List[TutorialAssignmentSpec]] = defaultdict(list)
        lab_by_course: Dict[str, List[LabAssignmentSpec]] = defaultdict(list)
        
        for lec in section_lec:
            lec_by_course[lec.course_id].append(lec)
        for tut in section_tut:
            tut_by_course[tut.course_id].append(tut)
        for lab in section_lab:
            lab_by_course[lab.course_id].append(lab)
        
        # For each course in this section
        all_courses_in_section = set(lec_by_course.keys()) | set(tut_by_course.keys()) | set(lab_by_course.keys())
        
        for course_id in all_courses_in_section:
            # For each day
            for day_idx, day_timeslots in timeslot_ids_by_day.items():
                available_timeslots = section_T_non_break.get(s, T_non_break)
                day_available = [t for t in day_timeslots if t in available_timeslots]
                
                # Collect all lecture periods for this course on this day (each = 1 period)
                lec_vars: List[cp_model.IntVar] = []
                for lec in lec_by_course.get(course_id, []):
                    for t in day_available:
                        var = X_lec.get((lec.idx, t))
                        if var is not None:
                            lec_vars.append(var)
                
                # Collect all tutorial periods for this course on this day
                # 1-period tutorials: each = 1 period
                # 2-period tutorials: each start = 2 periods (like labs)
                tut_vars: List[cp_model.IntVar] = []
                for tut in tut_by_course.get(course_id, []):
                    if tut.periods == 2:
                        # 2-period tutorial: use start variables
                        for start_t in valid_tut_starts:
                            if (tut.idx, start_t) in Y_tut_start:
                                start_ts = timeslot_by_id[start_t]
                                if start_ts.day_index == day_idx:
                                    var = Y_tut_start.get((tut.idx, start_t))
                                    if var is not None:
                                        tut_vars.append(var)  # Each start = 2 periods
                    else:
                        # 1-period tutorial: use individual period variables
                        for t in day_available:
                            var = X_tut.get((tut.idx, t))
                            if var is not None:
                                tut_vars.append(var)  # Each = 1 period
                
                # Collect all lab sessions for this course on this day (each = 2 periods)
                lab_vars: List[cp_model.IntVar] = []
                for lab in lab_by_course.get(course_id, []):
                    starts = valid_starts_cache.get(lab.block_size, [])
                    available_starts = [st for st in starts if (lab.idx, st) in Y_lab_start]
                    
                    for start_t in available_starts:
                        start_ts = timeslot_by_id[start_t]
                        # If lab starts on this day, include it
                        if start_ts.day_index == day_idx:
                            var = Y_lab_start.get((lab.idx, start_t))
                            if var is not None:
                                lab_vars.append(var)
                
                # Calculate total periods: lectures + tutorials + (2 * lab_sessions)
                # Each lecture/tutorial period = 1, each lab session = 2 periods
                total_periods_terms: List[cp_model.IntVar] = []
                
                # Add lecture periods (weight = 1 each)
                total_periods_terms.extend(lec_vars)
                
                # Add tutorial periods
                # tut_vars already includes both 1-period (X_tut) and 2-period (Y_tut_start) tutorials
                # For 2-period tutorials, each Y_tut_start variable represents 2 periods, so we need to count it twice
                for tut in tut_by_course.get(course_id, []):
                    if tut.periods == 2:
                        # 2-period tutorial: count start variables, each = 2 periods
                        for start_t in valid_tut_starts:
                            if (tut.idx, start_t) in Y_tut_start:
                                start_ts = timeslot_by_id[start_t]
                                if start_ts.day_index == day_idx:
                                    var = Y_tut_start.get((tut.idx, start_t))
                                    if var is not None:
                                        total_periods_terms.append(var)  # Count twice for 2 periods
                                        total_periods_terms.append(var)
                    else:
                        # 1-period tutorial: count individual periods, each = 1 period
                        for t in day_available:
                            var = X_tut.get((tut.idx, t))
                            if var is not None:
                                total_periods_terms.append(var)
                
                # Add lab sessions (weight = 2 each, since each lab is 2 periods)
                # We need to add each lab_var twice to represent 2 periods
                for lab_var in lab_vars:
                    total_periods_terms.append(lab_var)
                    total_periods_terms.append(lab_var)  # Lab session = 2 periods
                
                # Constraint: Total periods per day <= 2
                # This ensures: lectures + tutorials + 2*lab_sessions <= 2
                if total_periods_terms:
                    model.Add(sum(total_periods_terms) <= 2)

    # Faculty clashes (L, T, P cannot overlap for same faculty)
    # Note: Faculty constraints use global timeslots since faculty can teach across sections
    for f in faculty_ids:
        faculty_lec = lecture_specs_by_faculty.get(f, [])
        faculty_tut = tutorial_specs_by_faculty.get(f, [])
        faculty_lab = lab_specs_by_faculty.get(f, [])
        for t in T_non_break:
            terms: List[cp_model.IntVar] = []
            terms.extend(X_lec.get((lec.idx, t)) for lec in faculty_lec if (lec.idx, t) in X_lec)
            # Tutorials: 1-period use X_tut, 2-period use Y_tut_start
            for tut in faculty_tut:
                if tut.periods == 2:
                    # 2-period tutorial: check if this timeslot is covered by a tutorial start
                    if t in tut_cover_map:
                        for start_t in tut_cover_map[t]:
                            var = Y_tut_start.get((tut.idx, start_t))
                            if var is not None:
                                terms.append(var)
                else:
                    # 1-period tutorial: use individual period variable
                    var = X_tut.get((tut.idx, t))
                    if var is not None:
                        terms.append(var)
            for lab in faculty_lab:
                cover_map = cover_by_block_size.get(lab.block_size, {})
                if t in cover_map:
                    for start_t in cover_map[t]:
                        var = Y_lab_start.get((lab.idx, start_t))
                        if var is not None:
                            terms.append(var)
            if terms:
                model.Add(sum(terms) <= 1)

    # IDP Period Preference Constraint: IDP must be scheduled only in periods 4, 5, 6, 8, 9 (HARD CONSTRAINT)
    IDP_PREFERRED_PERIODS = {4, 5, 6, 8, 9}
    IDP_COURSE_ID = "IDP"
    
    # Identify timeslots for preferred periods (4, 5, 6, 8, 9)
    IDP_allowed_timeslots = [
        t.timeslot_id for t in timeslots 
        if t.period_index in IDP_PREFERRED_PERIODS and not t.is_break
    ]
    IDP_forbidden_timeslots = [
        t.timeslot_id for t in timeslots 
        if t.period_index not in IDP_PREFERRED_PERIODS and not t.is_break
    ]
    
    if progress_callback:
        progress_callback(f"IDP period preference: Only periods {sorted(IDP_PREFERRED_PERIODS)} allowed (hard constraint)")
    
    # For each section that teaches IDP: HARD CONSTRAINT - IDP can only be scheduled in periods 4,5,6,8,9
    for s in section_ids:
        section_lec = lecture_specs_by_section.get(s, [])
        section_tut = tutorial_specs_by_section.get(s, [])
        section_lab = lab_specs_by_section.get(s, [])
        
        # Check if section teaches IDP
        has_idp = False
        
        # Check lectures
        for lec in section_lec:
            if lec.course_id == IDP_COURSE_ID:
                has_idp = True
                available_timeslots = section_T_non_break.get(s, T_non_break)
                # Forbid IDP lectures in non-preferred periods
                for t in IDP_forbidden_timeslots:
                    if t in available_timeslots:
                        var = X_lec.get((lec.idx, t))
                        if var is not None:
                            model.Add(var == 0)  # Force IDP to 0 in forbidden periods
        
        # Check tutorials
        for tut in section_tut:
            if tut.course_id == IDP_COURSE_ID:
                has_idp = True
                available_timeslots = section_T_non_break.get(s, T_non_break)
                if tut.periods == 2:
                    # 2-period tutorial: forbid starts in non-preferred periods
                    for start_t in valid_tut_starts:
                        if (tut.idx, start_t) in Y_tut_start:
                            start_ts = timeslot_by_id[start_t]
                            if start_ts.period_index not in IDP_PREFERRED_PERIODS:
                                var = Y_tut_start.get((tut.idx, start_t))
                                if var is not None:
                                    model.Add(var == 0)  # Force IDP tutorial to 0 if starts in forbidden period
                else:
                    # 1-period tutorial: forbid in non-preferred periods
                    for t in IDP_forbidden_timeslots:
                        if t in available_timeslots:
                            var = X_tut.get((tut.idx, t))
                            if var is not None:
                                model.Add(var == 0)  # Force IDP to 0 in forbidden periods
        
        # Check labs (labs must start in preferred periods)
        for lab in section_lab:
            if lab.course_id == IDP_COURSE_ID:
                has_idp = True
                starts = valid_starts_cache.get(lab.block_size, [])
                available_timeslots = section_T_non_break.get(s, T_non_break)
                available_starts = [st for st in starts if (lab.idx, st) in Y_lab_start and st in available_timeslots]
                # Forbid IDP labs starting in non-preferred periods
                for start_t in available_starts:
                    start_ts = timeslot_by_id[start_t]
                    if start_ts.period_index not in IDP_PREFERRED_PERIODS:
                        var = Y_lab_start.get((lab.idx, start_t))
                        if var is not None:
                            model.Add(var == 0)  # Force IDP lab to 0 if starts in forbidden period
        
        if has_idp and progress_callback:
            progress_callback(f"Section {s}: IDP constrained to periods {sorted(IDP_PREFERRED_PERIODS)} only")

    # First Period (P1) Constraints:
    # 1. Each faculty MUST get exactly as many first periods as the number of sections they teach (HARD CONSTRAINT)
    # 2. Prioritize assigning first periods to high weightage subjects (>= 4 periods/week) (SOFT PREFERENCE)
    # 3. Balance first periods across all faculty (SOFT PREFERENCE)
    
    # Initialize P1-related variables (accessible throughout)
    high_weightage_p1_preferences: List[cp_model.IntVar] = []
    faculty_p1_targets: Dict[str, int] = {}
    faculty_p1_vars: Dict[str, List[cp_model.IntVar]] = {}
    faculty_p1_counts: Dict[str, cp_model.IntVar] = {}
    
    # Identify all P1 timeslots (period_index == 1)
    P1_timeslots = [t.timeslot_id for t in timeslots if t.period_index == 1 and not t.is_break]
    
    if not P1_timeslots:
        # No P1 timeslots available, skip P1 constraints
        if progress_callback:
            progress_callback("Warning: No P1 timeslots found, skipping P1 constraints")
    else:
        # Use P1 courses from problem data if provided, otherwise use defaults
        if problem.p1_required_courses is not None:
            REQUIRED_P1_COURSES = set(problem.p1_required_courses)
            if progress_callback:
                progress_callback(f"Using P1 required courses from input file: {sorted(REQUIRED_P1_COURSES)}")
        else:
            # Default required P1 courses (backward compatibility)
            # CNS, PDC, SE must be first period for each section
            # Also support other common course names
            REQUIRED_P1_COURSES = {"CNS", "PDC", "SE", "OS", "DAA", "COA", "PS", "P&S"}
            if progress_callback:
                progress_callback(f"Using default P1 required courses: {sorted(REQUIRED_P1_COURSES)}")
                progress_callback(f"Note: CNS, PDC, SE are mandatory first period courses")
        
        if problem.p1_optional_courses is not None:
            OPTIONAL_P1_COURSES = set(problem.p1_optional_courses)
            if progress_callback:
                progress_callback(f"Using P1 optional courses from input file: {sorted(OPTIONAL_P1_COURSES)}")
        else:
            # Default optional P1 courses (backward compatibility)
            OPTIONAL_P1_COURSES = {"UHV", "FSD"}
            if progress_callback:
                progress_callback(f"Using default P1 optional courses: {sorted(OPTIONAL_P1_COURSES)}")
        
        # For each section: HARD CONSTRAINT - must get exactly one first period for each required course
        for s in section_ids:
            section_lec = lecture_specs_by_section.get(s, [])
            section_tut = tutorial_specs_by_section.get(s, [])
            section_lab = lab_specs_by_section.get(s, [])
            
            # Get required courses for this section
            section_required_courses = set()
            for lec in section_lec:
                if lec.course_id in REQUIRED_P1_COURSES:
                    section_required_courses.add(lec.course_id)
            for tut in section_tut:
                if tut.course_id in REQUIRED_P1_COURSES:
                    section_required_courses.add(tut.course_id)
            for lab in section_lab:
                if lab.course_id in REQUIRED_P1_COURSES:
                    section_required_courses.add(lab.course_id)
            
            # For each required course, ensure exactly one first period
            for required_course in section_required_courses:
                p1_terms_for_course: List[cp_model.IntVar] = []
                
                # Check lectures for this course
                for lec in section_lec:
                    if lec.course_id == required_course:
                        for t in P1_timeslots:
                            available_timeslots = section_T_non_break.get(s, T_non_break)
                            if t in available_timeslots:
                                var = X_lec.get((lec.idx, t))
                                if var is not None:
                                    p1_terms_for_course.append(var)
                
                # Check tutorials for this course
                for tut in section_tut:
                    if tut.course_id == required_course:
                        if tut.periods == 2:
                            # 2-period tutorial: check if starts in P1
                            for start_t in valid_tut_starts:
                                if (tut.idx, start_t) in Y_tut_start:
                                    start_ts = timeslot_by_id[start_t]
                                    if start_ts.period_index == 1:
                                        var = Y_tut_start.get((tut.idx, start_t))
                                        if var is not None:
                                            p1_terms_for_course.append(var)
                        else:
                            # 1-period tutorial: check if in P1
                            for t in P1_timeslots:
                                available_timeslots = section_T_non_break.get(s, T_non_break)
                                if t in available_timeslots:
                                    var = X_tut.get((tut.idx, t))
                                    if var is not None:
                                        p1_terms_for_course.append(var)
                
                # Check labs for this course (if lab starts in P1, it counts)
                for lab in section_lab:
                    if lab.course_id == required_course:
                        starts = valid_starts_cache.get(lab.block_size, [])
                        available_timeslots = section_T_non_break.get(s, T_non_break)
                        available_starts = [st for st in starts if (lab.idx, st) in Y_lab_start]
                        for start_t in available_starts:
                            start_ts = timeslot_by_id[start_t]
                            # Check if lab starts in period 1 (P1)
                            if start_ts.period_index == 1:
                                var = Y_lab_start.get((lab.idx, start_t))
                                if var is not None:
                                    p1_terms_for_course.append(var)
                
                # HARD CONSTRAINT: Each required course must have exactly one first period
                if p1_terms_for_course:
                    model.Add(sum(p1_terms_for_course) == 1)
        
        # High weightage courses for P1 preferences (includes required + optional)
        high_weightage_courses: set[str] = set(REQUIRED_P1_COURSES)
        high_weightage_courses.update(OPTIONAL_P1_COURSES)
        
        # P1 Priority Order: SE > PDC > CNS (as hard as possible)
        # Create priority weights for P1 courses (higher weight = higher priority)
        P1_PRIORITY_ORDER = ["SE", "PDC", "CNS"]  # SE has highest priority, then PDC, then CNS
        p1_priority_weights: Dict[str, int] = {}
        max_priority = len(P1_PRIORITY_ORDER) * 10  # High multiplier for priority
        for idx, course_id in enumerate(P1_PRIORITY_ORDER):
            # Higher index = lower priority, so we reverse: SE gets highest weight
            p1_priority_weights[course_id] = max_priority - (idx * 10)
        
        if progress_callback:
            progress_callback(f"Required P1 courses (one per section): {sorted(REQUIRED_P1_COURSES)}")
            progress_callback(f"Optional P1 courses: {sorted(OPTIONAL_P1_COURSES)}")
            progress_callback(f"P1 Priority Order (as hard as possible): SE > PDC > CNS")
        
        # Count unique sections per faculty
        sections_per_faculty: Dict[str, int] = {}
        for f in faculty_ids:
            faculty_sections = set()
            for lec in lecture_specs_by_faculty.get(f, []):
                faculty_sections.add(lec.section_id)
            for tut in tutorial_specs_by_faculty.get(f, []):
                faculty_sections.add(tut.section_id)
            for lab in lab_specs_by_faculty.get(f, []):
                faculty_sections.add(lab.section_id)
            sections_per_faculty[f] = len(faculty_sections)
        
        # For each faculty: HARD CONSTRAINT - must get exactly as many first periods as sections they teach
        for f in faculty_ids:
            num_sections = sections_per_faculty.get(f, 0)
            if num_sections == 0:
                continue
            
            faculty_p1_targets[f] = num_sections
            p1_terms: List[cp_model.IntVar] = []
            
            # Collect all P1 variables for this faculty
            # UHV and FSD are optional for P1, but can be included
            for lec in lecture_specs_by_faculty.get(f, []):
                for t in P1_timeslots:
                    var = X_lec.get((lec.idx, t))
                    if var is not None:
                        p1_terms.append(var)
                        # If this is a high weightage course (required or optional), add to preferences
                        if lec.course_id in high_weightage_courses:
                            # Add with priority weight: SE > PDC > CNS
                            priority_weight = p1_priority_weights.get(lec.course_id, 1)
                            for _ in range(priority_weight):
                                high_weightage_p1_preferences.append(var)
            
            for tut in tutorial_specs_by_faculty.get(f, []):
                if tut.periods == 2:
                    # 2-period tutorial: check if starts in P1
                    for start_t in P1_timeslots:
                        var = Y_tut_start.get((tut.idx, start_t))
                        if var is not None:
                            p1_terms.append(var)
                            if tut.course_id in high_weightage_courses:
                                priority_weight = p1_priority_weights.get(tut.course_id, 1)
                                for _ in range(priority_weight):
                                    high_weightage_p1_preferences.append(var)
                else:
                    # 1-period tutorial: check if in P1
                    for t in P1_timeslots:
                        var = X_tut.get((tut.idx, t))
                        if var is not None:
                            p1_terms.append(var)
                            if tut.course_id in high_weightage_courses:
                                priority_weight = p1_priority_weights.get(tut.course_id, 1)
                                for _ in range(priority_weight):
                                    high_weightage_p1_preferences.append(var)
            
            for lab in lab_specs_by_faculty.get(f, []):
                lab_course = lab_spec_by_idx[lab.idx].course_id
                for start_t in P1_timeslots:
                    var = Y_lab_start.get((lab.idx, start_t))
                    if var is not None:
                        p1_terms.append(var)
                        # If this is a high weightage course (required or optional), add to preferences
                        if lab_course in high_weightage_courses:
                            # Add with priority weight: SE > PDC > CNS
                            priority_weight = p1_priority_weights.get(lab_course, 1)
                            for _ in range(priority_weight):
                                high_weightage_p1_preferences.append(var)
            
            if p1_terms:
                faculty_p1_vars[f] = p1_terms
                # SOFT CONSTRAINT: Try to get exactly num_sections first periods (not required)
                # We'll add this to objective to strongly encourage it
                p1_count_var = model.NewIntVar(0, len(p1_terms), f"p1_count_{f}")
                model.Add(p1_count_var == sum(p1_terms))
                faculty_p1_counts[f] = p1_count_var
    
    # Faculty daily workload constraint: max 4 hours per day
    # Reuse timeslot_ids_by_day already defined above for section-course constraints
    for f in faculty_ids:
        faculty_lec = lecture_specs_by_faculty.get(f, [])
        faculty_tut = tutorial_specs_by_faculty.get(f, [])
        faculty_lab = lab_specs_by_faculty.get(f, [])
        for day_idx, day_timeslots in timeslot_ids_by_day.items():
            day_terms: List[cp_model.IntVar] = []
            for lec in faculty_lec:
                for t in day_timeslots:
                    var = X_lec.get((lec.idx, t))
                    if var is not None:
                        day_terms.append(var)
            for tut in faculty_tut:
                if tut.periods == 2:
                    # 2-period tutorial: check if covers any period in this day
                    for t in day_timeslots:
                        if t in tut_cover_map:
                            for start_t in tut_cover_map[t]:
                                var = Y_tut_start.get((tut.idx, start_t))
                                if var is not None and var not in day_terms:
                                    day_terms.append(var)
                else:
                    # 1-period tutorial
                    for t in day_timeslots:
                        var = X_tut.get((tut.idx, t))
                        if var is not None:
                            day_terms.append(var)
            for lab in faculty_lab:
                cover_map = cover_by_block_size.get(lab.block_size, {})
                for t in day_timeslots:
                    if t in cover_map:
                        for start_t in cover_map[t]:
                            var = Y_lab_start.get((lab.idx, start_t))
                            if var is not None:
                                day_terms.append(var)
            if day_terms:
                model.Add(sum(day_terms) <= 4)
    
    # Faculty consecutive classes constraint: max 2 consecutive classes, with mandatory free period after
    # Rule 1: Max 2 consecutive classes (no 3+ consecutive classes)
    # Rule 2: After any lecture/tutorial OR after a lab session, the next period must be free
    for f in faculty_ids:
        faculty_lec = lecture_specs_by_faculty.get(f, [])
        faculty_tut = tutorial_specs_by_faculty.get(f, [])
        faculty_lab = lab_specs_by_faculty.get(f, [])
        for day_idx, day_timeslots in timeslot_ids_by_day.items():
            sorted_day_timeslots = sorted(day_timeslots, key=lambda tid: timeslot_by_id[tid].period_index)
            
            # Rule 1: Max 2 consecutive classes (check all windows of 3 consecutive periods)
            for i in range(len(sorted_day_timeslots) - 2):
                window = sorted_day_timeslots[i : i + 3]
                periods = [timeslot_by_id[tid].period_index for tid in window]
                # Verify these are truly consecutive periods (no breaks in between)
                if periods[1] == periods[0] + 1 and periods[2] == periods[1] + 1:
                    window_terms: List[cp_model.IntVar] = []
                    # Count lectures in this 3-period window
                    for lec in faculty_lec:
                        for t in window:
                            var = X_lec.get((lec.idx, t))
                            if var is not None:
                                window_terms.append(var)
                    # Count tutorials in this 3-period window
                    for tut in faculty_tut:
                        if tut.periods == 2:
                            # 2-period tutorial: check if covers any period in this window
                            for t in window:
                                if t in tut_cover_map:
                                    for start_t in tut_cover_map[t]:
                                        var = Y_tut_start.get((tut.idx, start_t))
                                        if var is not None and var not in window_terms:
                                            window_terms.append(var)
                        else:
                            # 1-period tutorial
                            for t in window:
                                var = X_tut.get((tut.idx, t))
                                if var is not None:
                                    window_terms.append(var)
                    # Count labs in this 3-period window
                    for lab in faculty_lab:
                        cover_map = cover_by_block_size.get(lab.block_size, {})
                        for t in window:
                            if t in cover_map:
                                for start_t in cover_map[t]:
                                    var = Y_lab_start.get((lab.idx, start_t))
                                    if var is not None and var not in window_terms:
                                        window_terms.append(var)
                    # Constraint: In any 3 consecutive periods, at most 2 classes can be scheduled
                    if window_terms:
                        model.Add(sum(window_terms) <= 2)
            
            # Rule 2: After any lecture/tutorial OR after a lab session, next period must be free
            # For each period, check if faculty teaches there, then next period must be free
            for i in range(len(sorted_day_timeslots) - 1):
                current_t = sorted_day_timeslots[i]
                next_t = sorted_day_timeslots[i + 1]
                current_period = timeslot_by_id[current_t].period_index
                next_period = timeslot_by_id[next_t].period_index
                
                # Only check if periods are truly consecutive (no break in between)
                if next_period == current_period + 1:
                    # Collect activities at next period (these must be 0 if current period has teaching)
                    activities_at_next: List[cp_model.IntVar] = []
                    
                    for lec in faculty_lec:
                        var = X_lec.get((lec.idx, next_t))
                        if var is not None:
                            activities_at_next.append(var)
                    
                    for tut in faculty_tut:
                        if tut.periods == 2:
                            # 2-period tutorial: check if covers next period
                            if next_t in tut_cover_map:
                                for start_t in tut_cover_map[next_t]:
                                    var = Y_tut_start.get((tut.idx, start_t))
                                    if var is not None and var not in activities_at_next:
                                        activities_at_next.append(var)
                        else:
                            # 1-period tutorial
                            var = X_tut.get((tut.idx, next_t))
                            if var is not None:
                                activities_at_next.append(var)
                    
                    for lab in faculty_lab:
                        cover_map = cover_by_block_size.get(lab.block_size, {})
                        if next_t in cover_map:
                            for start_t in cover_map[next_t]:
                                var = Y_lab_start.get((lab.idx, start_t))
                                if var is not None and var not in activities_at_next:
                                    activities_at_next.append(var)
                    
                    if activities_at_next:
                        M = len(activities_at_next)
                        
                        # Case 1: If faculty has lecture/tutorial at current period, next must be free
                        for lec in faculty_lec:
                            var = X_lec.get((lec.idx, current_t))
                            if var is not None:
                                # If lecture at current, then sum(activities_at_next) = 0
                                model.Add(sum(activities_at_next) <= M * (1 - var))
                        
                        for tut in faculty_tut:
                            if tut.periods == 2:
                                # 2-period tutorial: check if covers current period
                                if current_t in tut_cover_map:
                                    for start_t in tut_cover_map[current_t]:
                                        var = Y_tut_start.get((tut.idx, start_t))
                                        if var is not None:
                                            # Check if current_t is the last period of this tutorial block
                                            start_ts = timeslot_by_id[start_t]
                                            tut_end_period = start_ts.period_index + tut_block_size - 1
                                            if current_period == tut_end_period:
                                                # If tutorial ends at current period, next must be free
                                                model.Add(sum(activities_at_next) <= M * (1 - var))
                            else:
                                # 1-period tutorial
                                var = X_tut.get((tut.idx, current_t))
                                if var is not None:
                                    # If tutorial at current, then sum(activities_at_next) = 0
                                    model.Add(sum(activities_at_next) <= M * (1 - var))
                        
                        # Case 2: If faculty has lab ending at current period, next must be free
                        # A lab starting at period P covers P, P+1, ..., P+block_size-1
                        # If lab ends at current period, it started at current_period - block_size + 1
                        for lab in faculty_lab:
                            block_size = lab.block_size
                            cover_map = cover_by_block_size.get(block_size, {})
                            
                            # Check if current_t is covered by a lab (meaning current_t is part of a lab)
                            if current_t in cover_map:
                                # For each lab that covers current_t, check if current_t is the last period
                                for lab_start_t in cover_map[current_t]:
                                    lab_start_ts = timeslot_by_id[lab_start_t]
                                    # Lab starting at lab_start_t covers: lab_start_ts.period_index to lab_start_ts.period_index + block_size - 1
                                    lab_end_period = lab_start_ts.period_index + block_size - 1
                                    
                                    # If current period is the end of this lab, next period must be free
                                    if current_period == lab_end_period:
                                        var = Y_lab_start.get((lab.idx, lab_start_t))
                                        if var is not None:
                                            # If lab ends at current period, next period must be free
                                            model.Add(sum(activities_at_next) <= M * (1 - var))

    # Room occupancy constraints
    if have_rooms:

        # L: Lectures — sessions with a home room MUST use it (hard); others soft
        for (lec_idx, t), x in X_lec.items():
            lec_spec = lecture_spec_by_idx[lec_idx]
            if lec_spec.section_id in home_room_by_section:
                candidates = [home_room_by_section[lec_spec.section_id]]
            else:
                course_obj = course_by_id.get(lec_spec.course_id)
                if course_obj and course_obj.is_lab:
                    candidates = candidate_rooms_by_section.get(lec_spec.section_id, [])
                else:
                    candidates = candidate_lecture_rooms_by_section.get(lec_spec.section_id, [])

            if candidates:
                room_vars = [R_lec[(lec_idx, t, r_id)] for r_id in candidates if (lec_idx, t, r_id) in R_lec]
                if room_vars:
                    if lec_spec.section_id in home_room_by_section:
                        # Hard: must be in home room when scheduled
                        model.Add(sum(room_vars) == x)
                    else:
                        # Soft fallback for sections without a home room
                        model.Add(sum(room_vars) <= x)

        # Room constraints for 1-period tutorials
        for (tut_idx, t), x in X_tut.items():
            tut_spec = tutorial_spec_by_idx[tut_idx]
            if tut_spec.section_id in home_room_by_section:
                candidates = [home_room_by_section[tut_spec.section_id]]
            else:
                candidates = candidate_lecture_rooms_by_section.get(tut_spec.section_id, [])
            if candidates:
                room_vars = [R_tut[(tut_idx, t, r_id)] for r_id in candidates if (tut_idx, t, r_id) in R_tut]
                if room_vars:
                    if tut_spec.section_id in home_room_by_section:
                        model.Add(sum(room_vars) == x)
                    else:
                        model.Add(sum(room_vars) <= x)

        # Room constraints for 2-period tutorials (like labs)
        for (tut_idx, start_t), y in Y_tut_start.items():
            tut_spec = tutorial_spec_by_idx[tut_idx]
            if tut_spec.section_id in home_room_by_section:
                candidates = [home_room_by_section[tut_spec.section_id]]
            else:
                candidates = candidate_lecture_rooms_by_section.get(tut_spec.section_id, [])
            if candidates:
                room_vars = [R_tut[(tut_idx, start_t, r_id)] for r_id in candidates if (tut_idx, start_t, r_id) in R_tut]
                if room_vars:
                    if tut_spec.section_id in home_room_by_section:
                        model.Add(sum(room_vars) == y)
                    else:
                        model.Add(sum(room_vars) <= y)

        for (lab_idx, start_t), y in Y_lab_start.items():
            lab_spec = lab_spec_by_idx[lab_idx]
            if lab_spec.section_id in home_room_by_section:
                if home_is_lab_by_section.get(lab_spec.section_id, False):
                    # Home is a lab: lab sessions must be in home room (hard)
                    candidates = [home_room_by_section[lab_spec.section_id]]
                else:
                    # Home is a classroom: use any available lab room (soft)
                    candidates = candidate_lab_rooms_by_section.get(lab_spec.section_id, [])
            else:
                candidates = candidate_lab_rooms_by_section.get(lab_spec.section_id, [])
            if candidates:
                room_vars = [R_lab_start[(lab_idx, start_t, r_id)] for r_id in candidates if (lab_idx, start_t, r_id) in R_lab_start]
                if room_vars:
                    # Hard constraint when home is a lab (section stays in home lab).
                    # Soft constraint when section must travel to a lab room.
                    if (lab_spec.section_id in home_room_by_section
                            and home_is_lab_by_section.get(lab_spec.section_id, False)):
                        model.Add(sum(room_vars) == y)
                    else:
                        model.Add(sum(room_vars) <= y)
        for r in rooms:
            r_id = r.room_id
            for t in T_non_break:
                occ_terms: List[cp_model.IntVar] = []
                for (lec_idx, tt), _ in list(X_lec.items()):
                    if tt != t:
                        continue
                    if (lec_idx, t, r_id) in R_lec:
                        occ_terms.append(R_lec[(lec_idx, t, r_id)])
                # 1-period tutorials
                for (tut_idx, tt), _ in list(X_tut.items()):
                    if tt != t:
                        continue
                    if (tut_idx, t, r_id) in R_tut:
                        occ_terms.append(R_tut[(tut_idx, t, r_id)])
                # 2-period tutorials (check if this timeslot is covered by a tutorial start)
                if t in tut_cover_map:
                    for start_t in tut_cover_map[t]:
                        for (tut_idx, st), _ in list(Y_tut_start.items()):
                            if st != start_t:
                                continue
                            if (tut_idx, start_t, r_id) in R_tut:
                                occ_terms.append(R_tut[(tut_idx, start_t, r_id)])
                for (lab_idx, start_t), _ in Y_lab_start.items():
                    lab_spec = lab_spec_by_idx[lab_idx]
                    block_size = lab_spec.block_size
                    if block_size and t in cover_by_block_size.get(block_size, {}):
                        if start_t in cover_by_block_size[block_size][t]:
                            if (lab_idx, start_t, r_id) in R_lab_start:
                                occ_terms.append(R_lab_start[(lab_idx, start_t, r_id)])
                if occ_terms:
                    model.Add(sum(occ_terms) <= 1)

    # Build objective function
    objective_terms: List[cp_model.IntVar] = []
    
    # Priority 1: Try EXTREMELY HARD to get each faculty exactly num_sections first periods
    # This is the highest priority - try as hard as possible to make it happen
    if faculty_p1_targets and faculty_p1_counts:
        for f, target in faculty_p1_targets.items():
            if f in faculty_p1_counts:
                p1_count_var = faculty_p1_counts[f]
                # Create deviation variable: |p1_count - target|
                max_deviation = max(target, len(faculty_p1_vars.get(f, [])))
                deviation = model.NewIntVar(0, max_deviation, f"p1_dev_{f}")
                model.Add(deviation >= p1_count_var - target)
                model.Add(deviation >= target - p1_count_var)
                
                # Try EXTREMELY HARD: Weight 25x to maximize first period assignments
                for _ in range(25):
                    objective_terms.append(deviation)
                
                # Also directly encourage P1 assignments for this faculty (weight: 5x)
                if f in faculty_p1_vars:
                    for _ in range(5):
                        objective_terms.extend(faculty_p1_vars[f])
    
    # Priority 2: Prioritize assigning P1 periods to high weightage subjects (COA, DAA, FSD, OS, P&S)
    # This ensures important courses get first period slots when possible
    if high_weightage_p1_preferences:
        # Weight: 15x to strongly prioritize high weightage courses
        for _ in range(15):
            objective_terms.extend(high_weightage_p1_preferences)
    
    # Priority 3: Optional minimize gaps
    if optimize_gaps:
        Occ: Dict[Tuple[str, int], cp_model.IntVar] = {}
        for s in section_ids:
            section_lec = lecture_specs_by_section.get(s, [])
            section_tut = tutorial_specs_by_section.get(s, [])
            section_lab = lab_specs_by_section.get(s, [])
            # Use section-specific timeslots
            available_timeslots = section_T_non_break.get(s, T_non_break)
            for t in available_timeslots:
                occ = model.NewBoolVar(f"occ_s{s}_t{t}")
                Occ[(s, t)] = occ
                terms: List[cp_model.IntVar] = []
                terms.extend([X_lec.get((lec.idx, t)) for lec in section_lec if (lec.idx, t) in X_lec])
                # Tutorials: 1-period use X_tut, 2-period use Y_tut_start
                for tut in section_tut:
                    if tut.periods == 2:
                        # 2-period tutorial: check if this timeslot is covered by a tutorial start
                        if t in tut_cover_map:
                            for start_t in tut_cover_map[t]:
                                var = Y_tut_start.get((tut.idx, start_t))
                                if var is not None:
                                    terms.append(var)
                    else:
                        # 1-period tutorial
                        var = X_tut.get((tut.idx, t))
                        if var is not None:
                            terms.append(var)
                for lab in section_lab:
                    cover_map = cover_by_block_size.get(lab.block_size, {})
                    if t in cover_map:
                        for start_t in cover_map[t]:
                            var = Y_lab_start.get((lab.idx, start_t))
                            if var is not None:
                                terms.append(var)
                if terms:
                    for v in terms:
                        model.Add(v <= occ)
                    model.Add(sum(terms) >= occ)
                else:
                    model.Add(occ == 0)
        times_by_day: Dict[int, List[int]] = defaultdict(list)
        for t in timeslots:
            if not t.is_break:
                times_by_day[t.day_index].append(t.timeslot_id)
        for day_idx, ordered in times_by_day.items():
            ordered.sort(key=lambda tid: timeslot_by_id[tid].period_index)
            for s in section_ids:
                for i in range(1, len(ordered) - 1):
                    prev_t = ordered[i - 1]
                    mid_t = ordered[i]
                    next_t = ordered[i + 1]
                    g = model.NewBoolVar(f"gap_s{s}_d{day_idx}_i{i}")
                    model.Add(Occ[(s, prev_t)] + Occ[(s, next_t)] - 1 <= g)
                    model.Add(Occ[(s, mid_t)] == 0).OnlyEnforceIf(g)
                    objective_terms.append(g)
    
    # Priority 4: Distribute classes across days (one period per day per subject when possible)
    # This encourages avoiding repeating periods on the same day
    # For each section-course pair, maximize the number of days with at least one class
    distribution_objectives: List[cp_model.IntVar] = []
    
    # Group timeslot IDs by day for distribution checking
    timeslot_ids_by_day_for_dist: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        if not t.is_break:
            timeslot_ids_by_day_for_dist[t.day_index].append(t.timeslot_id)
    
    # For each section and each course, encourage distribution across days
    for s in section_ids:
        section_lec = lecture_specs_by_section.get(s, [])
        section_tut = tutorial_specs_by_section.get(s, [])
        section_lab = lab_specs_by_section.get(s, [])
        
        # Group by course_id
        lec_by_course: Dict[str, List[LectureAssignmentSpec]] = defaultdict(list)
        tut_by_course: Dict[str, List[TutorialAssignmentSpec]] = defaultdict(list)
        lab_by_course: Dict[str, List[LabAssignmentSpec]] = defaultdict(list)
        
        for lec in section_lec:
            lec_by_course[lec.course_id].append(lec)
        for tut in section_tut:
            tut_by_course[tut.course_id].append(tut)
        for lab in section_lab:
            lab_by_course[lab.course_id].append(lab)
        
        all_courses_in_section = set(lec_by_course.keys()) | set(tut_by_course.keys()) | set(lab_by_course.keys())
        
        for course_id in all_courses_in_section:
            # For each day, create indicator: has_class_on_day = 1 if any class scheduled on this day
            day_indicators: List[cp_model.IntVar] = []
            available_timeslots = section_T_non_break.get(s, T_non_break)
            
            for day_idx, day_timeslots in timeslot_ids_by_day_for_dist.items():
                day_available = [t for t in day_timeslots if t in available_timeslots]
                has_class = model.NewBoolVar(f"has_class_s{s}_c{course_id}_d{day_idx}")
                day_indicators.append(has_class)
                
                # Collect all class variables for this course on this day
                day_class_vars: List[cp_model.IntVar] = []
                
                # Lectures on this day
                for lec in lec_by_course.get(course_id, []):
                    for t in day_available:
                        var = X_lec.get((lec.idx, t))
                        if var is not None:
                            day_class_vars.append(var)
                
                # Tutorials on this day
                for tut in tut_by_course.get(course_id, []):
                    if tut.periods == 2:
                        # 2-period tutorial: check if starts on this day
                        for start_t in valid_tut_starts:
                            if (tut.idx, start_t) in Y_tut_start:
                                start_ts = timeslot_by_id[start_t]
                                if start_ts.day_index == day_idx:
                                    var = Y_tut_start.get((tut.idx, start_t))
                                    if var is not None:
                                        day_class_vars.append(var)
                    else:
                        # 1-period tutorial
                        for t in day_available:
                            var = X_tut.get((tut.idx, t))
                            if var is not None:
                                day_class_vars.append(var)
                
                # Labs on this day (count if lab starts on this day)
                for lab in lab_by_course.get(course_id, []):
                    starts = valid_starts_cache.get(lab.block_size, [])
                    available_starts = [st for st in starts if (lab.idx, st) in Y_lab_start]
                    for start_t in available_starts:
                        start_ts = timeslot_by_id[start_t]
                        if start_ts.day_index == day_idx:
                            var = Y_lab_start.get((lab.idx, start_t))
                            if var is not None:
                                day_class_vars.append(var)
                
                # Link indicator: has_class = 1 if any class scheduled on this day
                if day_class_vars:
                    # If any class scheduled, has_class must be 1
                    for var in day_class_vars:
                        model.Add(has_class >= var)
                    # If has_class = 1, at least one class must be scheduled
                    model.Add(sum(day_class_vars) >= has_class)
                else:
                    # No classes possible on this day, has_class must be 0
                    model.Add(has_class == 0)
            
            # Objective: Maximize number of days with classes (encourage distribution)
            # We want to maximize sum(day_indicators), so we minimize (max_days - sum(day_indicators))
            max_days = len(day_indicators)
            if max_days > 0 and day_indicators:
                # Count of days with classes
                days_with_classes = model.NewIntVar(0, max_days, f"days_with_classes_s{s}_c{course_id}")
                model.Add(days_with_classes == sum(day_indicators))
                
                # Calculate total periods for this course
                total_lec_periods = sum(lec.periods for lec in lec_by_course.get(course_id, []))
                total_tut_periods = sum(tut.periods for tut in tut_by_course.get(course_id, []))
                total_lab_sessions = sum(lab.sessions for lab in lab_by_course.get(course_id, []))
                total_periods = total_lec_periods + total_tut_periods + (total_lab_sessions * 2)
                
                if total_periods > 0:
                    # Ideal: distribute across as many days as possible (up to total_periods or max_days)
                    ideal_days = min(total_periods, max_days)
                    if ideal_days > 0:
                        # Penalty: minimize (ideal_days - days_with_classes) to maximize distribution
                        # This encourages spreading classes across days
                        penalty = model.NewIntVar(0, ideal_days, f"dist_penalty_s{s}_c{course_id}")
                        model.Add(penalty >= ideal_days - days_with_classes)
                        # Weight: 3x to encourage distribution (soft preference, lower than P1)
                        for _ in range(3):
                            distribution_objectives.append(penalty)
    
    # Add distribution penalties to objective
    if distribution_objectives:
        objective_terms.extend(distribution_objectives)
    
    # Priority 5: Avoid consecutive hours/labs (soft constraint - as hard as possible)
    # Penalize consecutive periods for the same course in the same section
    consecutive_penalties: List[cp_model.IntVar] = []
    
    if progress_callback:
        progress_callback("Adding soft constraint to avoid consecutive hours/labs")
    
    # Group timeslots by day for consecutive checking
    timeslots_by_day_for_consec: Dict[int, List[int]] = defaultdict(list)
    for t in timeslots:
        if not t.is_break:
            timeslots_by_day_for_consec[t.day_index].append(t.timeslot_id)
    
    for day_idx, day_timeslots in timeslots_by_day_for_consec.items():
        sorted_day_timeslots = sorted(day_timeslots, key=lambda tid: timeslot_by_id[tid].period_index)
        
        for s in section_ids:
            section_lec = lecture_specs_by_section.get(s, [])
            section_tut = tutorial_specs_by_section.get(s, [])
            section_lab = lab_specs_by_section.get(s, [])
            available_timeslots = section_T_non_break.get(s, T_non_break)
            day_available = [t for t in sorted_day_timeslots if t in available_timeslots]
            
            # Group by course
            lec_by_course: Dict[str, List[LectureAssignmentSpec]] = defaultdict(list)
            tut_by_course: Dict[str, List[TutorialAssignmentSpec]] = defaultdict(list)
            lab_by_course: Dict[str, List[LabAssignmentSpec]] = defaultdict(list)
            
            for lec in section_lec:
                lec_by_course[lec.course_id].append(lec)
            for tut in section_tut:
                tut_by_course[tut.course_id].append(tut)
            for lab in section_lab:
                lab_by_course[lab.course_id].append(lab)
            
            all_courses = set(lec_by_course.keys()) | set(tut_by_course.keys()) | set(lab_by_course.keys())
            
            for course_id in all_courses:
                # Check for consecutive periods (lectures only, NOT tutorials - tutorials should be consecutive)
                for i in range(len(day_available) - 1):
                    current_t = day_available[i]
                    next_t = day_available[i + 1]
                    current_ts = timeslot_by_id[current_t]
                    next_ts = timeslot_by_id[next_t]
                    
                    # Check if periods are consecutive (no break in between)
                    if next_ts.period_index == current_ts.period_index + 1:
                        # Penalty: if course has LECTURES (not tutorials) in both consecutive periods, add penalty
                        # Separate current and next period variables (lectures only)
                        current_period_vars = []
                        next_period_vars = []
                        
                        # Collect LECTURE variables for current period (exclude tutorials)
                        for lec in lec_by_course.get(course_id, []):
                            var = X_lec.get((lec.idx, current_t))
                            if var is not None:
                                current_period_vars.append(var)
                        
                        # Collect LECTURE variables for next period (exclude tutorials)
                        for lec in lec_by_course.get(course_id, []):
                            var = X_lec.get((lec.idx, next_t))
                            if var is not None:
                                next_period_vars.append(var)
                        
                        # For labs: check if lab spans both periods (lab starting at current period)
                        for lab in lab_by_course.get(course_id, []):
                            starts = valid_starts_cache.get(lab.block_size, [])
                            for start_t in starts:
                                if (lab.idx, start_t) in Y_lab_start:
                                    start_ts = timeslot_by_id[start_t]
                                    # If lab starts at current period, it spans both (consecutive lab)
                                    if start_ts.period_index == current_ts.period_index:
                                        var = Y_lab_start.get((lab.idx, start_t))
                                        if var is not None:
                                            # Lab spans both periods, so add to both
                                            current_period_vars.append(var)
                                            next_period_vars.append(var)
                        
                        # Create penalty if both periods have LECTURES or LABS (consecutive hours/labs)
                        # NOTE: Tutorials are excluded - they should be consecutive
                        if current_period_vars and next_period_vars:
                            # Create indicators: has_class_current and has_class_next
                            has_class_current = model.NewBoolVar(f"has_curr_s{s}_c{course_id}_d{day_idx}_p{current_ts.period_index}")
                            has_class_next = model.NewBoolVar(f"has_next_s{s}_c{course_id}_d{day_idx}_p{current_ts.period_index}")
                            
                            # has_class_current = 1 if any class in current period
                            M = len(current_period_vars)
                            if M > 0:
                                model.Add(sum(current_period_vars) >= has_class_current)
                                model.Add(sum(current_period_vars) <= M * has_class_current)
                            
                            # has_class_next = 1 if any class in next period
                            N = len(next_period_vars)
                            if N > 0:
                                model.Add(sum(next_period_vars) >= has_class_next)
                                model.Add(sum(next_period_vars) <= N * has_class_next)
                            
                            # Penalty = 1 if both periods have classes (consecutive)
                            penalty = model.NewBoolVar(f"consec_penalty_s{s}_c{course_id}_d{day_idx}_p{current_ts.period_index}")
                            # penalty = has_class_current AND has_class_next
                            model.Add(penalty >= has_class_current + has_class_next - 1)
                            model.Add(penalty <= has_class_current)
                            model.Add(penalty <= has_class_next)
                            
                            # Add penalty to objective (high weight: 5x to strongly discourage consecutive)
                            for _ in range(5):
                                consecutive_penalties.append(penalty)
    
    # Add consecutive penalties to objective
    if consecutive_penalties:
        objective_terms.extend(consecutive_penalties)
        if progress_callback:
            progress_callback(f"Added {len(consecutive_penalties)} consecutive period penalties (high weight)")
    
    # Note: 2-period tutorials are now modeled using start variables (Y_tut_start) like labs
    # This ensures they are ALWAYS scheduled as consecutive 2-period blocks (HARD CONSTRAINT)
    # No soft constraint needed - the start variable model guarantees consecutive scheduling
    if two_period_tutorials_count > 0 and progress_callback:
        progress_callback(f"2-period tutorials ({two_period_tutorials_count}) are modeled as continuous blocks (hard constraint) - no soft constraint needed")
    
    # Priority 5: Maximize room assignments
    if have_rooms:
        # Create a single variable to count total room assignments
        room_assignment_count = model.NewIntVar(0, 10000, "total_room_assignments")
        
        # Count all room assignments
        all_room_vars = []
        
        # Add lecture room variables
        for room_var in R_lec.values():
            all_room_vars.append(room_var)
            
        # Add tutorial room variables  
        for room_var in R_tut.values():
            all_room_vars.append(room_var)
            
        # Add lab room variables
        for room_var in R_lab_start.values():
            all_room_vars.append(room_var)
        
        if all_room_vars:
            # Constraint: room_assignment_count = sum of all room assignments
            model.Add(room_assignment_count == sum(all_room_vars))
            # Since we minimize, we add negative to maximize room assignments
            objective_terms.append(room_assignment_count * -10)
            if progress_callback:
                progress_callback(f"Added room assignment objective (maximize {len(all_room_vars)} potential assignments)")
    
    if objective_terms:
        model.Minimize(sum(objective_terms))

    # Use provided time limit - simple and straightforward
    if progress_callback:
        progress_callback(f"Problem size: {len(problem.sections)} sections, {len(problem.faculty)} faculty, {len(problem.courses)} courses")
        progress_callback(f"Time limit: {time_limit_sec} seconds")
    
    solver = cp_model.CpSolver()
    
    # Minimal solver parameters - no CPU optimization, no aggressive settings
    solver.parameters.max_time_in_seconds = float(time_limit_sec)
    
    # Use random seed each time to get different schedules
    solver.parameters.random_seed = random.randint(1, 2147483647)
    
    if progress_callback:
        progress_callback(f"Starting solver...")
    
    # Solve with comprehensive error handling
    status = None
    try:
        import sys
        import traceback
        
        if progress_callback:
            progress_callback("Initializing solver...")
        
        # Progress callback wrapper - simplified to avoid UI issues
        if progress_callback:
            class ProgressCallback(cp_model.CpSolverSolutionCallback):
                def __init__(self):
                    cp_model.CpSolverSolutionCallback.__init__(self)
                    self.solution_count = 0
                    self.callback = progress_callback
                    self.last_update_time = 0
                    
                def on_solution_callback(self):
                    try:
                        self.solution_count += 1
                        # Only update every 5 seconds to avoid UI blocking
                        current_time = self.WallTime()
                        if current_time - self.last_update_time >= 5.0:
                            obj = self.ObjectiveValue() if self.HasObjective() else 0
                            self.callback(f"Solution #{self.solution_count} found (time: {current_time:.0f}s)")
                            self.last_update_time = current_time
                    except Exception as e:
                        # Don't let callback errors crash the solver
                        print(f"Progress callback error: {e}")
            
            solution_callback = ProgressCallback()
            if progress_callback:
                progress_callback("Calling solver.Solve()...")
            status = solver.Solve(model, solution_callback)
        else:
            status = solver.Solve(model)
        
        if progress_callback:
            if status == cp_model.OPTIMAL:
                progress_callback("Optimal solution found!")
            elif status == cp_model.FEASIBLE:
                progress_callback("Feasible solution found!")
            elif status == cp_model.INFEASIBLE:
                progress_callback("Problem is infeasible")
            elif status == cp_model.MODEL_INVALID:
                progress_callback("Model is invalid")
            else:
                progress_callback(f"Solver completed with status: {status}")
                
    except KeyboardInterrupt:
        # User interrupted
        if progress_callback:
            progress_callback("Solver interrupted by user")
        return SolveResult(
            status="INFEASIBLE",
            schedule_by_section={},
            schedule_by_faculty={},
            timeslots=timeslots,
            objective_value=None,
        )
    except Exception as e:
        # Catch any exceptions during solving and log them properly
        error_msg = f"Error during solving: {str(e)}"
        error_trace = traceback.format_exc()
        
        print(f"SOLVER ERROR: {error_msg}")
        print(f"TRACEBACK:\n{error_trace}")
        
        if progress_callback:
            progress_callback(f"Error: {error_msg}")
        
        # Return infeasible result
        return SolveResult(
            status="INFEASIBLE",
            schedule_by_section={},
            schedule_by_faculty={},
            timeslots=timeslots,
            objective_value=None,
        )

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if progress_callback:
            progress_callback(f"Solver did not find a feasible solution. Status: {status}")
        return SolveResult(
            status="INFEASIBLE",
            schedule_by_section={},
            schedule_by_faculty={},
            timeslots=timeslots,
            objective_value=None,
        )

    if progress_callback:
        progress_callback("Extracting solution from solver...")
    
    # Extract solution with error handling
    try:
        schedule_by_section: Dict[str, Dict[int, Tuple[str, str, str, str]]] = defaultdict(dict)
        schedule_by_faculty: Dict[str, Dict[int, Tuple[str, str, str, str]]] = defaultdict(dict)
        
        # Build timeslots_by_day for lab extraction
        timeslots_by_day: Dict[int, List[Timeslot]] = defaultdict(list)
        for ts in timeslots:
            timeslots_by_day[ts.day_index].append(ts)
        for day_idx in timeslots_by_day:
            timeslots_by_day[day_idx].sort(key=lambda x: (x.period_index, x.timeslot_id))

        # L: Extract lecture schedule
        for (lec_idx, t), var in X_lec.items():
            try:
                if solver.Value(var) == 1:
                    lec_spec = lecture_spec_by_idx[lec_idx]
                    s = lec_spec.section_id
                    c = lec_spec.course_id
                    f = lec_spec.faculty_id
                    room_id = ""
                    if have_rooms:
                        if s in home_room_by_section:
                            room_candidates = [home_room_by_section[s]]
                        else:
                            course_obj = course_by_id.get(c)
                            if course_obj and course_obj.is_lab:
                                room_candidates = candidate_rooms_by_section.get(s, [])
                            else:
                                room_candidates = candidate_lecture_rooms_by_section.get(s, [])
                        for rid in room_candidates:
                            v = R_lec.get((lec_idx, t, rid))
                            if v is not None and solver.Value(v) == 1:
                                room_id = rid
                                break
                    schedule_by_section[s][t] = (c, f, room_id, "lecture")
                    schedule_by_faculty[f][t] = (c, s, room_id, "lecture")
            except Exception as e:
                print(f"Error extracting lecture {lec_idx} at time {t}: {e}")
                continue

        # Extract 1-period tutorials
        for (tut_idx, t), var in X_tut.items():
            try:
                if solver.Value(var) == 1:
                    tut_spec = tutorial_spec_by_idx[tut_idx]
                    s = tut_spec.section_id
                    c = tut_spec.course_id
                    f = tut_spec.faculty_id
                    room_id = ""
                    if have_rooms:
                        if s in home_room_by_section:
                            room_candidates = [home_room_by_section[s]]
                        else:
                            room_candidates = candidate_lecture_rooms_by_section.get(s, [])
                        for rid in room_candidates:
                            v = R_tut.get((tut_idx, t, rid))
                            if v is not None and solver.Value(v) == 1:
                                room_id = rid
                                break
                    schedule_by_section[s][t] = (c, f, room_id, "tutorial")
                    schedule_by_faculty[f][t] = (c, s, room_id, "tutorial")
            except Exception as e:
                print(f"Error extracting tutorial {tut_idx} at time {t}: {e}")
                continue

        # Extract 2-period tutorials (like labs)
        for (tut_idx, start_t), var in Y_tut_start.items():
            try:
                if solver.Value(var) == 1:
                    tut_spec = tutorial_spec_by_idx[tut_idx]
                    s = tut_spec.section_id
                    c = tut_spec.course_id
                    f = tut_spec.faculty_id
                    start_ts = timeslot_by_id[start_t]
                    room_id = ""
                    if have_rooms:
                        if s in home_room_by_section:
                            room_candidates = [home_room_by_section[s]]
                        else:
                            room_candidates = candidate_lecture_rooms_by_section.get(s, [])
                        for rid in room_candidates:
                            v = R_tut.get((tut_idx, start_t, rid))
                            if v is not None and solver.Value(v) == 1:
                                room_id = rid
                                break
                    day_slots = timeslots_by_day[start_ts.day_index]
                    start_idx = next(i for i, ts in enumerate(day_slots) if ts.timeslot_id == start_t)
                    for k in range(tut_block_size):
                        if start_idx + k < len(day_slots):
                            tid = day_slots[start_idx + k].timeslot_id
                            schedule_by_section[s][tid] = (c, f, room_id, "tutorial")
                            schedule_by_faculty[f][tid] = (c, s, room_id, "tutorial")
            except Exception as e:
                print(f"Error extracting tutorial {tut_idx} at start time {start_t}: {e}")
                continue

        # Use the same timeslots_by_day structure for result extraction
        for (lab_idx, start_t), var in Y_lab_start.items():
            try:
                if solver.Value(var) == 1:
                    lab_spec = lab_spec_by_idx[lab_idx]
                    s = lab_spec.section_id
                    c = lab_spec.course_id
                    f = lab_spec.faculty_id
                    bsize = lab_spec.block_size
                    start_ts = timeslot_by_id[start_t]
                    room_id = ""
                    if have_rooms:
                        if s in home_room_by_section:
                            if home_is_lab_by_section.get(s, False):
                                room_candidates = [home_room_by_section[s]]
                            else:
                                room_candidates = candidate_lab_rooms_by_section.get(s, [])
                        else:
                            room_candidates = candidate_lab_rooms_by_section.get(s, [])
                        for rid in room_candidates:
                            v = R_lab_start.get((lab_idx, start_t, rid))
                            if v is not None and solver.Value(v) == 1:
                                room_id = rid
                                break
                    day_slots = timeslots_by_day[start_ts.day_index]
                    start_idx = next(i for i, ts in enumerate(day_slots) if ts.timeslot_id == start_t)
                    for k in range(bsize):
                        if start_idx + k < len(day_slots):
                            tid = day_slots[start_idx + k].timeslot_id
                            schedule_by_section[s][tid] = (c, f, room_id, "lab")
                            schedule_by_faculty[f][tid] = (c, s, room_id, "lab")
            except Exception as e:
                print(f"Error extracting lab {lab_idx} at start time {start_t}: {e}")
                continue

        obj_val: Optional[int] = None
        if objective_terms and status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            try:
                obj_val = int(solver.ObjectiveValue())
            except:
                obj_val = None

        # Compute available rooms and faculty per timeslot
        available_rooms_map: Dict[int, List[str]] = {}
        available_faculty_map: Dict[int, List[str]] = {}
        
        if have_rooms:
            for t in T_non_break:
                occupied_rooms = set()
                for s, by_t in schedule_by_section.items():
                    if t in by_t:
                        _, _, room_id, _ = by_t[t]
                        if room_id:
                            occupied_rooms.add(room_id)
                available_rooms_map[t] = [r.room_id for r in rooms if r.room_id not in occupied_rooms]
        
        for t in T_non_break:
            occupied_faculty = set()
            for f, by_t in schedule_by_faculty.items():
                if t in by_t:
                    occupied_faculty.add(f)
            available_faculty_map[t] = [f for f in faculty_ids if f not in occupied_faculty]
        
        if progress_callback:
            progress_callback("Solution extraction completed successfully")
        
        return SolveResult(
            status=("OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE"),
            schedule_by_section=schedule_by_section,
            schedule_by_faculty=schedule_by_faculty,
            timeslots=timeslots,
            objective_value=obj_val,
            available_rooms=available_rooms_map,
            available_faculty=available_faculty_map,
        )
    except Exception as e:
        # Error during result extraction
        error_msg = f"Error extracting solution: {str(e)}"
        error_trace = traceback.format_exc()
        print(f"EXTRACTION ERROR: {error_msg}")
        print(f"TRACEBACK:\n{error_trace}")
        
        if progress_callback:
            progress_callback(f"Error: {error_msg}")
        
        return SolveResult(
            status="INFEASIBLE",
            schedule_by_section={},
            schedule_by_faculty={},
            timeslots=timeslots,
            objective_value=None,
        )


