"""
Smart Load Redistributor
Automatically suggests splitting lecture/lab assignments when faculty are overloaded.
"""
from __future__ import annotations

import argparse
import os
from collections import defaultdict
from typing import Dict, List, Tuple, Optional

import pandas as pd

from .loader import load_problem_from_directory
from .models import ProblemData


class LoadRedistributionSuggestion:
    """Represents a suggested redistribution."""
    def __init__(self, from_faculty: str, to_faculty: str, course_id: str, 
                 section_id: str, component: str, hours: int, reason: str):
        self.from_faculty = from_faculty
        self.to_faculty = to_faculty
        self.course_id = course_id
        self.section_id = section_id
        self.component = component  # 'lecture' or 'lab'
        self.hours = hours
        self.reason = reason


def analyze_overloads(problem: ProblemData) -> Dict[str, Dict]:
    """Analyze which faculty are overloaded and by how much."""
    faculty_by_id = {f.faculty_id: f for f in problem.faculty}
    course_by_id = {c.course_id: c for c in problem.courses}
    req_map = problem.section_course_requirements_map()
    
    # Track detailed assignments per faculty
    faculty_details: Dict[str, Dict] = {}
    for f in problem.faculty:
        faculty_details[f.faculty_id] = {
            'name': f.faculty_name,
            'max_hours': f.max_hours_per_week,
            'assigned_hours': 0,
            'assignments': [],  # List of (section, course, type, hours)
            'courses_taught': set(),  # Set of course_ids
        }
    
    # Calculate assigned hours and track details
    for assignment in problem.faculty_courses:
        faculty_id = assignment.faculty_id
        details = faculty_details.get(faculty_id)
        if not details:
            continue

        req = req_map.get((assignment.section_id, assignment.course_id))
        course = course_by_id.get(assignment.course_id)
        block_size = req.lab_block_size if req and req.lab_block_size else (course.lab_block_size if course else 2)
        lecture_hours = assignment.lecture_periods + assignment.tutorial_periods
        lab_hours = assignment.lab_sessions * (block_size or 2)
        total_hours = lecture_hours + lab_hours
        
        details['assigned_hours'] += total_hours
        details['courses_taught'].add(assignment.course_id)
        details['assignments'].append({
            'section_id': assignment.section_id,
            'course_id': assignment.course_id,
            'is_lab': lab_hours > 0,
                'lecture_hours': lecture_hours,
                'lab_hours': lab_hours,
                'total_hours': total_hours,
            })
    
    return faculty_details


def find_available_faculty_for_course(course_id: str, faculty_details: Dict[str, Dict], 
                                     min_hours_needed: int, exclude_faculty: str = None) -> List[Tuple[str, int]]:
    """Find faculty who teach the same course and have available capacity."""
    candidates = []
    
    for fid, details in faculty_details.items():
        if fid == exclude_faculty:
            continue
        
        # Check if this faculty teaches the same course
        if course_id in details['courses_taught']:
            available = details['max_hours'] - details['assigned_hours']
            if available >= min_hours_needed:
                candidates.append((fid, available))
    
    # Sort by available hours (descending)
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates


def suggest_lecture_lab_split(problem: ProblemData) -> List[LoadRedistributionSuggestion]:
    """
    Suggest splitting lecture and lab assignments when faculty are overloaded.
    
    Strategy:
    1. Find overloaded faculty
    2. For each overloaded faculty, look for courses with both lectures and labs
    3. Try to move labs to other faculty teaching the same course
    4. Prioritize moves that resolve the most overload
    """
    faculty_details = analyze_overloads(problem)
    course_by_id = {c.course_id: c for c in problem.courses}
    suggestions = []
    
    # Find overloaded faculty
    overloaded = [(fid, details) for fid, details in faculty_details.items() 
                  if details['assigned_hours'] > details['max_hours']]
    
    # Sort by excess hours (most overloaded first)
    overloaded.sort(key=lambda x: x[1]['assigned_hours'] - x[1]['max_hours'], reverse=True)
    
    for fid, details in overloaded:
        excess_hours = details['assigned_hours'] - details['max_hours']
        
        # Look for assignments with labs that can be split
        lab_assignments = [a for a in details['assignments'] if a['lab_hours'] > 0]
        
        # Sort by lab hours (largest first - best candidates for splitting)
        lab_assignments.sort(key=lambda x: x['lab_hours'], reverse=True)
        
        for assignment in lab_assignments:
            if excess_hours <= 0:
                break
            
            course_id = assignment['course_id']
            section_id = assignment['section_id']
            lab_hours = assignment['lab_hours']
            
            # Find the base course (without -LAB suffix)
            base_course = course_id.replace('-LAB', '').replace('-L', '')
            
            # Find available faculty teaching the same base course or lab course
            candidates = find_available_faculty_for_course(base_course, faculty_details, lab_hours, exclude_faculty=fid)
            
            # Also check for faculty teaching the lab version specifically
            if course_id != base_course:
                lab_candidates = find_available_faculty_for_course(course_id, faculty_details, lab_hours, exclude_faculty=fid)
                candidates.extend(lab_candidates)
            
            # Remove duplicates
            seen = set()
            unique_candidates = []
            for cand_fid, available in candidates:
                if cand_fid not in seen:
                    seen.add(cand_fid)
                    unique_candidates.append((cand_fid, available))
            
            if unique_candidates:
                target_fid, available = unique_candidates[0]
                
                suggestions.append(LoadRedistributionSuggestion(
                    from_faculty=fid,
                    to_faculty=target_fid,
                    course_id=course_id,
                    section_id=section_id,
                    component='lab',
                    hours=lab_hours,
                    reason=f"Reduce {fid} overload from {details['assigned_hours']}h to {details['assigned_hours'] - lab_hours}h"
                ))
                
                # Update tracking to simulate the change
                excess_hours -= lab_hours
                details['assigned_hours'] -= lab_hours
                faculty_details[target_fid]['assigned_hours'] += lab_hours
    
    return suggestions


def apply_suggestions_to_csv(input_dir: str, output_path: str, 
                             suggestions: List[LoadRedistributionSuggestion]) -> None:
    """Apply suggestions by modifying faculty_courses.csv."""
    faculty_courses_path = os.path.join(input_dir, "faculty_courses.csv")
    df = pd.read_csv(faculty_courses_path)
    
    # Create a list to track changes
    changes = []
    
    for suggestion in suggestions:
        # Find the row to modify
        mask = (
            (df['faculty_id'] == suggestion.from_faculty) &
            (df['course_id'] == suggestion.course_id) &
            (df['section_id'] == suggestion.section_id)
        )
        
        if mask.any():
            # Get the index
            idx = df[mask].index[0]
            
            # Record the change
            changes.append({
                'action': 'reassign',
                'from': suggestion.from_faculty,
                'to': suggestion.to_faculty,
                'course': suggestion.course_id,
                'section': suggestion.section_id,
                'hours': suggestion.hours,
            })
            
            # Modify: change faculty_id
            df.loc[idx, 'faculty_id'] = suggestion.to_faculty
    
    # Save the modified CSV
    df.to_csv(output_path, index=False)
    
    print(f"\n✅ Applied {len(changes)} changes to {output_path}")
    print("\nChanges made:")
    for i, change in enumerate(changes, 1):
        print(f"{i}. {change['course']} (Section {change['section']}): "
              f"{change['from']} → {change['to']} ({change['hours']}h)")


def print_suggestions(suggestions: List[LoadRedistributionSuggestion]) -> None:
    """Pretty print redistribution suggestions."""
    if not suggestions:
        print("\n✅ No redistributions needed - all faculty within capacity!")
        return
    
    print("\n" + "="*80)
    print("SMART LOAD REDISTRIBUTION SUGGESTIONS")
    print("="*80)
    print(f"\nFound {len(suggestions)} suggested redistributions:\n")
    
    for i, sug in enumerate(suggestions, 1):
        print(f"{i}. Move {sug.component.upper()}: {sug.course_id} (Section {sug.section_id})")
        print(f"   From: {sug.from_faculty} → To: {sug.to_faculty}")
        print(f"   Hours: {sug.hours}h")
        print(f"   Reason: {sug.reason}")
        print()
    
    print("="*80)
    print("HOW TO APPLY")
    print("="*80)
    print("\nOption 1: Automatic (recommended)")
    print("  python -m src.smart_load_redistributor --inputs <dir> --apply --output <dir>/faculty_courses_fixed.csv")
    print("\nOption 2: Manual")
    print("  Edit faculty_courses.csv and change faculty_id for the courses listed above")
    print()


def generate_comparison_report(problem: ProblemData, suggestions: List[LoadRedistributionSuggestion]) -> None:
    """Generate before/after comparison."""
    faculty_details = analyze_overloads(problem)
    
    print("\n" + "="*80)
    print("BEFORE vs AFTER COMPARISON")
    print("="*80)
    
    # Simulate applying suggestions
    after_details = {fid: dict(details) for fid, details in faculty_details.items()}
    
    for sug in suggestions:
        after_details[sug.from_faculty]['assigned_hours'] -= sug.hours
        after_details[sug.to_faculty]['assigned_hours'] += sug.hours
    
    # Show affected faculty
    affected_faculty = set()
    for sug in suggestions:
        affected_faculty.add(sug.from_faculty)
        affected_faculty.add(sug.to_faculty)
    
    print(f"\n{'Faculty':<15} {'Max':<6} {'Before':<8} {'After':<8} {'Status'}")
    print("-"*80)
    
    for fid in sorted(affected_faculty):
        before = faculty_details[fid]['assigned_hours']
        after = after_details[fid]['assigned_hours']
        max_h = faculty_details[fid]['max_hours']
        
        before_status = "⚠️ OVER" if before > max_h else "✅ OK"
        after_status = "⚠️ OVER" if after > max_h else "✅ OK"
        
        status_change = "➡️ " + after_status if before_status != after_status else after_status
        
        print(f"{fid:<15} {max_h:<6} {before:<8} {after:<8} {status_change}")
    
    # Summary statistics
    before_overloaded = sum(1 for d in faculty_details.values() if d['assigned_hours'] > d['max_hours'])
    after_overloaded = sum(1 for d in after_details.values() if d['assigned_hours'] > d['max_hours'])
    
    print("\n" + "="*80)
    print("SUMMARY")
    print("="*80)
    print(f"Overloaded faculty before: {before_overloaded}")
    print(f"Overloaded faculty after:  {after_overloaded}")
    print(f"Improvement: {before_overloaded - after_overloaded} faculty brought within capacity")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Smart Load Redistributor - Automatically split lecture/lab assignments"
    )
    parser.add_argument("--inputs", required=True, help="Directory containing input CSV files")
    parser.add_argument("--apply", action="store_true", 
                       help="Apply suggestions and generate modified faculty_courses.csv")
    parser.add_argument("--output", help="Output path for modified faculty_courses.csv")
    
    args = parser.parse_args()
    
    # Load problem
    print(f"Loading data from: {args.inputs}")
    problem = load_problem_from_directory(args.inputs)
    
    # Generate suggestions
    print("\nAnalyzing faculty workload and finding optimization opportunities...")
    suggestions = suggest_lecture_lab_split(problem)
    
    # Print suggestions
    print_suggestions(suggestions)
    
    # Generate comparison
    if suggestions:
        generate_comparison_report(problem, suggestions)
    
    # Apply if requested
    if args.apply and suggestions:
        if not args.output:
            args.output = os.path.join(args.inputs, "faculty_courses_balanced.csv")
        
        apply_suggestions_to_csv(args.inputs, args.output, suggestions)
        print(f"\n✅ Saved balanced assignments to: {args.output}")
        print(f"\nTo use: Copy {args.output} to {os.path.join(args.inputs, 'faculty_courses.csv')}")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
