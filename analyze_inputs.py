#!/usr/bin/env python3
"""Analyze input files for timetable generation"""

import pandas as pd
from collections import defaultdict
import sys
import os

sys.path.insert(0, 'src')
from section_day_loader import load_section_specific_day_worksheet

# Read faculty file
faculty_df = pd.read_csv('final-retrieval data/2ndY- 2-2.csv')

# Extract sections from faculty file
sections_faculty = set()
subjects = set()
faculty_ids = set()

for col in ['Section-1', 'Section-2', 'Section-3', 'Section-4', 'Section-5']:
    sections_faculty.update([
        str(s).strip() for s in faculty_df[col].dropna().unique() 
        if str(s).strip() and str(s).strip() != 'nan'
    ])

for col in ['Subject-1 ', 'Subject-2', 'Subject-3 ', 'Subject-4', 'Subject-5']:
    subjects.update([
        str(s).strip() for s in faculty_df[col].dropna().unique() 
        if str(s).strip() and str(s).strip() != 'nan'
    ])

faculty_ids.update([str(f).strip() for f in faculty_df['Fac_id'].dropna().unique()])

# Load section-specific day worksheet
day_sections_dict = load_section_specific_day_worksheet('final-retrieval data/2-updated_datewise.csv')
day_sections = set(day_sections_dict.keys())

# Read standard day worksheet
standard_day_df = pd.read_csv('final-retrieval data/day_worksheet3.csv')

# Analyze section-subject assignments
section_subjects = defaultdict(set)
for _, row in faculty_df.iterrows():
    for i in range(1, 6):
        sec_col = f'Section-{i}'
        sub_col = f'Subject-{i} ' if i == 1 or i == 3 else f'Subject-{i}'
        if pd.notna(row.get(sec_col)) and pd.notna(row.get(sub_col)):
            sec = str(row[sec_col]).strip()
            sub = str(row[sub_col]).strip()
            if sec and sub and sec != 'nan' and sub != 'nan':
                section_subjects[sec].add(sub)

# Check faculty loads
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
                total_load += l + t + (p * 2)  # P is 2-hour blocks
            except:
                pass
    
    if prescribed > 0 and total_load > prescribed:
        faculty_load_issues.append((fac_id, name, prescribed, total_load))

# Print report
print("=" * 80)
print("INPUT FILES ANALYSIS REPORT")
print("=" * 80)

print("\n1. FACULTY ASSIGNMENT FILE (2ndY- 2-2.csv)")
print("-" * 80)
print(f"   Total Faculty: {len(faculty_ids)}")
print(f"   Total Sections: {len(sections_faculty)}")
print(f"   Total Subjects: {len(subjects)}")
print(f"\n   Sections in faculty file: {sorted(sections_faculty)}")
print(f"\n   Subjects: {sorted(subjects)}")

print("\n2. SECTION-SPECIFIC DAY WORKSHEET (2-updated_datewise.csv)")
print("-" * 80)
print(f"   Total Sections: {len(day_sections)}")
print(f"   Sections: {sorted(day_sections)}")
print(f"\n   Available periods per section: {len(day_sections_dict[list(day_sections)[0]])} periods")

print("\n3. STANDARD DAY WORKSHEET (day_worksheet3.csv)")
print("-" * 80)
print(f"   Total periods: {len(standard_day_df)}")
print(f"   Days: {sorted(standard_day_df['day_name'].unique())}")
periods_per_day = standard_day_df.groupby('day_name').size().to_dict()
print(f"   Periods per day: {periods_per_day}")
break_periods = sorted(standard_day_df[standard_day_df['is_break'] == 1]['period_index'].unique())
print(f"   Break periods: {break_periods}")

print("\n4. SECTION ID MATCHING")
print("-" * 80)
matching = sections_faculty & day_sections
missing_in_day = sections_faculty - day_sections
missing_in_faculty = day_sections - sections_faculty

print(f"   Matching sections: {len(matching)}")
if matching:
    print(f"   {sorted(matching)}")

if missing_in_day:
    print(f"\n   WARNING: Sections in faculty file but NOT in day worksheet: {sorted(missing_in_day)}")

if missing_in_faculty:
    print(f"\n   WARNING: Sections in day worksheet but NOT in faculty file: {sorted(missing_in_faculty)}")

print("\n5. SECTION-SUBJECT ASSIGNMENTS")
print("-" * 80)
for sec in sorted(section_subjects.keys()):
    print(f"   {sec}: {sorted(section_subjects[sec])}")

print("\n6. FACULTY LOAD CHECK")
print("-" * 80)
if faculty_load_issues:
    print(f"   WARNING: Found {len(faculty_load_issues)} faculty with overload:")
    for fac_id, name, prescribed, actual in faculty_load_issues:
        print(f"      {fac_id} ({name}): Prescribed={prescribed}, Actual={actual} hours")
else:
    print("   ✓ All faculty loads are within prescribed limits")

print("\n7. SUMMARY & RECOMMENDATIONS")
print("-" * 80)

issues_found = []
if missing_in_day:
    issues_found.append(f"Missing {len(missing_in_day)} sections in day worksheet")
if missing_in_faculty:
    issues_found.append(f"Missing {len(missing_in_faculty)} sections in faculty file")
if faculty_load_issues:
    issues_found.append(f"{len(faculty_load_issues)} faculty overloaded")

if issues_found:
    print("   WARNING: ISSUES FOUND:")
    for issue in issues_found:
        print(f"      - {issue}")
    print("\n   ACTION REQUIRED:")
    if missing_in_day or missing_in_faculty:
        print("      - Fix section ID mismatches between faculty file and day worksheet")
        print("      - Section IDs must match exactly (including spaces)")
    if faculty_load_issues:
        print("      - Adjust faculty prescribed loads or reduce assignments")
else:
    print("   OK: All checks passed! Files are ready for timetable generation.")

print("\n" + "=" * 80)

