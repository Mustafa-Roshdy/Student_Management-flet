# Student Management App

this is a cross-platform student, course, attendance, and grade management application built with **Python** and **Flet**, featuring Excel (`.xlsx`) import/export via `openpyxl` and resilient local JSON persistence with `.bak` backups.

---

## Overview

Designed for instructors, teaching assistants, and course coordinators, Chalkboard streamlines everyday classroom administration:

- **Course & Roster Management:** Organize courses, student lists, and attendance statuses.
- **Grades & Excel Workflows:** Import/export spreadsheets in `.xlsx` format using `openpyxl`.
- **Resilient Local Storage:** Uses sqlite3 database, with a planned migration path to **PostgreSQL** for multi-user and high-concurrency deployments.

---

## Screenshots & Branding

Add real captures under `docs/screenshots/` (or reference your existing assets) once verified on device:

| View | Preview |
| --- | --- |
| **App Icon** | `![Chalkboard Icon](assets/icon.png)` |
| **Dashboard / Courses** | `<!-- TODO: Add docs/screenshots/courses.png -->` |
| **Attendance & Picker** | `<!-- TODO: Add docs/screenshots/attendance.png -->` |
| **Excel Export / Grades** | `<!-- TODO: Add docs/screenshots/grades.png -->` |

---

## Project Structure

```text
student_management/
├── pyproject.toml
├── README.md
├── assets/
│   └── icon.png
└── src/
    └── student_manager.py
```

---

## Installation & Local Run

### Prerequisites

- **Python** `>= 3.12` (verify `python --version`)
- Virtual environment tool (`venv`, `uv`, or `pip`)

### Setup

1. Clone the repository and enter the project directory:
   ```bash
   git clone https://github.com/<your-username>/<repo-name>.git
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

---

## Performance: Python (Flet) vs. Native Apps

Flet does not transpile Python into Dart; it pairs a Flutter rendering shell with an embedded Python runtime. For a student management and spreadsheet-export utility, responsiveness is generally strong, with clear trade-offs:

| Dimension | Native App (e.g., Flutter/Dart or Kotlin/Swift) | Chalkboard (Flet + Embedded Python) | Practical Impact for Chalkboard |
| --- | --- | --- | --- |
| **Cold Start / Launch** | Very fast | Slower | Initializing the Python runtime and imports adds startup latency. |
| **Package / Binary Size** | Smaller | Larger | Bundles Python runtime, standard library, and `openpyxl`. |
| **Memory (RAM) Footprint** | Lower | Higher | Both UI shell and Python heap reside in memory. |
| **UI Scrolling & Animations** | Native | Near-native for standard UIs | Flutter renders frames; bottlenecks come from excessive UI state updates. |
| **Heavy CPU / File I/O** | Fast | Mixed | Large `.xlsx` parsing/writing in `openpyxl` can hitch if run on the UI path. |
| **Multi-User / Scale** | Backend-dependent | Backend-dependent | JSON + `.bak` fits local/single-user use; PostgreSQL + an API is the right scaling move. |
