from __future__ import annotations
import csv
import io
import os
import shutil
import tempfile
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st

# Helper functions to add light background colors per subject in section schedules
_LIGHT_COLORS = [
    "#e6f7ff",  # light blue
    "#e8f5e9",  # light green
    "#fff9c4",  # light yellow
    "#fff3e0",  # light orange
    "#f3e5f5",  # light purple
    "#fce4ec",  # light pink
    "#e0f7fa",  # light cyan
    "#f1f8e9",  # light lime
    "#ffe0f7",  # extra light magenta
    "#e0f2f1",  # teal tint
    "#ede7f6",  # lavender
    "#fffde7",  # pale cream
    "#e3f2fd",  # sky tint
    "#f9fbe7",  # lemon tint
    "#fce4ec",  # rose tint
    "#e8eaf6",  # indigo tint
]


def _course_id_from_cell(value: str) -> str:
    """Extract course/subject id from a cell label like 'CSE101 (FAC1) [lecture] @N401'.

    Returns empty string for BREAK/summary/free cells.
    """
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if not v or v == "BREAK" or v.startswith("Total Hours/Week"):
        return ""
    # Course id is the first token before space/"("
    for sep in [" ", "("]:
        if sep in v:
            return v.split(sep, 1)[0].strip()
    return v


def style_section_grid(df: pd.DataFrame) -> pd.io.formats.style.Styler:
    """Return a Styler with light background colors per course id for section timetable.

    Within a single section grid, each distinct course gets its own color.
    """

    # Collect distinct course IDs in appearance order
    course_ids = []
    for val in df.to_numpy().ravel().tolist():
        cid = _course_id_from_cell(val)
        if cid and cid not in course_ids:
            course_ids.append(cid)

    # Build deterministic mapping: course_id -> color (per section grid)
    color_map = {}
    if course_ids:
        num_colors = len(_LIGHT_COLORS)
        for idx, cid in enumerate(course_ids):
            color_map[cid] = _LIGHT_COLORS[idx % num_colors]

    def _color_cell(val: str) -> str:
        cid = _course_id_from_cell(val)
        if not cid:
            # keep default background for breaks/empty/summary
            return ""
        color = color_map.get(cid)
        if not color:
            return ""
        return f"background-color: {color}"

    return df.style.applymap(_color_cell)


def _parse_int(value: str) -> int:
    v = (value or "").strip()
    if not v:
        return 0
    try:
        return int(float(v))
    except ValueError:
        return 0


def build_section_assignment_summary(csv_bytes: bytes) -> Dict[str, List[Dict[str, str]]]:
    """Parse Final Data Format CSV and return section-wise assignment summaries."""
    sections: Dict[str, List[Dict[str, str]]] = {}
    if not csv_bytes:
        return sections

    text_stream = io.StringIO(csv_bytes.decode("utf-8"))
    reader = csv.reader(text_stream)
    next(reader, None)  # skip header

    for row in reader:
        if not row or not str(row[0]).strip():
            continue
        faculty_id = str(row[0]).strip()
        faculty_name = str(row[1]).strip()
        idx = 3
        while idx + 4 < len(row):
            section_id = str(row[idx]).strip()
            subject = str(row[idx + 1]).strip()
            L = _parse_int(row[idx + 2])
            T = _parse_int(row[idx + 3])
            P = _parse_int(row[idx + 4])
            if section_id and subject and (L or T or P):
                entry = {
                    "Faculty ID": faculty_id,
                    "Faculty Name": faculty_name,
                    "Subject": subject,
                    "L": L,
                    "T": T,
                    "P": P,
                }
                sections.setdefault(section_id, []).append(entry)
            idx += 5
    return sections


def _section_sort_key(section_id: str) -> Tuple[int, str]:
    """Sort sections in natural order like 3A1, 3A2, ..., 3A19."""
    if not section_id:
        return (0, "")
    digits = "".join(ch for ch in section_id if ch.isdigit())
    letters = "".join(ch for ch in section_id if not ch.isdigit())
    num = int(digits) if digits.isdigit() else 0
    return (num, letters)


def _format_component_string(row: Dict[str, int]) -> str:
    parts = []
    if row["L"]:
        parts.append(f"L={row['L']}")
    if row["T"]:
        parts.append(f"T={row['T']}")
    if row["P"]:
        parts.append(f"P={row['P']}")
    return ", ".join(parts) if parts else "No load"


try:















    
    from .exporter import build_availability_grid, build_faculty_assignment_structure, build_grids_by_faculty, build_grids_by_room, build_grids_by_section, export_all
    from .feasibility import pre_solve_feasibility_check
    from .loader import load_problem_from_directory
    from .timetable_solver import solve
except ImportError:
    # Allow running via `streamlit run src/app_streamlit.py` (script mode)
    from exporter import build_availability_grid, build_faculty_assignment_structure, build_grids_by_faculty, build_grids_by_room, build_grids_by_section, export_all
    from feasibility import pre_solve_feasibility_check
    from loader import load_problem_from_directory
    from timetable_solver import solve


st.set_page_config(page_title="Automatic Timetable Generator", layout="wide")

st.title("Automatic Timetable Generator")
st.caption("Load CSV inputs, validate constraints, solve, and preview/export timetables.")


def run_solver_ui(faculty_file: str, day_file: str, rooms_file: str, time_limit: int, optimize_gaps: bool, section_specific_day_file: str = None, p1_courses_file: str = None) -> None:
    with st.spinner("Loading inputs and checking feasibility..."):
        problem = load_problem_from_directory("", faculty_file=faculty_file, day_file=day_file, rooms_file=rooms_file, section_specific_day_file=section_specific_day_file, p1_courses_file=p1_courses_file)
        report = pre_solve_feasibility_check(problem)
    if not report.ok():
        st.error("Feasibility errors detected. Please fix the issues below:")
        for e in report.errors:
            st.write(f"- {e}")
        if report.warnings:
            with st.expander("Warnings"):
                for w in report.warnings:
                    st.write(f"- {w}")
        return
    else:
        if report.warnings:
            st.warning("Feasibility warnings present. Review details below.")
            with st.expander("Warnings"):
                for w in report.warnings:
                    st.write(f"- {w}")

    # Progress reporting - simplified to avoid UI blocking during solving
    progress_messages = []
    
    def progress_callback(message: str):
        # Just collect messages - don't update UI during solving to avoid blocking
        progress_messages.append(message)
        # Print to console for debugging (non-blocking)
        print(f"[Solver] {message}")
    
    status_text = st.empty()
    try:
        status_text.info("⏳ Solving timetable (this may take several minutes for large problems)...")
        
        # Call solver with error handling
        try:
            result = solve(problem, time_limit_sec=time_limit, optimize_gaps=optimize_gaps, progress_callback=progress_callback)
        except KeyboardInterrupt:
            status_text.empty()
            st.warning("⚠️ Solver was interrupted")
            return
        except Exception as solve_error:
            status_text.empty()
            st.error(f"❌ Solver error: {str(solve_error)}")
            import traceback
            error_trace = traceback.format_exc()
            with st.expander("Solver Error Details"):
                st.code(error_trace)
            print(f"SOLVER EXCEPTION: {solve_error}")
            print(error_trace)
            return
        
        status_text.empty()
        
    except Exception as e:
        status_text.empty()
        st.error(f"❌ Error during timetable generation: {str(e)}")
        import traceback
        error_trace = traceback.format_exc()
        with st.expander("Error Details"):
            st.code(error_trace)
        print(f"MAIN EXCEPTION: {e}")
        print(error_trace)
        return
    
    # Show progress messages after solving completes
    if progress_messages:
        with st.expander("Solver Progress Messages"):
            for msg in progress_messages[-10:]:  # Show last 10 messages
                st.text(msg)

    if result.status == "INFEASIBLE":
        st.error("Solver could not find a feasible timetable within the time limit.")
        return

    st.success(f"Solver status: {result.status}")
    
    # Auto-export to timestamped folder after successful generation
    timestamped_dir = None
    try:
        from .exporter import export_all, create_timestamped_output_dir
    except ImportError:
        from exporter import export_all, create_timestamped_output_dir
    
    try:
        with st.spinner("Auto-exporting results to timestamped folder..."):
            timestamped_dir = create_timestamped_output_dir("outputs")
            export_all(result, timestamped_dir, problem=problem)
            st.success(f"✅ Results automatically exported to: {timestamped_dir}")
            st.info(f"📁 Export location: `{os.path.abspath(timestamped_dir)}`")
    except Exception as e:
        st.warning(f"⚠️ Auto-export failed: {e}. You can manually export using the Export Files tab.")
        import traceback
        st.code(traceback.format_exc())

    # Build grids for preview
    sections_grids = build_grids_by_section(result)
    faculty_grids = build_grids_by_faculty(result)
    room_grids = build_grids_by_room(result)
    
    # Build availability grids
    avail_rooms_grid = None
    avail_faculty_grid = None
    if result.available_rooms:
        avail_rooms_grid = build_availability_grid(result, resource_type="rooms")
    if result.available_faculty:
        avail_faculty_grid = build_availability_grid(result, resource_type="faculty")
    
    # Build faculty assignment verification
    faculty_assignments_df = None
    try:
        faculty_assignments_df = build_faculty_assignment_structure(result, problem)
    except Exception as e:
        st.warning(f"Could not build faculty assignment verification: {e}")

    tabs = st.tabs([
        "Sections",
        "Faculty",
        "Rooms",
        "Available Rooms",
        "Available Lecturers",
        "Section Assignments",
        "Assignment Verification",
        "Export Files",
        "History",
    ])

    with tabs[0]:
        st.subheader("Sections")
        if room_grids:
            st.caption("📅 Schedule includes room assignments (@Room)")
        else:
            st.caption("📅 Schedule without room assignments (no rooms file provided)")
        for sid in sorted(sections_grids.keys(), key=_section_sort_key):
            df = sections_grids[sid]
            st.markdown(f"**Section {sid}**")
            styled_df = style_section_grid(df)
            st.dataframe(styled_df, use_container_width=True)
            if section_assignments and sid in section_assignments:
                entries = section_assignments[sid]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.caption("Faculty assignments for this section")
                st.dataframe(display_df, use_container_width=True)

    faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}

    with tabs[1]:
        st.subheader("Faculty Schedules")
        if room_grids:
            st.caption("👨‍🏫 Schedule includes room assignments (@Room)")
        else:
            st.caption("👨‍🏫 Schedule without room assignments (no rooms file provided)")
        for fid, df in faculty_grids.items():
            display_name = faculty_name_map.get(fid)
            label = f"{fid} - {display_name}" if display_name else fid
            st.markdown(f"**Faculty {label}**")
            st.dataframe(df, use_container_width=True)
    
    with tabs[2]:
        st.subheader("Room Schedules")
        if room_grids:
            for rid, df in room_grids.items():
                st.markdown(f"**Room {rid}**")
                st.dataframe(df, use_container_width=True)
        else:
            st.info("🏛️ No room schedules - rooms file not provided or no room assignments made")
    
    with tabs[3]:
        st.subheader("Available Rooms Per Timeslot")
        if avail_rooms_grid is not None:
            st.caption("Shows which rooms are free (not assigned) at each time period.")
            st.dataframe(avail_rooms_grid, use_container_width=True)
        else:
            st.info("🏛️ No room availability data - rooms file not provided")
    
    with tabs[4]:
        st.subheader("Available Lecturers Per Timeslot")
        if avail_faculty_grid is not None:
            st.caption("Shows which faculty members are free (not teaching) at each time period.")
            st.dataframe(avail_faculty_grid, use_container_width=True)
        else:
            st.info("No faculty availability data available.")
    
    with tabs[5]:
        st.subheader("Section Assignments")
        if section_assignments:
            for section_id in sorted(section_assignments.keys(), key=_section_sort_key):
                st.markdown(f"**Section {section_id}**")
                entries = section_assignments[section_id]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.dataframe(display_df, use_container_width=True)
        else:
            st.info("Upload the consolidated faculty file to preview assignments.")

    with tabs[6]:
        st.subheader("Faculty Assignment Verification (L, T, P)")
        st.caption("Shows assigned vs scheduled L, T, P for each faculty-section-course combination.")
        if faculty_assignments_df is not None and len(faculty_assignments_df) > 0:
            st.dataframe(faculty_assignments_df, use_container_width=True)
            # Show summary
            total = len(faculty_assignments_df)
            # Check if "Match" column exists before accessing it
            if "Match" in faculty_assignments_df.columns:
                matched = len(faculty_assignments_df[faculty_assignments_df["Match"] == "✓"])
                if total > 0:
                    st.metric("Verification", f"{matched}/{total} assignments match exactly", f"{100*matched//total}%")
            else:
                st.info("Match column not available in verification data.")
        else:
            st.info("Faculty assignment verification not available.")

    with tabs[7]:
        st.subheader("Export")
        st.info("📦 Results are automatically exported after generation to a timestamped folder.")
        st.caption("You can also manually export to a custom location below.")
        
        export_root = st.text_input("Custom output directory (optional)", value="outputs")
        if st.button("Export to custom location", type="primary"):
            try:
                from .exporter import export_all
            except ImportError:
                from exporter import export_all
            os.makedirs(export_root, exist_ok=True)
            export_all(result, export_root, problem=problem)
            st.success(f"Outputs written to: {export_root}")
        
        # Show export summary
        st.markdown("### Export Files Created")
        st.markdown("""
        - **sections_timetable.csv** - All sections' timetables in one file
        - **faculty_timetable.csv** - All faculty timetables in one file
        - **rooms_timetable.csv** - All room timetables in one file
        - **available_rooms.csv** - Available rooms per timeslot
        - **available_lecturers.csv** - Available lecturers per timeslot
        - **master_timetable.csv** - Master view of all sections
        - **faculty_assignments_verification.csv** - L, T, P verification
        """)
    
    # History tab - show previous timetables
    with tabs[8]:
        st.subheader("📚 Timetable History")
        st.caption("View previously generated timetables from the outputs directory")
        
        outputs_dir = "outputs"
        if not os.path.exists(outputs_dir):
            st.info(f"📁 Outputs directory '{outputs_dir}' does not exist yet. Generate a timetable first!")
        else:
            # Find all timestamped timetable directories
            timetable_dirs = []
            try:
                for item in os.listdir(outputs_dir):
                    item_path = os.path.join(outputs_dir, item)
                    if os.path.isdir(item_path) and item.startswith("timetable_"):
                        # Get modification time for sorting
                        mtime = os.path.getmtime(item_path)
                        timetable_dirs.append((item, item_path, mtime))
                
                # Sort by modification time (newest first)
                timetable_dirs.sort(key=lambda x: x[2], reverse=True)
                
                if not timetable_dirs:
                    st.info("📭 No previous timetables found. Generate a timetable to see it here!")
                else:
                    st.success(f"Found {len(timetable_dirs)} previous timetable(s)")
                    
                    # Create selection dropdown
                    dir_options = [f"{name} ({os.path.getmtime(path):.0f})" for name, path, _ in timetable_dirs]
                    selected_idx = st.selectbox(
                        "Select a timetable to view:",
                        range(len(timetable_dirs)),
                        format_func=lambda i: timetable_dirs[i][0] if i < len(timetable_dirs) else "None"
                    )
                    
                    if selected_idx < len(timetable_dirs):
                        selected_dir = timetable_dirs[selected_idx][1]
                        selected_name = timetable_dirs[selected_idx][0]
                        
                        st.markdown(f"### 📂 Viewing: `{selected_name}`")
                        st.caption(f"Path: `{os.path.abspath(selected_dir)}`")
                        
                        # List available files
                        csv_files = [f for f in os.listdir(selected_dir) if f.endswith('.csv')]
                        subdirs = [d for d in os.listdir(selected_dir) if os.path.isdir(os.path.join(selected_dir, d))]
                        
                        if csv_files or subdirs:
                            # Show master timetable if available
                            master_file = os.path.join(selected_dir, "master_timetable.csv")
                            if os.path.exists(master_file):
                                st.markdown("#### Master Timetable")
                                try:
                                    master_df = pd.read_csv(master_file, index_col=0)
                                    st.dataframe(master_df, use_container_width=True)
                                except Exception as e:
                                    st.error(f"Error loading master timetable: {e}")
                            
                            # Show sections timetables
                            sections_dir = os.path.join(selected_dir, "sections_individual")
                            if os.path.isdir(sections_dir):
                                st.markdown("#### Section Timetables")
                                section_files = sorted([f for f in os.listdir(sections_dir) if f.endswith('.csv')])
                                if section_files:
                                    selected_section = st.selectbox("Select a section:", section_files)
                                    section_path = os.path.join(sections_dir, selected_section)
                                    try:
                                        section_df = pd.read_csv(section_path, index_col=0)
                                        styled_df = style_section_grid(section_df)
                                        st.dataframe(styled_df, use_container_width=True)
                                    except Exception as e:
                                        st.error(f"Error loading section timetable: {e}")
                            
                            # Show faculty timetables
                            faculty_dir = os.path.join(selected_dir, "faculty_individual")
                            if os.path.isdir(faculty_dir):
                                st.markdown("#### Faculty Timetables")
                                faculty_files = sorted([f for f in os.listdir(faculty_dir) if f.endswith('.csv')])
                                if faculty_files:
                                    selected_faculty = st.selectbox("Select a faculty:", faculty_files)
                                    faculty_path = os.path.join(faculty_dir, selected_faculty)
                                    try:
                                        faculty_df = pd.read_csv(faculty_path, index_col=0)
                                        st.dataframe(faculty_df, use_container_width=True)
                                    except Exception as e:
                                        st.error(f"Error loading faculty timetable: {e}")
                            
                            # Show available files
                            st.markdown("#### Available Files")
                            st.caption("All CSV files in this timetable directory:")
                            for csv_file in sorted(csv_files):
                                file_path = os.path.join(selected_dir, csv_file)
                                file_size = os.path.getsize(file_path)
                                st.text(f"📄 {csv_file} ({file_size:,} bytes)")
                        else:
                            st.warning("No CSV files found in this directory")
            except Exception as e:
                st.error(f"Error reading outputs directory: {e}")
                import traceback
                with st.expander("Error Details"):
                    st.code(traceback.format_exc())


with st.sidebar:
    st.header(" File Upload Required")
    st.info(" No automatic file loading. All files must be explicitly uploaded.")
    
    # Required file uploads
    st.subheader("Required Files")
    faculty_upload = st.file_uploader("Faculty Data (CSV)", type=["csv"], key="faculty", help="Upload your consolidated faculty assignment file")
    day_upload = st.file_uploader("Day Worksheet (CSV)", type=["csv"], key="day", help="Upload your standard day/period schedule file")
    
    st.subheader("Optional Files")
    rooms_upload = st.file_uploader("Rooms Data (CSV)", type=["csv"], key="rooms", help="Upload your rooms configuration file (optional - no room assignment if not provided)")
    
    st.markdown("---")
    st.subheader("Optional: First Period (P1) Priority Courses")
    st.info("💡 **Optional**: Upload a CSV file to specify which courses should get first period priority. If not provided, default courses will be used.")
    p1_courses_upload = st.file_uploader("P1 Priority Courses (CSV)", type=["csv"], key="p1_courses",
                                        help="OPTIONAL: Upload to customize first period priority courses. Format: course_id,priority_type (required/optional)")
    if p1_courses_upload:
        st.caption("📝 Format: CSV with columns 'course_id' and 'priority_type' (values: 'required' or 'optional')")
        st.caption("   - required: Course MUST get a first period (hard constraint)")
        st.caption("   - optional: Course PREFERS first period (soft preference)")
    
    st.markdown("---")
    st.subheader("Optional: Freeze Periods for Sections")
    st.info("💡 **Optional**: Upload a section-specific day worksheet to freeze certain periods for specific sections. Periods marked as 0 will be frozen (not assigned).")
    section_day_upload = st.file_uploader("Section-Specific Day Worksheet (CSV)", type=["csv"], key="section_day", 
                                         help="OPTIONAL: Upload to freeze specific periods per section. Format: section_id,period1,period2,... then day rows with 1=available, 0=frozen")
    
    # Show file status - rooms now optional
    files_ready = faculty_upload is not None and day_upload is not None
    
    if faculty_upload:
        st.success(f" Faculty file: {faculty_upload.name}")
    else:
        st.error(" Faculty file required")
        
    if day_upload:
        st.success(f" Day worksheet: {day_upload.name}")
    else:
        st.error(" Day worksheet required")
        
    if rooms_upload:
        st.success(f"✅ Rooms file: {rooms_upload.name}")
    else:
        st.info("ℹ️ Rooms file not provided - no room assignment will be performed")
    
    if p1_courses_upload:
        st.success(f"✅ P1 priority courses file: {p1_courses_upload.name}")
    else:
        st.info("ℹ️ P1 priority courses file not provided - will use default courses (OS, DAA, COA, P&S as required; UHV, FSD as optional)")
    
    if section_day_upload:
        st.success(f"✅ Section-specific day worksheet: {section_day_upload.name} (will freeze periods marked as 0)")
    else:
        st.info("ℹ️ Section-specific day worksheet not provided - all sections will use standard day worksheet")
    
    # Solver settings
    st.subheader("Solver Settings")
    time_limit = st.number_input("Time limit (seconds)", min_value=1, max_value=3600, value=600, step=30)
    optimize_gaps = st.checkbox("Optimize gaps (slower)", value=False)
    
    # Run button - only enabled when all files uploaded
    if files_ready:
        run_btn = st.button("🚀 Run Solver", type="primary")
    else:
        st.button("🚀 Run Solver", type="primary", disabled=True)
        st.caption("Upload all required files to enable solver")
        run_btn = False

# Section-wise assignment preview (only when faculty file uploaded)
section_assignments = None
if faculty_upload:
    try:
        section_assignments = build_section_assignment_summary(faculty_upload.getvalue())
    except Exception as exc:
        st.warning(f"Could not build section summary: {exc}")

# History tab - always available to view previous timetables
st.markdown("---")
st.header("📚 Timetable History")
st.caption("View previously generated timetables from the outputs directory")

outputs_dir = "outputs"
if not os.path.exists(outputs_dir):
    st.info(f"📁 Outputs directory '{outputs_dir}' does not exist yet. Generate a timetable first!")
else:
    # Find all timestamped timetable directories
    timetable_dirs = []
    try:
        for item in os.listdir(outputs_dir):
            item_path = os.path.join(outputs_dir, item)
            if os.path.isdir(item_path) and item.startswith("timetable_"):
                # Get modification time for sorting
                mtime = os.path.getmtime(item_path)
                timetable_dirs.append((item, item_path, mtime))
        
        # Sort by modification time (newest first)
        timetable_dirs.sort(key=lambda x: x[2], reverse=True)
        
        if not timetable_dirs:
            st.info("📭 No previous timetables found. Generate a timetable to see it here!")
        else:
            st.success(f"Found {len(timetable_dirs)} previous timetable(s)")
            
            # Create selection dropdown
            selected_idx = st.selectbox(
                "Select a timetable to view:",
                range(len(timetable_dirs)),
                format_func=lambda i: timetable_dirs[i][0] if i < len(timetable_dirs) else "None"
            )
            
            if selected_idx < len(timetable_dirs):
                selected_dir = timetable_dirs[selected_idx][1]
                selected_name = timetable_dirs[selected_idx][0]
                
                st.markdown(f"### 📂 Viewing: `{selected_name}`")
                st.caption(f"Path: `{os.path.abspath(selected_dir)}`")
                
                # List available files
                csv_files = [f for f in os.listdir(selected_dir) if f.endswith('.csv')]
                subdirs = [d for d in os.listdir(selected_dir) if os.path.isdir(os.path.join(selected_dir, d))]
                
                if csv_files or subdirs:
                    # Show master timetable if available
                    master_file = os.path.join(selected_dir, "master_timetable.csv")
                    if os.path.exists(master_file):
                        st.markdown("#### Master Timetable")
                        try:
                            master_df = pd.read_csv(master_file, index_col=0)
                            st.dataframe(master_df, use_container_width=True)
                        except Exception as e:
                            st.error(f"Error loading master timetable: {e}")
                    
                    # Show sections timetables
                    sections_dir = os.path.join(selected_dir, "sections_individual")
                    if os.path.isdir(sections_dir):
                        st.markdown("#### Section Timetables")
                        section_files = sorted([f for f in os.listdir(sections_dir) if f.endswith('.csv')])
                        if section_files:
                            selected_section = st.selectbox("Select a section:", section_files, key="history_section")
                            section_path = os.path.join(sections_dir, selected_section)
                            try:
                                section_df = pd.read_csv(section_path, index_col=0)
                                styled_df = style_section_grid(section_df)
                                st.dataframe(styled_df, use_container_width=True)
                            except Exception as e:
                                st.error(f"Error loading section timetable: {e}")
                    
                    # Show faculty timetables
                    faculty_dir = os.path.join(selected_dir, "faculty_individual")
                    if os.path.isdir(faculty_dir):
                        st.markdown("#### Faculty Timetables")
                        faculty_files = sorted([f for f in os.listdir(faculty_dir) if f.endswith('.csv')])
                        if faculty_files:
                            selected_faculty = st.selectbox("Select a faculty:", faculty_files, key="history_faculty")
                            faculty_path = os.path.join(faculty_dir, selected_faculty)
                            try:
                                faculty_df = pd.read_csv(faculty_path, index_col=0)
                                st.dataframe(faculty_df, use_container_width=True)
                            except Exception as e:
                                st.error(f"Error loading faculty timetable: {e}")
                    
                    # Show available files
                    with st.expander("📋 All Available Files"):
                        st.caption("All CSV files in this timetable directory:")
                        for csv_file in sorted(csv_files):
                            file_path = os.path.join(selected_dir, csv_file)
                            file_size = os.path.getsize(file_path)
                            st.text(f"📄 {csv_file} ({file_size:,} bytes)")
                else:
                    st.warning("No CSV files found in this directory")
    except Exception as e:
        st.error(f"Error reading outputs directory: {e}")
        import traceback
        with st.expander("Error Details"):
            st.code(traceback.format_exc())

# Handle solver execution with uploaded files
if run_btn and files_ready:
    # Save uploaded files temporarily for processing
    import tempfile
    import os
    
    with tempfile.TemporaryDirectory() as temp_dir:
        # Save uploaded files to temporary directory
        faculty_path = os.path.join(temp_dir, faculty_upload.name)
        day_path = os.path.join(temp_dir, day_upload.name)
        
        with open(faculty_path, "wb") as f:
            f.write(faculty_upload.getbuffer())
        with open(day_path, "wb") as f:
            f.write(day_upload.getbuffer())
        
        # Handle optional rooms file
        if rooms_upload:
            rooms_path = os.path.join(temp_dir, rooms_upload.name)
            with open(rooms_path, "wb") as f:
                f.write(rooms_upload.getbuffer())
        else:
            rooms_path = None
        
        # Handle optional section-specific day worksheet
        section_day_path = None
        if section_day_upload:
            section_day_path = os.path.join(temp_dir, section_day_upload.name)
            with open(section_day_path, "wb") as f:
                f.write(section_day_upload.getbuffer())
        
        # Handle optional P1 courses file
        p1_courses_path = None
        if p1_courses_upload:
            p1_courses_path = os.path.join(temp_dir, p1_courses_upload.name)
            with open(p1_courses_path, "wb") as f:
                f.write(p1_courses_upload.getbuffer())
        
        # Run solver with explicit file paths
        run_solver_ui(faculty_path, day_path, rooms_path, int(time_limit), optimize_gaps, section_specific_day_file=section_day_path, p1_courses_file=p1_courses_path)


