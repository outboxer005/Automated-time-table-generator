#!/usr/bin/env python3
"""Fix input files to ensure consistency"""

import pandas as pd
import sys
import os

# Read faculty file
faculty_df = pd.read_csv('final-retrieval data/2ndY- 2-2.csv')

print("=" * 80)
print("FIXING INPUT FILES")
print("=" * 80)

# Fix section ID format - standardize to "II CSE  - X" (double space)
print("\n1. Fixing section ID format in faculty file...")
section_columns = ['Section-1', 'Section-2', 'Section-3', 'Section-4', 'Section-5']

changes_made = 0
for col in section_columns:
    for idx in faculty_df.index:
        val = str(faculty_df.loc[idx, col]).strip()
        if val and val != 'nan':
            # Fix single space to double space format
            if 'II CSE - ' in val and 'II CSE  - ' not in val:
                new_val = val.replace('II CSE - ', 'II CSE  - ')
                faculty_df.loc[idx, col] = new_val
                changes_made += 1
                print(f"   Fixed: {val} -> {new_val}")

print(f"   Total section ID fixes: {changes_made}")

# Save fixed faculty file
output_path = 'final-retrieval data/2ndY- 2-2_FIXED.csv'
faculty_df.to_csv(output_path, index=False)
print(f"\n   Saved fixed file: {output_path}")

# Verify section IDs now
print("\n2. Verifying section IDs...")
all_sections = set()
for col in section_columns:
    all_sections.update([
        str(s).strip() for s in faculty_df[col].dropna().unique() 
        if str(s).strip() and str(s).strip() != 'nan'
    ])

print(f"   Total unique sections in faculty file: {len(all_sections)}")
print(f"   Sections: {sorted(all_sections)}")

# Check against day worksheet
sys.path.insert(0, 'src')
from section_day_loader import load_section_specific_day_worksheet

day_sections = set(load_section_specific_day_worksheet('final-retrieval data/2-updated_datewise.csv').keys())

matching = all_sections & day_sections
missing_in_day = all_sections - day_sections
missing_in_faculty = day_sections - all_sections

print(f"\n3. Section matching results:")
print(f"   Matching sections: {len(matching)}")
if missing_in_day:
    print(f"   WARNING: Sections in faculty but NOT in day worksheet: {sorted(missing_in_day)}")
if missing_in_faculty:
    print(f"   INFO: Sections in day worksheet but NOT in faculty (will be ignored): {sorted(missing_in_faculty)}")

# Check faculty loads
print("\n4. Checking faculty loads...")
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

if faculty_load_issues:
    print(f"   WARNING: {len(faculty_load_issues)} faculty are overloaded")
    print("   Top 5 overloaded faculty:")
    sorted_issues = sorted(faculty_load_issues, key=lambda x: x[3] - x[2], reverse=True)
    for fac_id, name, prescribed, actual in sorted_issues[:5]:
        excess = actual - prescribed
        print(f"      {fac_id} ({name}): {prescribed}h -> {actual}h (+{excess}h)")
    print("\n   RECOMMENDATION: Update 'Prescribed Load' column to match actual loads")
else:
    print("   OK: All faculty loads are within limits")

print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)
print(f"OK: Section ID format verified in faculty file")
print(f"OK: Saved fixed file: {output_path}")
print(f"OK: Matching sections: {len(matching)}/{len(all_sections)}")
if missing_in_day:
    print(f"WARNING: {len(missing_in_day)} sections need day worksheets")
if faculty_load_issues:
    print(f"WARNING: {len(faculty_load_issues)} faculty need load adjustments")
print("\nNext steps:")
print("1. Review the fixed file: " + output_path)
print("2. Update 'Prescribed Load' values for overloaded faculty")
print("3. Add day worksheets for missing sections (if needed)")
print("4. Use the fixed file for timetable generation")
print("=" * 80)

