from __future__ import annotations

import argparse
import os
import sys

try:
    from .exporter import export_all, create_timestamped_output_dir
    from .feasibility import pre_solve_feasibility_check
    from .loader import load_problem_from_directory
    from .timetable_solver import solve
except ImportError:
    # Allow running as a script (e.g., `python src/main.py`) as well as module mode.
    from exporter import export_all, create_timestamped_output_dir
    from feasibility import pre_solve_feasibility_check
    from loader import load_problem_from_directory
    from timetable_solver import solve


def main() -> int:
    parser = argparse.ArgumentParser(description="Automatic Timetable Generator")
    parser.add_argument("--inputs", required=True, help="Directory containing input CSV files")
    parser.add_argument("--output", required=True, help="Directory to write outputs")
    parser.add_argument("--time_limit_sec", type=int, default=600, help="Solver time limit in seconds (default: 600, adaptive for large problems)")
    parser.add_argument("--optimize_gaps", action="store_true", help="Minimize gaps (slower)")
    parser.add_argument("--p1_courses", type=str, default=None, help="Optional: Path to P1 priority courses CSV file (format: course_id,priority_type)")
    args = parser.parse_args()

    p1_courses_file = None
    if args.p1_courses:
        if os.path.exists(args.p1_courses):
            p1_courses_file = args.p1_courses
            print(f"✅ Using P1 courses file: {p1_courses_file}")
        else:
            print(f"⚠️  Warning: P1 courses file not found: {args.p1_courses}")
            print("   Continuing without P1 courses file (using defaults)")

    problem = load_problem_from_directory(args.inputs, p1_courses_file=p1_courses_file)
    report = pre_solve_feasibility_check(problem)
    if not report.ok():
        print("Feasibility errors detected:")
        for e in report.errors:
            print(f" - {e}")
        if report.warnings:
            print("Warnings:")
            for w in report.warnings:
                print(f" - {w}")
        return 2
    if report.warnings:
        print("Feasibility warnings:")
        for w in report.warnings:
            print(f" - {w}")

    result = solve(problem, time_limit_sec=args.time_limit_sec, optimize_gaps=args.optimize_gaps)
    if result.status == "INFEASIBLE":
        print("Solver could not find a feasible timetable.")
        return 3

    # Validate exact LTP allocation before export
    try:
        try:
            from .ltp_validator import validate_exact_ltp_output, validate_lab_continuity
        except ImportError:
            from ltp_validator import validate_exact_ltp_output, validate_lab_continuity

        print("\n🔍 Validating exact L-T-P allocation...")
        ltp_result = validate_exact_ltp_output(result, problem)

        print("🔍 Validating lab continuity...")
        lab_errors = validate_lab_continuity(result, problem)

        if lab_errors:
            print("🚨 Lab continuity errors:")
            for error in lab_errors:
                print(f"   ❌ {error}")
            return 4

    except ImportError:
        print("⚠️ LTP validation module not available")
    
    # Create timestamped output directory
    try:
        from .exporter import create_timestamped_output_dir
        output_dir = create_timestamped_output_dir(args.output)
    except ImportError:
        from exporter import create_timestamped_output_dir
        output_dir = create_timestamped_output_dir(args.output)
    
    export_all(result, output_dir, problem=problem)
    print(f"Solver status: {result.status}")
    print(f"Outputs written to: {output_dir}")
    print(f"Absolute path: {os.path.abspath(output_dir)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())


