
# Student Management App

is a cross-platform student, course, attendance, and grade management application built with **Python** and **Flet**, featuring Excel (`.xlsx`) import/export via `openpyxl` and resilient local JSON persistence with `.bak` backups.

---

## Overview

Designed for instructors, teaching assistants, and course coordinators, Chalkboard streamlines everyday classroom administration:

* **Course & Roster Management:** Create courses, enroll/remove students, add custom student fields, lock courses against edits, and toggle whether new students can be added.
* **Attendance & Grades:** Track daily sessions with Present/Absent and Online/Offline toggles (auto-linked), per-day max grades, live session summaries, quick filters (`All`, `Present`, `Absent`, `Online`, `Offline`), and debounced grade saving (`0.4s` + flush on blur or navigation).
* **Undoable Bulk Actions:** Floating `SnackBar` notifications with live countdown progress bars, swipe-to-dismiss, and 10-second **Undo** support for bulk attendance, clearing days, and deletions.
* **Customizable Import & Export:** Import/export `.csv` and `.xlsx` spreadsheets via `openpyxl` with a drag-and-drop column layout editor (mobile-friendly swap menus), color-coded Excel cells, multi-sheet course exports, and formula-injection protection.
* **SQLite Storage & Automatic Backups:** Persists data locally in `school.db` with `PRAGMA foreign_keys = ON`, `ON DELETE CASCADE`, WAL mode on mobile/desktop, staging-safe `.tmp` → `.db` backups (rolling `startup` backup plus up to 10 per manual/restore label), one-time `school.json` migration, and persisted light/dark theme settings.
* **Responsive Navigation & Theme Animation:** Adaptive `NavigationBar` on phones and `NavigationRail` on desktop, history-aware back navigation (including Android `on_confirm_pop`), search pagination (`Show more` + scroll-near-bottom), and a smooth veil-and-icon transition when switching between dark and light modes.


---

## Screenshots & Branding

Add real captures under `docs/screenshots/` (or reference your existing assets) once verified on device:

| View | Preview |
| --- | --- |
| **App Icon** | <img width="1024" height="1024" alt="icon" src="https://github.com/user-attachments/assets/950fb038-2608-425a-9945-212f4c2776e4" /> |
| **Dashboard / Courses** | <img width="1080" height="2253" alt="Courses" src="https://github.com/user-attachments/assets/42ec1c73-10d7-4a35-b0be-81b4e3d40c3b" /> |
| **Attendance & Picker** | <img width="1080" height="2252" alt="Attendance" src="https://github.com/user-attachments/assets/fce4be56-3379-408d-b071-644d73d951eb" /> |
| **Excel Export / Grades** | <img width="1611" height="253" alt="Grades" src="https://github.com/user-attachments/assets/fb1540bc-19ea-41e4-8ea8-4b8b84fbfcbc" /> |

---

## Project Structure

```text
student_management/
├── pyproject.toml
├── README.md
├── .gitignore
├── assets/
│   └── icon.png
└── src/
    ├── student_manager.py   # Flet UI, navigation, dialogs, animations, and user flows
    └── storage.py           # SQLite persistence, backups, CSV/XLSX import & export
```

---

## Installation & Local Run

### Prerequisites

- **Python** `>= 3.12` (verify `python --version`)
- Virtual environment tool (`venv`, `uv`, or `pip`)

### Setup

1. Clone the repository and enter the project directory:
   ```bash
   git clone https://github.com/Mustafa-Roshdy/Student_Management-flet.git
   cd <repo-name>
   ```
2. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate        # Linux / macOS
   # .venv\Scripts\activate         # Windows (PowerShell/CMD)
   ```
3. Install dependencies with matching `flet`, `flet-cli`, and `flet-desktop` versions:
   ```bash
   pip install --upgrade pip
   pip install "flet==1.2.0" "flet-cli==1.2.0" "flet-desktop==1.2.0" "openpyxl>=3.1"
   pip check
   ```
4. Run the app locally:
   ```bash
   flet run
   ```

---

## Building for Different Platforms

Flet manages Flutter/platform SDKs during packaging. Keep `flet`, `flet-cli`, and `flet-desktop` aligned, and run `flet clean` before rebuilding whenever you change icons, splash settings, or native configurations.

### Android (`.apk`)

```bash
flet clean
flet build apk --no-android-splash --android-adaptive-icon-background "#1F6B52"
```

Optional faster device-targeted build:

```bash
flet build apk --arch arm64-v8a --no-android-splash --android-adaptive-icon-background "#1F6B52"
```

### iOS (`.ipa` / Simulator)

Requires **macOS** with Xcode installed and valid signing credentials:

```bash
flet build ipa
# Or for iOS Simulator:
flet build ios-simulator
```

### Linux

```bash
flet build linux
```

### Windows

Run on **Windows** with the required Windows desktop build tooling installed:

```powershell
flet build windows
```

### macOS

Run on **macOS** with Xcode command-line tools installed:

```bash
flet build macos
```

## Git Hygiene (`.gitignore`)

Before pushing changes, ensure build artifacts and local student databases are ignored:

```gitignore
build/
.flet/
__pycache__/
*.py[cod]
venv/
.venv/
*.db
*.db-wal
*.db-shm
backups/
*.json
*.bak
*.xlsx
```

## Performance: Python (Flet) vs. Native Apps

Flet does not transpile Python into Dart; it pairs a Flutter rendering shell with an embedded Python runtime. For a student management and spreadsheet-export utility, responsiveness is generally strong, with clear trade-offs:

| Dimension | Native App (e.g., Flutter/Dart or Kotlin/Swift) | Chalkboard (Flet + Embedded Python) | Practical Impact for Chalkboard |
| :--- | :--- | :--- | :--- |
| **Cold Start / Launch** | Very fast | Slower | Initializing the Python runtime and imports adds startup latency. |
| **Package / Binary Size** | Smaller | Larger | Bundles Python runtime, standard library, and `openpyxl`. |
| **Memory (RAM) Footprint** | Lower | Higher | Both UI shell and Python heap reside in memory. |
| **UI Scrolling & Animations** | Native | Near-native for standard UIs | Flutter renders frames; `AnimatedSwitcher`, veil fades, and scroll-position reuse keep transitions smooth. |
| **Heavy CPU / File I/O** | Fast | Mixed | XLSX parsing/export runs off the UI thread via `asyncio.to_thread`, and diff-based SQLite writes + `upsert_mark` avoid full-table wipes. |
| **Local Persistence** | Native SQLite | Python `sqlite3` | Reliable single-user storage with foreign keys, WAL mode, and atomic schema rebuilds. |
