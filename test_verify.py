import os
from src.loader import load_problem_from_directory
from src.timetable_solver import solve

def verify():
    inputs_dir = "3rdyear data"
    faculty_file = os.path.join(inputs_dir, "Faculty_LTP_3rdY.csv")
    day_file = os.path.join(inputs_dir, "day_worksheet3.csv")
    rooms_file = os.path.join(inputs_dir, "rooms.csv")
    section_specific_file = os.path.join(inputs_dir, "Day_wsie_3rdY.csv")
            
    problem = load_problem_from_directory(
        "", 
        faculty_file=faculty_file, 
        day_file=day_file, 
        rooms_file=rooms_file,
        section_specific_day_file=section_specific_file
    )
    
    print(f"Parsed {len(problem.rooms) if problem.rooms else 0} rooms.")
    res = solve(problem, time_limit_sec=30, optimize_gaps=False)
    
    print("Status:", res.status)
    if res.status in ["OPTIMAL", "FEASIBLE"]:
        rooms_assigned = sum(1 for s_dict in res.schedule_by_section.values() 
                                for t, item in s_dict.items() if item[2])
        total_classes = sum(1 for s_dict in res.schedule_by_section.values() for _ in s_dict.values())
        print(f"SUCCESS: {rooms_assigned} out of {total_classes} classes assigned a room.")

if __name__ == '__main__':
    verify()
