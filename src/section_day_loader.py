#!/usr/bin/env python3
"""
Section-Specific Day Worksheet Loader
Loads day worksheets where each section has its own available periods.

Format:
section_id,period1,period2,...,periodN
monday,value1,value2,...,valueN
tuesday,value1,value2,...,valueN
...
(repeat for each section)
"""

import os
from collections import defaultdict
from typing import Dict, List, Tuple

import pandas as pd

try:
    from .models import ProblemData, DayPeriod
except ImportError:
    from models import ProblemData, DayPeriod


def load_section_specific_day_worksheet(file_path: str) -> Dict[str, List[DayPeriod]]:
    """
    Load section-specific day worksheet.
    
    Expected format:
    - First row: section_id, period1, period2, ..., periodN
    - Following rows: day_name, value1, value2, ..., valueN
      where value is 1 if period is available, 0 if not available (or blank)
    - Pattern repeats for each section
    
    Returns: Dict[section_id, List[DayPeriod]]
    """
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"Day worksheet file not found: {file_path}")
    
    # Read the CSV file
    df = pd.read_csv(file_path, header=None)
    
    section_day_periods: Dict[str, List[DayPeriod]] = {}
    day_name_to_index = {
        "Monday": 0, "Tuesday": 1, "Wednesday": 2, 
        "Thursday": 3, "Friday": 4, "Saturday": 5, "Sunday": 6
    }
    
    i = 0
    while i < len(df):
        # Check if this row starts a new section
        first_col = str(df.iloc[i, 0]).strip()
        
        # If it looks like a section ID (not a day name), it's a section header
        if first_col.lower() not in [d.lower() for d in day_name_to_index.keys()]:
            section_id = first_col
            # Get period numbers from header row (skip first column which is section_id)
            period_numbers = []
            for col_idx in range(1, len(df.columns)):
                val = df.iloc[i, col_idx]
                if pd.notna(val):
                    val_str = str(val).strip()
                    # Try to extract period number from strings like "period1", "period2", or just "1", "2"
                    period_num = None
                    try:
                        # First try direct integer conversion
                        period_num = int(val_str)
                    except (ValueError, TypeError):
                        # Try to extract number from strings like "period1", "period2", etc.
                        import re
                        match = re.search(r'(\d+)', val_str)
                        if match:
                            period_num = int(match.group(1))
                    
                    if period_num is not None:
                        period_numbers.append(period_num)
                    else:
                        # If we can't parse, stop reading periods
                        break
            
            if not period_numbers:
                i += 1
                continue
            
            # Now read day rows for this section
            section_periods: List[DayPeriod] = []
            i += 1
            
            while i < len(df):
                day_name = str(df.iloc[i, 0]).strip()
                day_name_lower = day_name.lower()
                
                # Check if this is a day name
                day_index = None
                for dname, didx in day_name_to_index.items():
                    if dname.lower() == day_name_lower:
                        day_index = didx
                        break
                
                # If not a day name, we've reached the next section
                if day_index is None:
                    break
                
                # Read availability values for each period
                for period_idx, period_num in enumerate(period_numbers):
                    if period_idx + 1 < len(df.columns):
                        val = df.iloc[i, period_idx + 1]
                        # Value is 1 if available, 0 or blank if not available
                        is_available = False
                        if pd.notna(val):
                            try:
                                is_available = int(val) == 1
                            except (ValueError, TypeError):
                                is_available = str(val).strip().lower() in ['1', 'true', 'yes', 'y']
                        
                        # Only add if available (value is 1)
                        # Periods with value 0 are not available and should not be included
                        if is_available:
                            section_periods.append(DayPeriod(
                                day_index=day_index,
                                day_name=day_name,
                                period_index=period_num,
                                is_break=False
                            ))
                
                i += 1
            
            # Store periods for this section
            if section_periods:
                section_day_periods[section_id] = section_periods
        else:
            # Skip rows that don't match expected format
            i += 1
    
    print(f"Loaded day worksheets for {len(section_day_periods)} sections")
    for section_id, periods in section_day_periods.items():
        print(f"   {section_id}: {len(periods)} available periods")
    
    return section_day_periods


def load_final_format_with_section_days(
    directory_path: str, 
    faculty_file: str, 
    day_file: str, 
    rooms_file: str = None,
    use_section_specific_days: bool = False
) -> ProblemData:
    """
    Load problem data with optional section-specific day worksheets.
    
    If use_section_specific_days is True, day_file should be in the section-specific format.
    Otherwise, it uses the standard global day worksheet format.
    """
    from final_format_loader import load_final_format_data, _parse_consolidated_data
    
    # Load faculty data
    if not os.path.exists(faculty_file):
        raise FileNotFoundError(f"Faculty file not found: {faculty_file}")
    
    df_faculty_raw = pd.read_csv(faculty_file)
    courses, sections, faculty, section_requirements, faculty_courses = _parse_consolidated_data(df_faculty_raw)
    
    # Load day worksheet
    if not os.path.exists(day_file):
        raise FileNotFoundError(f"Day worksheet file not found: {day_file}")
    
    section_day_periods = None
    day_periods = []
    
    if use_section_specific_days:
        # Load section-specific day worksheet
        section_day_periods = load_section_specific_day_worksheet(day_file)
        
        # Build global day_periods from all section periods (union of all periods)
        all_periods_set = set()
        for periods in section_day_periods.values():
            for period in periods:
                all_periods_set.add((period.day_index, period.day_name, period.period_index, period.is_break))
        
        for day_idx, day_name, period_idx, is_break in sorted(all_periods_set):
            day_periods.append(DayPeriod(
                day_index=day_idx,
                day_name=day_name,
                period_index=period_idx,
                is_break=is_break
            ))
    else:
        # Load standard global day worksheet
        df_days = pd.read_csv(day_file)
        day_name_to_index = {"Monday": 0, "Tuesday": 1, "Wednesday": 2, "Thursday": 3, "Friday": 4, "Saturday": 5}
        
        for _, row in df_days.iterrows():
            day_name = str(row["day_name"]).strip()
            day_index = day_name_to_index.get(day_name, 0)
            
            day_periods.append(DayPeriod(
                day_index=day_index,
                day_name=day_name,
                period_index=int(row["period_index"]),
                is_break=bool(int(row["is_break"]))
            ))
    
    # Load rooms if provided
    rooms = None
    if rooms_file and os.path.exists(rooms_file):
        from models import Room
        df_rooms = pd.read_csv(rooms_file)
        rooms = []
        for _, row in df_rooms.iterrows():
            rooms.append(Room(
                room_id=str(row["room_id"]).strip(),
                room_name=str(row["room_name"]).strip(),
                capacity=int(row["capacity"]),
                is_lab=bool(int(row["is_lab"]))
            ))
        print(f"✅ Loaded {len(rooms)} rooms for assignment")
    else:
        print("🚫 No room assignment - rooms set to None")
    
    return ProblemData(
        day_periods=day_periods,
        sections=sections,
        faculty=faculty,
        courses=courses,
        section_requirements=section_requirements,
        faculty_courses=faculty_courses,
        rooms=rooms,
        section_day_periods=section_day_periods
    )

