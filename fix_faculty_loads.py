#!/usr/bin/env python3
"""Fix faculty prescribed loads to match actual loads"""

import pandas as pd

# Read faculty file
faculty_df = pd.read_csv('final-retrieval data/2ndY- 2-2.csv')

print("=" * 80)
print("FIXING FACULTY PRESCRIBED LOADS")
print("=" * 80)

updates_made = 0
for idx, row in faculty_df.iterrows():
    fac_id = str(row['Fac_id']).strip()
    name = str(row['Name of the Faculty']).strip()
    prescribed = row.get('Prescribed Load', 0)
    total_load = 0
    
    # Calculate actual load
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
    
    # Update if different
    if total_load > 0 and total_load != prescribed:
        old_prescribed = prescribed
        faculty_df.loc[idx, 'Prescribed Load'] = total_load
        updates_made += 1
        print(f"   {fac_id:3s} ({name[:35]:35s}): {old_prescribed:2d}h -> {total_load:2d}h")

print(f"\n   Total updates: {updates_made}")

# Save fixed file
output_path = 'final-retrieval data/2ndY- 2-2_FIXED_LOADS.csv'
faculty_df.to_csv(output_path, index=False)
print(f"\n   Saved fixed file: {output_path}")

print("\n" + "=" * 80)
print("SUMMARY")
print("=" * 80)
print(f"OK: Updated {updates_made} faculty prescribed loads")
print(f"OK: Saved fixed file: {output_path}")
print("\nThe file is now ready for timetable generation!")
print("=" * 80)

