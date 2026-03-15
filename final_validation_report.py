#!/usr/bin/env python3
"""Final validation report for input files"""

import pandas as pd
import sys
import os

sys.path.insert(0, 'src')
from section_day_loader import load_section_specific_day_worksheet

print("=" * 80)
print("FINAL INPUT VALIDATION REPORT")
print("=" * 80)

# Read files
faculty_df = pd.read_csv('final-retrieval data/2ndY- 2-2.csv')
day_sections_dict = load_section_specific_day_worksheet('final-retrieval data/2-updated_datewise.csv')
standard_day_df = pd.read_csv('final-retrieval data/day_worksheet3.csv')

# Extract sections from faculty file
sections_faculty = set()
for col in ['Section-1', 'Section-2', 'Section-3', 'Section-4', 'Section-5']:
    sections_faculty.update([
        str(s).strip() for s in faculty_df[col].dropna().unique() 
        if str(s).strip() and str(s).strip() != 'nan'
    ])

day_sections = set(day_sections_dict.keys())

print("\n1. FILE STATUS")
print("-" * 80)
print("   [OK] Faculty file: 2ndY- 2-2.csv")
print("   [OK] Section-specific day worksheet: 2-updated_datewise.csv")
print("   [OK] Standard day worksheet: day_worksheet3.csv")

print("\n2. SECTION ID MATCHING")
print("-" * 80)
matching = sections_faculty & day_sections
print(f"   Total sections in faculty file: {len(sections_faculty)}")
print(f"   Total sections in day worksheet: {len(day_sections)}")
print(f"   Matching sections: {len(matching)}")
if len(matching) == len(sections_faculty) == len(day_sections):
    print("   STATUS: PERFECT MATCH - All sections align!")
else:
    missing_in_day = sections_faculty - day_sections
    missing_in_faculty = day_sections - sections_faculty
    if missing_in_day:
        print(f"   WARNING: {len(missing_in_day)} sections in faculty but not in day worksheet")
    if missing_in_faculty:
        print(f"   INFO: {len(missing_in_faculty)} sections in day worksheet but not in faculty")

print("\n3. DAY WORKSHEET COVERAGE")
print("-" * 80)
print(f"   Available periods per section: 35 periods")
print(f"   Standard day worksheet: {len(standard_day_df)} periods (9 per day, 6 days)")
print(f"   Break periods: 3, 7")

print("\n4. FACULTY ASSIGNMENTS")
print("-" * 80)
total_faculty = len(faculty_df)
print(f"   Total faculty: {total_faculty}")

# Count subjects
subjects = set()
for col in ['Subject-1 ', 'Subject-2', 'Subject-3 ', 'Subject-4', 'Subject-5']:
    subjects.update([
        str(s).strip() for s in faculty_df[col].dropna().unique() 
        if str(s).strip() and str(s).strip() != 'nan'
    ])
print(f"   Total subjects: {len(subjects)}")
print(f"   Subjects: {', '.join(sorted(subjects))}")

print("\n5. FACULTY LOAD ANALYSIS")
print("-" * 80)
faculty_load_issues = []
for idx, row in faculty_df.iterrows():
    fac_id = str(row['Fac_id']).strip()
    name = str(row['Name of the Faculty']).strip()
    prescribed = row.get('Prescribed Load', 0)
    total_load = 0
    
    for i in range(1, 6):
        sec_col = f'Section-{i}'
        sub_col = f'Subject-{i} ' if i == 1 or i == 3 else f'Subject-{i}'
        l_col = 'L' if i == 1 else 'L'
        t_col = 'T' if i == 1 else 'T'
        p_col = 'P' if i == 1 else 'P'
        
        if pd.notna(row.get(sec_col)) and pd.notna(row.get(sub_col)):
            try:
                l = int(row.get(l_col, 0) or 0)
                t = int(row.get(t_col, 0) or 0)
                p = int(row.get(p_col, 0) or 0)
                total_load += l + t + (p * 2)
            except:
                pass
    
    if prescribed > 0 and total_load > prescribed:
        faculty_load_issues.append((fac_id, name, prescribed, total_load, total_load - prescribed))

if faculty_load_issues:
    print(f"   WARNING: {len(faculty_load_issues)} faculty exceed prescribed load")
    print(f"   OK: {total_faculty - len(faculty_load_issues)} faculty within limits")
    print("\n   Top overloaded faculty:")
    sorted_issues = sorted(faculty_load_issues, key=lambda x: x[4], reverse=True)
    for fac_id, name, prescribed, actual, excess in sorted_issues[:10]:
        print(f"      {fac_id:3s} ({name[:30]:30s}): {prescribed:2d}h -> {actual:2d}h (+{excess:2d}h)")
    print("\n   RECOMMENDATION: Update 'Prescribed Load' values to match actual loads")
else:
    print("   OK: All faculty loads are within prescribed limits")

print("\n6. READINESS CHECK")
print("-" * 80)
all_ok = True
if len(matching) != len(sections_faculty):
    print("   [X] Section ID mismatch")
    all_ok = False
else:
    print("   [OK] Section IDs match perfectly")

if faculty_load_issues:
    print("   [X] Faculty overloads detected")
    all_ok = False
else:
    print("   [OK] All faculty loads within limits")

if all_ok:
    print("\n" + "=" * 80)
    print("STATUS: READY FOR TIMETABLE GENERATION")
    print("=" * 80)
    print("\nAll input files are validated and ready!")
    print("You can proceed with timetable generation using:")
    print("  - Faculty file: final-retrieval data/2ndY- 2-2.csv")
    print("  - Day worksheet: final-retrieval data/2-updated_datewise.csv (section-specific)")
    print("  - Standard day: final-retrieval data/day_worksheet3.csv (optional)")
else:
    print("\n" + "=" * 80)
    print("STATUS: ISSUES DETECTED - REVIEW REQUIRED")
    print("=" * 80)
    print("\nPlease address the issues above before generating timetable.")

print("=" * 80)

