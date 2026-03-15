"""
Faculty Load Balancer
Analyzes and redistributes faculty course assignments to balance workload.
"""
from __future__ import annotations

import argparse
import os
from collections import defaultdict
from typing import Dict, List, Tuple

import pandas as pd

from .loader import load_problem_from_directory
from .models import ProblemData


def analyze_faculty_load(problem: ProblemData) -> Dict[str, Dict]:
    """Analyze current faculty workload."""
    faculty_by_id = {f.faculty_id: f for f in problem.faculty}
    course_by_id = {c.course_id: c for c in problem.courses}
    req_map = problem.section_course_requirements_map()
    
    # Track faculty workload
    faculty_load: Dict[str, Dict] = {}
    for f in problem.faculty:
        faculty_load[f.faculty_id] = {
            'name': f.faculty_name,
            'max_hours': f.max_hours_per_week,
            'assigned_hours': 0,
            'available_hours': f.max_hours_per_week,
            'courses': [],
            'overload': False
        }
    
    # Calculate assigned hours per faculty
    for assignment in problem.faculty_courses:
        faculty_id = assignment.faculty_id
        if faculty_id not in faculty_load:
            continue

        req = req_map.get((assignment.section_id, assignment.course_id))
        course = course_by_id.get(assignment.course_id)
        block_size = req.lab_block_size if req and req.lab_block_size else (course.lab_block_size if course else 2)
        lab_hours = assignment.lab_sessions * (block_size or 2)
        lecture_hours = assignment.lecture_periods + assignment.tutorial_periods
        total_hours = lecture_hours + lab_hours

            faculty_load[faculty_id]['assigned_hours'] += total_hours
            faculty_load[faculty_id]['courses'].append({
            'course_id': assignment.course_id,
            'section_id': assignment.section_id,
                'hours': total_hours,
            'type': 'lab' if lab_hours > lecture_hours else 'lecture'
            })
    
    # Calculate available hours and overload status
    for fid, data in faculty_load.items():
        data['available_hours'] = data['max_hours'] - data['assigned_hours']
        data['overload'] = data['assigned_hours'] > data['max_hours']
    
    return faculty_load


def suggest_redistribution(problem: ProblemData) -> List[Dict]:
    """Suggest course redistributions to balance load."""
    faculty_load = analyze_faculty_load(problem)
    course_by_id = {c.course_id: c for c in problem.courses}
    
    # Find overloaded and underutilized faculty
    overloaded = [(fid, data) for fid, data in faculty_load.items() if data['overload']]
    underutilized = [(fid, data) for fid, data in faculty_load.items() 
                     if data['available_hours'] > 2 and not data['overload']]
    
    suggestions = []
    
    for fid, fdata in overloaded:
        excess_hours = fdata['assigned_hours'] - fdata['max_hours']
        
        # Group courses by course_id (same subject, different sections)
        courses_by_subject: Dict[str, List] = defaultdict(list)
        for course_assign in fdata['courses']:
            courses_by_subject[course_assign['course_id']].append(course_assign)
        
        # Try to redistribute courses teaching multiple sections
        for course_id, assignments in courses_by_subject.items():
            if len(assignments) > 1:  # Teaching multiple sections
                total_hours = sum(a['hours'] for a in assignments)
                
                # Find available faculty with capacity
                for target_fid, target_data in underutilized:
                    if target_data['available_hours'] >= assignments[0]['hours']:
                        suggestions.append({
                            'action': 'redistribute',
                            'from_faculty': fid,
                            'to_faculty': target_fid,
                            'course_id': course_id,
                            'section_id': assignments[0]['section_id'],
                            'hours': assignments[0]['hours'],
                            'reason': f"Reduce overload from {fdata['assigned_hours']}h to {fdata['assigned_hours'] - assignments[0]['hours']}h"
                        })
                        break
    
    return suggestions


def generate_balanced_faculty_csv(input_dir: str, output_path: str, 
                                  capacity_distribution: Dict[str, int] = None) -> None:
    """Generate faculty.csv with balanced capacity distribution.
    
    Args:
        input_dir: Directory with current CSVs
        output_path: Path to write new faculty.csv
        capacity_distribution: Dict mapping faculty_id to max_hours_per_week
    """
    faculty_df = pd.read_csv(os.path.join(input_dir, "faculty.csv"))
    
    if capacity_distribution:
        # Apply custom distribution
        for fid, capacity in capacity_distribution.items():
            faculty_df.loc[faculty_df['faculty_id'] == fid, 'max_hours_per_week'] = capacity
    else:
        # Auto-distribute: 30% get 8h, 30% get 12h, 20% get 14h, 20% get 18h
        num_faculty = len(faculty_df)
        
        # Ensure column exists
        if 'max_hours_per_week' not in faculty_df.columns:
            faculty_df['max_hours_per_week'] = 8
        
        # Distribute capacities
        capacities = (
            [8] * int(num_faculty * 0.3) +
            [12] * int(num_faculty * 0.3) +
            [14] * int(num_faculty * 0.2) +
            [18] * int(num_faculty * 0.2)
        )
        
        # Fill remaining with 12 (middle value)
        while len(capacities) < num_faculty:
            capacities.append(12)
        
        faculty_df['max_hours_per_week'] = capacities[:num_faculty]
    
    faculty_df.to_csv(output_path, index=False)
    print(f"Generated balanced faculty file: {output_path}")
    print(f"Capacity distribution:")
    print(faculty_df['max_hours_per_week'].value_counts().sort_index())


def print_load_analysis(problem: ProblemData) -> None:
    """Print detailed faculty load analysis."""
    faculty_load = analyze_faculty_load(problem)
    
    print("\n" + "="*80)
    print("FACULTY WORKLOAD ANALYSIS")
    print("="*80)
    
    # Summary statistics
    overloaded = sum(1 for data in faculty_load.values() if data['overload'])
    underutilized = sum(1 for data in faculty_load.values() if data['available_hours'] > 4)
    
    print(f"\nTotal Faculty: {len(faculty_load)}")
    print(f"Overloaded: {overloaded}")
    print(f"Underutilized (>4h available): {underutilized}")
    
    # Detailed breakdown
    print("\n" + "-"*80)
    print(f"{'Faculty ID':<12} {'Name':<20} {'Max':<6} {'Assigned':<9} {'Available':<10} {'Status'}")
    print("-"*80)
    
    # Sort by overload status then by assigned hours
    sorted_faculty = sorted(faculty_load.items(), 
                           key=lambda x: (-x[1]['overload'], -x[1]['assigned_hours']))
    
    for fid, data in sorted_faculty:
        status = "OVERLOAD" if data['overload'] else ("OK" if data['available_hours'] < 2 else "AVAILABLE")
        status_color = "⚠️ " if data['overload'] else ("✅ " if status == "OK" else "🆓 ")
        
        print(f"{fid:<12} {data['name']:<20} {data['max_hours']:<6} "
              f"{data['assigned_hours']:<9} {data['available_hours']:<10} {status_color}{status}")
    
    # Show overloaded faculty details
    print("\n" + "="*80)
    print("OVERLOADED FACULTY DETAILS")
    print("="*80)
    
    for fid, data in sorted_faculty:
        if data['overload']:
            print(f"\n{fid} - {data['name']}")
            print(f"  Max: {data['max_hours']}h | Assigned: {data['assigned_hours']}h | Excess: {data['assigned_hours'] - data['max_hours']}h")
            print("  Courses:")
            for course in data['courses']:
                print(f"    - {course['course_id']} (Section {course['section_id']}): {course['hours']}h [{course['type']}]")
    
    # Redistribution suggestions
    print("\n" + "="*80)
    print("REDISTRIBUTION SUGGESTIONS")
    print("="*80)
    
    suggestions = suggest_redistribution(problem)
    if suggestions:
        for i, sug in enumerate(suggestions, 1):
            print(f"\n{i}. Move {sug['course_id']} (Section {sug['section_id']}) - {sug['hours']}h")
            print(f"   From: {sug['from_faculty']} → To: {sug['to_faculty']}")
            print(f"   Reason: {sug['reason']}")
    else:
        print("\nNo automatic redistributions suggested.")
        print("Consider manually adjusting faculty_courses.csv or increasing faculty capacities.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Faculty Load Balancer")
    parser.add_argument("--inputs", required=True, help="Directory containing input CSV files")
    parser.add_argument("--analyze", action="store_true", help="Analyze current workload")
    parser.add_argument("--generate-balanced-faculty", help="Generate faculty.csv with balanced capacities")
    parser.add_argument("--capacity-8h", type=int, help="Number of faculty with 8h capacity")
    parser.add_argument("--capacity-12h", type=int, help="Number of faculty with 12h capacity")
    parser.add_argument("--capacity-14h", type=int, help="Number of faculty with 14h capacity")
    parser.add_argument("--capacity-18h", type=int, help="Number of faculty with 18h capacity")
    
    args = parser.parse_args()
    
    problem = load_problem_from_directory(args.inputs)
    
    if args.analyze:
        print_load_analysis(problem)
    
    if args.generate_balanced_faculty:
        # Build custom distribution if specified
        distribution = None
        if any([args.capacity_8h, args.capacity_12h, args.capacity_14h, args.capacity_18h]):
            # Create distribution based on counts
            distribution = {}
            faculty_ids = [f.faculty_id for f in problem.faculty]
            idx = 0
            
            for hours, count in [(8, args.capacity_8h), (12, args.capacity_12h), 
                                 (14, args.capacity_14h), (18, args.capacity_18h)]:
                if count:
                    for _ in range(count):
                        if idx < len(faculty_ids):
                            distribution[faculty_ids[idx]] = hours
                            idx += 1
        
        generate_balanced_faculty_csv(args.inputs, args.generate_balanced_faculty, distribution)
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
