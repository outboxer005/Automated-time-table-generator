# Streamlit App Guide

## Starting the App

```bash
cd c:/time_table/ATS-project
streamlit run src/app_streamlit.py
```

The app will open in your browser at `http://localhost:8501`

---

## Features

### 🚀 Generator Page (Main Page)
**Clean interface for generating new timetables**

#### Upload Files:
1. **Required:**
   - Faculty Data CSV (consolidated format)
   - Day Worksheet CSV
2. **Optional:**
   - Rooms CSV (for room assignment)
   - P1 Priority Courses CSV
   - Section-Specific Day Worksheet CSV (period freezing)

#### Solver Settings:
- Time limit (default: 600 seconds)
- Optimize gaps (minimize free periods within days)

#### After Generation:
- View results in tabs: Sections, Faculty, Rooms, Availability, Verification
- Auto-exports to timestamped folder in `outputs/timetable_YYYYMMDD_HHMMSS/`

---

### 📚 History Page
**Browse all previously generated timetables**

- Lists all timetables from `outputs/` directory
- Sorted by generation time (newest first)
- Tabbed interface:
  - **Master** - all sections combined
  - **Sections** - individual section timetables with color coding
  - **Faculty** - individual faculty schedules
  - **Rooms** - room utilization schedules
  - **Files** - list of all exported CSV files

---

## Navigation

Two buttons in the sidebar:
- **🚀 Generator** - go to main generation page
- **📚 History** - browse past timetables

---

## New Features (March 2026)

### ✅ Home Room System
Every section gets a dedicated "home room":
- **Sections 1-N** (with classroom homes):
  - Lectures/tutorials → always in home room
  - Lab sessions → travel to any available lab room
- **Sections N+1-M** (with lab homes):
  - ALL sessions (lectures + labs) → stay in home lab room
  - No movement needed!

### ✅ Room Deduplication Fix
- Fixed duplicate room IDs in `rooms.csv`
- Floor 4 rooms: N401-N419
- Floor 3 rooms: N301-N319
- Total: 38 unique rooms (was 19 before)

### ✅ Hard Room Constraints
- Lectures/tutorials MUST use home room (not optional anymore)
- Lab sessions with lab home MUST stay in lab home
- Students always know which room to go to!

---

## Tips

1. **First time using?** Start on the Generator page, upload your files, and click "Generate Timetable"
2. **Want to see past results?** Switch to History page anytime
3. **Lost a timetable?** Check History page - all generations are auto-saved with timestamps
4. **Need to compare timetables?** Open History in a new browser tab while keeping Generator open

---

## Folder Structure

```
outputs/
├── timetable_20260315_141637/
│   ├── master_timetable.csv
│   ├── sections_timetable.csv
│   ├── faculty_timetable.csv
│   ├── rooms_timetable.csv
│   ├── available_rooms.csv
│   ├── available_lecturers.csv
│   ├── faculty_assignments_verification.csv
│   ├── sections_individual/
│   │   ├── section_2A1.csv
│   │   ├── section_2A2.csv
│   │   └── ...
│   ├── faculty_individual/
│   │   ├── faculty_VU001.csv
│   │   └── ...
│   └── rooms_individual/
│       ├── room_N401.csv
│       └── ...
├── timetable_20260316_000207/
│   └── ...
└── ...
```

Each timestamped folder contains a complete timetable export.
