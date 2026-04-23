from __future__ import annotations
import csv
import hmac
import html
import io
import os
import shutil
import tempfile
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st

# Page name constants
_PAGE_LOGIN = "login"
_PAGE_LANDING = "landing"
_PAGE_GENERATOR = "generator"
_PAGE_HISTORY = "history"

# Credentials are read from environment variables.
# Defaults are provided only as a convenience for local development and
# a warning is shown when they are in use.
_DEFAULT_USERNAME = "admin"
_DEFAULT_PASSWORD = "admin"
_APP_USERNAME = os.environ.get("TIMETABLE_USERNAME", _DEFAULT_USERNAME)
_APP_PASSWORD = os.environ.get("TIMETABLE_PASSWORD", _DEFAULT_PASSWORD)
_USING_DEFAULT_CREDENTIALS = (
    _APP_USERNAME == _DEFAULT_USERNAME and _APP_PASSWORD == _DEFAULT_PASSWORD
)

# Outputs directory constant
_OUTPUTS_DIR = "outputs"

# Landing page path – resolved once at module load, relative to this script
_LANDING_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "landingpage.md")

# Helper functions for styling
_LIGHT_COLORS = [
    "#e6f7ff", "#e8f5e9", "#fff9c4", "#fff3e0", "#f3e5f5", "#fce4ec",
    "#e0f7fa", "#f1f8e9", "#ffe0f7", "#e0f2f1", "#ede7f6", "#fffde7",
    "#e3f2fd", "#f9fbe7", "#fce4ec", "#e8eaf6",
]


def _course_id_from_cell(value: str) -> str:
    """Extract course/subject id from a cell label."""
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if not v or v == "BREAK" or v.startswith("Total Hours/Week"):
        return ""
    for sep in [" ", "("]:
        if sep in v:
            return v.split(sep, 1)[0].strip()
    return v


def style_section_grid(df: pd.DataFrame) -> pd.io.formats.style.Styler:
    """Return a Styler with light background colors per course id."""
    course_ids = []
    for val in df.to_numpy().ravel().tolist():
        cid = _course_id_from_cell(val)
        if cid and cid not in course_ids:
            course_ids.append(cid)

    color_map = {}
    if course_ids:
        num_colors = len(_LIGHT_COLORS)
        for idx, cid in enumerate(course_ids):
            color_map[cid] = _LIGHT_COLORS[idx % num_colors]

    def _color_cell(val: str) -> str:
        cid = _course_id_from_cell(val)
        if not cid:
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


@st.cache_data
def build_section_assignment_summary(csv_bytes: bytes) -> Dict[str, List[Dict[str, str]]]:
    """Parse Final Data Format CSV and return section-wise assignment summaries."""
    sections: Dict[str, List[Dict[str, str]]] = {}
    if not csv_bytes:
        return sections

    text_stream = io.StringIO(csv_bytes.decode("utf-8"))
    reader = csv.reader(text_stream)
    next(reader, None)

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
    """Sort sections in natural order."""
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
    from exporter import build_availability_grid, build_faculty_assignment_structure, build_grids_by_faculty, build_grids_by_room, build_grids_by_section, export_all
    from feasibility import pre_solve_feasibility_check
    from loader import load_problem_from_directory
    from timetable_solver import solve


# Page configuration
st.set_page_config(
    page_title="Timetable Generator",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Initialize session state
if 'current_page' not in st.session_state:
    st.session_state.current_page = _PAGE_LANDING
if 'authenticated' not in st.session_state:
    st.session_state.authenticated = False
if 'last_result' not in st.session_state:
    st.session_state.last_result = None
if 'last_problem' not in st.session_state:
    st.session_state.last_problem = None
if 'section_assignments' not in st.session_state:
    st.session_state.section_assignments = None


def show_login_page():
    """Display the login page."""
    st.markdown("<div style='height:8vh'></div>", unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.markdown(
            "<h2 style='text-align:center;'>🔐 Login</h2>",
            unsafe_allow_html=True,
        )
        if _USING_DEFAULT_CREDENTIALS:
            st.warning(
                "⚠️ Default credentials (admin / admin) are in use. "
                "Set the **TIMETABLE_USERNAME** and **TIMETABLE_PASSWORD** "
                "environment variables to use custom credentials.",
                icon="⚠️",
            )
        st.markdown("<div style='height:1vh'></div>", unsafe_allow_html=True)
        with st.form("login_form"):
            username = st.text_input("Username")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Login", use_container_width=True, type="primary")

        if submitted:
            if not username or not password:
                st.error("Username and password are required.")
            else:
                username_ok = hmac.compare_digest(username.encode(), _APP_USERNAME.encode())
                password_ok = hmac.compare_digest(password.encode(), _APP_PASSWORD.encode())
                if username_ok and password_ok:
                    st.session_state.authenticated = True
                    st.session_state.current_page = _PAGE_LANDING
                    st.rerun()
                else:
                    st.error("Invalid username or password. Please try again.")


def show_landing_page():
    """Display the landing page with ASCII art and navigation buttons."""
    ascii_art = ""
    try:
        with open(_LANDING_PATH, "r", encoding="utf-8") as f:
            ascii_art = f.read()
    except OSError:
        ascii_art = "TIMETABLE GENERATOR"

    # Top spacer
    st.markdown("<div style='height:5vh'></div>", unsafe_allow_html=True)

    # ASCII art centered with gradient effect
    _, mid, _ = st.columns([0.5, 5, 0.5])
    with mid:
        st.markdown(
            """
            <div style='
                font-family: "Courier New", monospace;
                white-space: pre;
                font-size: 1.1rem;
                line-height: 1.4;
                background: linear-gradient(135deg, #ff8a00 0%, #ff4e50 45%, #e94057 100%);
                -webkit-background-clip: text;
                -webkit-text-fill-color: transparent;
                background-clip: text;
                text-align: center;
                display: flex;
                justify-content: center;
                align-items: center;
                font-weight: bold;
                letter-spacing: 0.5px;
            '>"""
            f"{html.escape(ascii_art)}"
            """</div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("<div style='height:5vh'></div>", unsafe_allow_html=True)

        # Add button styling
        st.markdown("""
            <style>
            .stButton > button {
                width: 100%;
                height: 55px;
                font-size: 19px;
                font-weight: 600;
                border-radius: 10px;
                transition: all 0.3s ease;
            }
            .stButton > button:hover {
                transform: translateY(-2px);
                box-shadow: 0 4px 12px rgba(0,0,0,0.15);
            }
            </style>
        """, unsafe_allow_html=True)

        # Buttons with proper spacing
        st.markdown("<div style='height:2vh'></div>", unsafe_allow_html=True)
        btn_container = st.columns([1, 3, 3, 1])
        with btn_container[1]:
            if st.button("▶ Generator", use_container_width=True, type="primary"):
                st.session_state.current_page = _PAGE_GENERATOR
                st.rerun()
        with btn_container[2]:
            if st.button("⏱ History", use_container_width=True, type="secondary"):
                st.session_state.current_page = _PAGE_HISTORY
                st.rerun()

        st.markdown("<div style='height:2vh'></div>", unsafe_allow_html=True)
        logout_container = st.columns([1, 3, 3, 1])
        with logout_container[2]:
            if st.button("🚪 Logout", use_container_width=True):
                st.session_state.authenticated = False
                st.session_state.current_page = _PAGE_LOGIN
                st.rerun()


def show_history_page():
    """Display the history page."""
    st.title("Timetable Generation History")

    # Back button
    if st.button("← Back to Home"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()

    st.markdown("---")
    st.caption("Browse and view previously generated timetables")

    outputs_dir = _OUTPUTS_DIR
    if not os.path.exists(outputs_dir):
        st.info(f"No history yet. The outputs directory will be created after your first generation.")
        return

    timetable_dirs = []
    try:
        for item in os.listdir(outputs_dir):
            item_path = os.path.join(outputs_dir, item)
            if os.path.isdir(item_path) and item.startswith("timetable_"):
                mtime = os.path.getmtime(item_path)
                timetable_dirs.append((item, item_path, mtime))

        timetable_dirs.sort(key=lambda x: x[2], reverse=True)

        if not timetable_dirs:
            st.info("No timetables found. Generate your first timetable from the Generator page.")
        else:
            st.success(f"Found {len(timetable_dirs)} previous timetable(s)")

            selected_idx = st.selectbox(
                "Select a timetable to view:",
                range(len(timetable_dirs)),
                format_func=lambda i: timetable_dirs[i][0] if i < len(timetable_dirs) else "None",
                key="history_select"
            )

            if selected_idx is not None and selected_idx < len(timetable_dirs):
                selected_dir = timetable_dirs[selected_idx][1]
                selected_name = timetable_dirs[selected_idx][0]

                st.markdown("---")
                st.markdown(f"### Viewing: {selected_name}")
                st.caption(f"Location: {os.path.abspath(selected_dir)}")

                _entries = os.listdir(selected_dir)
                csv_files = [f for f in _entries if f.endswith('.csv')]
                has_subdirs = any(os.path.isdir(os.path.join(selected_dir, d)) for d in _entries)

                if csv_files or has_subdirs:
                    hist_tabs = st.tabs(["Master", "Sections", "Faculty", "Rooms", "Files"])

                    with hist_tabs[0]:
                        master_file = os.path.join(selected_dir, "master_timetable.csv")
                        if os.path.exists(master_file):
                            st.markdown("#### Master Timetable - All Sections")
                            try:
                                master_df = pd.read_csv(master_file, index_col=0)
                                st.dataframe(master_df, use_container_width=True, height=600)
                            except Exception as e:
                                st.error(f"Error loading master timetable: {e}")
                        else:
                            st.info("Master timetable file not found")

                    with hist_tabs[1]:
                        sections_dir = os.path.join(selected_dir, "sections_individual")
                        if os.path.isdir(sections_dir):
                            st.markdown("#### Individual Section Timetables")
                            section_files = sorted([f for f in os.listdir(sections_dir) if f.endswith('.csv')])
                            if section_files:
                                selected_section = st.selectbox("Select section:", section_files, key="hist_section")
                                section_path = os.path.join(sections_dir, selected_section)
                                try:
                                    section_df = pd.read_csv(section_path, index_col=0)
                                    styled_df = style_section_grid(section_df)
                                    st.dataframe(styled_df, use_container_width=True, height=500)
                                except Exception as e:
                                    st.error(f"Error: {e}")
                            else:
                                st.info("No section files found")
                        else:
                            st.info("No sections directory found")

                    with hist_tabs[2]:
                        faculty_dir = os.path.join(selected_dir, "faculty_individual")
                        if os.path.isdir(faculty_dir):
                            st.markdown("#### Individual Faculty Timetables")
                            faculty_files = sorted([f for f in os.listdir(faculty_dir) if f.endswith('.csv')])
                            if faculty_files:
                                selected_faculty = st.selectbox("Select faculty:", faculty_files, key="hist_faculty")
                                faculty_path = os.path.join(faculty_dir, selected_faculty)
                                try:
                                    faculty_df = pd.read_csv(faculty_path, index_col=0)
                                    st.dataframe(faculty_df, use_container_width=True, height=500)
                                except Exception as e:
                                    st.error(f"Error: {e}")
                            else:
                                st.info("No faculty files found")
                        else:
                            st.info("No faculty directory found")

                    with hist_tabs[3]:
                        rooms_dir = os.path.join(selected_dir, "rooms_individual")
                        if os.path.isdir(rooms_dir):
                            st.markdown("#### Individual Room Schedules")
                            room_files = sorted([f for f in os.listdir(rooms_dir) if f.endswith('.csv')])
                            if room_files:
                                selected_room = st.selectbox("Select room:", room_files, key="hist_room")
                                room_path = os.path.join(rooms_dir, selected_room)
                                try:
                                    room_df = pd.read_csv(room_path, index_col=0)
                                    st.dataframe(room_df, use_container_width=True, height=500)
                                except Exception as e:
                                    st.error(f"Error: {e}")
                            else:
                                st.info("No room files found")
                        else:
                            st.info("No rooms directory found")

                    with hist_tabs[4]:
                        st.markdown("#### All Generated Files")

                        # Key files to highlight
                        key_files = [
                            "master_timetable.csv",
                            "sections_timetable.csv",
                            "faculty_timetable.csv",
                            "rooms_timetable.csv",
                            "faculty_assignments_verification.csv",
                            "available_lecturers.csv",
                            "available_rooms.csv"
                        ]

                        # Show key files first with preview option
                        for key_file in key_files:
                            file_path = os.path.join(selected_dir, key_file)
                            if os.path.exists(file_path):
                                file_size = os.path.getsize(file_path)
                                with st.expander(f"📄 {key_file} ({file_size:,} bytes)"):
                                    try:
                                        df = pd.read_csv(file_path)
                                        st.dataframe(df, use_container_width=True, height=400)
                                    except Exception as e:
                                        st.error(f"Error loading file: {e}")

                        # Show other CSV files
                        other_files = [f for f in sorted(csv_files) if f not in key_files]
                        if other_files:
                            st.markdown("**Other files:**")
                            for csv_file in other_files:
                                file_path = os.path.join(selected_dir, csv_file)
                                file_size = os.path.getsize(file_path)
                                col1, col2 = st.columns([3, 1])
                                with col1:
                                    st.text(f"• {csv_file}")
                                with col2:
                                    st.text(f"{file_size:,} bytes")
                else:
                    st.warning("No CSV files found")
    except Exception as e:
        st.error(f"Error reading outputs directory: {e}")


def run_solver_ui(faculty_file: str, day_file: str, rooms_file: str, time_limit: int,
                  optimize_gaps: bool, section_specific_day_file: str = None,
                  p1_courses_file: str = None) -> None:
    """Run the timetable solver."""
    with st.spinner("Loading inputs and checking feasibility..."):
        problem = load_problem_from_directory(
            "",
            faculty_file=faculty_file,
            day_file=day_file,
            rooms_file=rooms_file,
            section_specific_day_file=section_specific_day_file,
            p1_courses_file=p1_courses_file
        )
        report = pre_solve_feasibility_check(problem)

    if not report.ok():
        st.error("Feasibility errors detected:")
        for e in report.errors:
            st.write(f"• {e}")
        if report.warnings:
            with st.expander("Warnings"):
                for w in report.warnings:
                    st.write(f"• {w}")
        return
    else:
        if report.warnings:
            st.warning("Feasibility warnings present")
            with st.expander("View warnings"):
                for w in report.warnings:
                    st.write(f"• {w}")

    progress_messages = []

    def progress_callback(message: str):
        progress_messages.append(message)
        print(f"[Solver] {message}")

    status_text = st.empty()
    try:
        status_text.info("⟳ Solving timetable (this may take several minutes)...")

        try:
            result = solve(problem, time_limit_sec=time_limit, optimize_gaps=optimize_gaps,
                         progress_callback=progress_callback)
        except KeyboardInterrupt:
            status_text.empty()
            st.warning("Solver was interrupted")
            return
        except Exception as solve_error:
            status_text.empty()
            st.error(f"Solver error: {str(solve_error)}")
            import traceback
            with st.expander("Error details"):
                st.code(traceback.format_exc())
            return

        status_text.empty()

    except Exception as e:
        status_text.empty()
        st.error(f"Error during generation: {str(e)}")
        import traceback
        with st.expander("Error details"):
            st.code(traceback.format_exc())
        return

    if progress_messages:
        with st.expander("Solver progress"):
            for msg in progress_messages[-10:]:
                st.text(msg)

    if result.status == "INFEASIBLE":
        st.error("Solver could not find a feasible timetable within time limit")
        return

    st.success(f"Solver status: {result.status}")

    st.session_state.last_result = result
    st.session_state.last_problem = problem

    try:
        from .exporter import export_all, create_timestamped_output_dir
    except ImportError:
        from exporter import export_all, create_timestamped_output_dir

    try:
        with st.spinner("Exporting results..."):
            timestamped_dir = create_timestamped_output_dir(_OUTPUTS_DIR)
            export_all(result, timestamped_dir, problem=problem)
            st.success(f"Results exported to: {timestamped_dir}")
            st.info(f"Location: {os.path.abspath(timestamped_dir)}")

            # Clean up __pycache__ directories
            src_dir = os.path.dirname(os.path.abspath(__file__))
            pycache_dir = os.path.join(src_dir, "__pycache__")
            if os.path.exists(pycache_dir):
                try:
                    shutil.rmtree(pycache_dir)
                except Exception:
                    pass  # Silently ignore if cleanup fails
    except Exception as e:
        st.warning(f"Export failed: {e}")

    sections_grids = build_grids_by_section(result)
    faculty_grids = build_grids_by_faculty(result)
    room_grids = build_grids_by_room(result)

    avail_rooms_grid = None
    avail_faculty_grid = None
    if result.available_rooms:
        avail_rooms_grid = build_availability_grid(result, resource_type="rooms")
    if result.available_faculty:
        avail_faculty_grid = build_availability_grid(result, resource_type="faculty")

    faculty_assignments_df = None
    try:
        faculty_assignments_df = build_faculty_assignment_structure(result, problem)
    except Exception as e:
        st.warning(f"Could not build verification: {e}")

    tabs = st.tabs([
        "Sections",
        "Faculty",
        "Rooms",
        "Available Rooms",
        "Available Faculty",
        "Assignments",
        "Verification",
        "Export",
    ])

    with tabs[0]:
        st.subheader("Section Timetables")
        if room_grids:
            st.caption("Schedule includes room assignments (@RoomID)")
        for sid in sorted(sections_grids.keys(), key=_section_sort_key):
            df = sections_grids[sid]
            st.markdown(f"**Section {sid}**")
            styled_df = style_section_grid(df)
            st.dataframe(styled_df, use_container_width=True)

            # Display faculty assignments below each section's timetable
            if st.session_state.section_assignments and sid in st.session_state.section_assignments:
                st.markdown(f"*Faculty Assignments for {sid}:*")
                entries = st.session_state.section_assignments[sid]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.dataframe(display_df, use_container_width=True, hide_index=True)
                st.markdown("---")

    faculty_name_map = {f.faculty_id: f.faculty_name for f in problem.faculty}

    with tabs[1]:
        st.subheader("Faculty Schedules")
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
            st.info("No room schedules available")

    with tabs[3]:
        st.subheader("Available Rooms Per Timeslot")
        if avail_rooms_grid is not None:
            st.dataframe(avail_rooms_grid, use_container_width=True)
        else:
            st.info("No room availability data")

    with tabs[4]:
        st.subheader("Available Faculty Per Timeslot")
        if avail_faculty_grid is not None:
            st.dataframe(avail_faculty_grid, use_container_width=True)
        else:
            st.info("No faculty availability data")

    with tabs[5]:
        st.subheader("Section Assignments Summary")
        if st.session_state.section_assignments:
            for section_id in sorted(st.session_state.section_assignments.keys(), key=_section_sort_key):
                st.markdown(f"**Section {section_id}**")
                entries = st.session_state.section_assignments[section_id]
                formatted_rows = []
                for entry in entries:
                    formatted = entry.copy()
                    formatted["Components"] = _format_component_string(entry)
                    formatted_rows.append(formatted)
                display_df = pd.DataFrame(formatted_rows)[
                    ["Faculty ID", "Faculty Name", "Subject", "L", "T", "P", "Components"]
                ]
                st.dataframe(display_df, use_container_width=True)

    with tabs[6]:
        st.subheader("Faculty Assignment Verification")
        if faculty_assignments_df is not None and len(faculty_assignments_df) > 0:
            st.dataframe(faculty_assignments_df, use_container_width=True)
            total = len(faculty_assignments_df)
            if "Match" in faculty_assignments_df.columns:
                matched = len(faculty_assignments_df[faculty_assignments_df["Match"] == "✓"])
                if total > 0:
                    st.metric("Match", f"{matched}/{total}", f"{100*matched//total}%")

    with tabs[7]:
        st.subheader("Export Options")
        st.info("Results are auto-exported to timestamped folder")
        export_root = st.text_input("Custom output directory", value=_OUTPUTS_DIR)
        if st.button("Export to custom location", type="secondary"):
            try:
                from .exporter import export_all
            except ImportError:
                from exporter import export_all
            os.makedirs(export_root, exist_ok=True)
            export_all(result, export_root, problem=problem)
            st.success(f"Exported to: {export_root}")


def show_generator_page():
    """Display the generator page."""
    st.title("Timetable Generator")

    # Back button
    if st.button("← Back to Home"):
        st.session_state.current_page = _PAGE_LANDING
        st.rerun()

    st.markdown("---")

    with st.sidebar:
        st.header("File Upload")

        st.subheader("Required Files")
        faculty_upload = st.file_uploader("Faculty Data (CSV)", type=["csv"], key="faculty")
        day_upload = st.file_uploader("Day Worksheet (CSV)", type=["csv"], key="day")

        st.subheader("Optional Files")
        rooms_upload = st.file_uploader("Rooms (CSV)", type=["csv"], key="rooms")

        st.markdown("---")
        st.subheader("Advanced Options")

        with st.expander("First Period Priority"):
            p1_courses_upload = st.file_uploader("P1 Priority Courses (CSV)", type=["csv"], key="p1")

        with st.expander("Freeze Periods"):
            section_day_upload = st.file_uploader("Section Day Worksheet (CSV)", type=["csv"], key="section_day")

        st.markdown("---")
        st.subheader("Upload Status")
        files_ready = faculty_upload is not None and day_upload is not None

        if faculty_upload:
            st.success(f"Faculty: {faculty_upload.name}")
        else:
            st.error("Faculty file required")

        if day_upload:
            st.success(f"Day worksheet: {day_upload.name}")
        else:
            st.error("Day worksheet required")

        if rooms_upload:
            st.success(f"Rooms: {rooms_upload.name}")
        else:
            st.info("No rooms file")

        st.markdown("---")
        st.subheader("Solver Settings")
        time_limit = st.number_input("Time limit (seconds)", min_value=1, max_value=3600, value=600, step=30)
        optimize_gaps = st.checkbox("Optimize gaps", value=False)

        st.markdown("---")
        if files_ready:
            run_btn = st.button("▶ Generate Timetable", type="primary", use_container_width=True)
        else:
            st.button("▶ Generate Timetable", type="primary", disabled=True, use_container_width=True)
            st.caption("Upload required files first")
            run_btn = False

        if faculty_upload:
            try:
                st.session_state.section_assignments = build_section_assignment_summary(faculty_upload.getvalue())
            except Exception:
                pass

    # Execute solver outside of sidebar context so results display in main area
    if run_btn and files_ready:
        with tempfile.TemporaryDirectory() as temp_dir:
            faculty_path = os.path.join(temp_dir, faculty_upload.name)
            day_path = os.path.join(temp_dir, day_upload.name)

            with open(faculty_path, "wb") as f:
                f.write(faculty_upload.getbuffer())
            with open(day_path, "wb") as f:
                f.write(day_upload.getbuffer())

            rooms_path = None
            if rooms_upload:
                rooms_path = os.path.join(temp_dir, rooms_upload.name)
                with open(rooms_path, "wb") as f:
                    f.write(rooms_upload.getbuffer())

            section_day_path = None
            if section_day_upload:
                section_day_path = os.path.join(temp_dir, section_day_upload.name)
                with open(section_day_path, "wb") as f:
                    f.write(section_day_upload.getbuffer())

            p1_courses_path = None
            if p1_courses_upload:
                p1_courses_path = os.path.join(temp_dir, p1_courses_upload.name)
                with open(p1_courses_path, "wb") as f:
                    f.write(p1_courses_upload.getbuffer())

            run_solver_ui(faculty_path, day_path, rooms_path, int(time_limit), optimize_gaps,
                        section_specific_day_file=section_day_path, p1_courses_file=p1_courses_path)

    if not files_ready:
        st.markdown("### Getting Started")
        st.markdown("""
        Upload your CSV files in the sidebar to begin:

        **Required:**
        - Faculty Data (consolidated assignments)
        - Day Worksheet (period schedule)

        **Optional:**
        - Rooms (for room assignment)
        - P1 Priority Courses
        - Section-specific schedules
        """)


# Main application router
if not st.session_state.authenticated:
    show_login_page()
elif st.session_state.current_page == _PAGE_LANDING:
    show_landing_page()
elif st.session_state.current_page == _PAGE_GENERATOR:
    show_generator_page()
elif st.session_state.current_page == _PAGE_HISTORY:
    show_history_page()
