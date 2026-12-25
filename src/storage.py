"""SQLite persistence, backups, import and export. No UI code here."""
import csv
import io
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path

FOLDER = Path(__file__).parent
if not (FOLDER / "school.db").exists() and os.getenv("FLET_APP_STORAGE_DATA"):
    FOLDER = Path(os.environ["FLET_APP_STORAGE_DATA"])
DB = FOLDER / "school.db"
BACKUPS = FOLDER / "backups"
BASE = ["name", "id", "phone", "city", "faculty"]
SOURCES = {**{f"field:{k}": k for k in BASE},
           "extra": "All other student fields", "course": "Course", "enrolled": "Enrolled",
           "days": "Day grades (one column per day)", "total": "Total grade",
           "max": "Total out of", "present": "Present days", "absent": "Absent days",
           "blank": "Empty column"}
DEFAULT_COLUMNS = [{"source": k, "title": v} for k, v in SOURCES.items() if k != "blank"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS students(id TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS courses(id TEXT PRIMARY KEY, name TEXT, description TEXT,
  locked INTEGER, no_add INTEGER, max_grade REAL);
CREATE TABLE IF NOT EXISTS enrollments(course TEXT, student TEXT, at TEXT,
  PRIMARY KEY(course, student));
CREATE TABLE IF NOT EXISTS days(id TEXT PRIMARY KEY, course TEXT, name TEXT, date TEXT);
CREATE TABLE IF NOT EXISTS marks(day TEXT, student TEXT, present INTEGER, online INTEGER,
  grade REAL, PRIMARY KEY(day, student));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def connect(path: Path = DB):
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    return closing(con)


def read(path: Path) -> dict:
    db = {"students": {}, "courses": {}, "columns": [dict(c) for c in DEFAULT_COLUMNS]}
    with connect(path) as con:
        for sid, data in con.execute("SELECT * FROM students ORDER BY rowid"):
            db["students"][sid] = json.loads(data)
        for cid, name, about, locked, no_add, top in con.execute(
                "SELECT * FROM courses ORDER BY rowid"):
            db["courses"][cid] = {"name": name, "description": about, "locked": bool(locked),
                                  "no_add": bool(no_add), "max_grade": top,
                                  "students": {}, "days": {}}
        for cid, sid, at in con.execute("SELECT * FROM enrollments ORDER BY rowid"):
            db["courses"][cid]["students"][sid] = at
        owner = {}
        for day, cid, name, when in con.execute("SELECT * FROM days"):
            owner[day] = db["courses"][cid]["days"][day] = {
                "name": name, "date": when, "marks": {}}
        for day, sid, present, online, grade in con.execute("SELECT * FROM marks"):
            owner[day]["marks"][sid] = {"present": bool(present), "online": bool(online),
                                        "grade": grade}
        row = con.execute("SELECT value FROM settings WHERE key='columns'").fetchone()
        if row:
            db["columns"] = json.loads(row[0])
    return db


def save(db: dict):
    """Write everything in one transaction: all of it is saved, or none of it."""
    with connect() as con, con:
        for table in ("students", "courses", "enrollments", "days", "marks", "settings"):
            con.execute(f"DELETE FROM {table}")
        con.executemany("INSERT INTO students VALUES(?,?)", [
            (k, json.dumps(v, ensure_ascii=False)) for k, v in db["students"].items()])
        for cid, c in db["courses"].items():
            con.execute("INSERT INTO courses VALUES(?,?,?,?,?,?)", (
                cid, c["name"], c["description"], c["locked"], c["no_add"], c["max_grade"]))
            con.executemany("INSERT INTO enrollments VALUES(?,?,?)",
                            [(cid, s, at) for s, at in c["students"].items()])
            for did, day in c["days"].items():
                con.execute("INSERT INTO days VALUES(?,?,?,?)",
                            (did, cid, day["name"], day["date"]))
                con.executemany("INSERT INTO marks VALUES(?,?,?,?,?)", [
                    (did, s, m.get("present", False), m.get("online", False), m.get("grade"))
                    for s, m in day["marks"].items()])
        con.execute("INSERT INTO settings VALUES('columns',?)",
                    (json.dumps(db["columns"], ensure_ascii=False),))


def backup(label: str = "manual"):
    if not DB.exists():
        return
    BACKUPS.mkdir(exist_ok=True)
    target = BACKUPS / f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}_{label}.db"
    with connect() as source, closing(sqlite3.connect(target)) as copy:
        source.backup(copy)
    for old in sorted(BACKUPS.glob(f"*_{label}.db"))[:-10]:  # keep 10 of each kind
        old.unlink()


def list_backups() -> list[Path]:
    return sorted(BACKUPS.glob("*.db"), reverse=True)


def restore(db: dict, path: Path):
    restored = read(path)
    backup("before-restore")
    db.clear()
    db.update(restored)
    save(db)


def load() -> dict:
    if DB.exists():
        backup("startup")
        return read(DB)
    db = read(DB)
    old = FOLDER / "school.json"
    if old.exists():  # one-time import; the JSON file is left untouched
        data = json.loads(old.read_text(encoding="utf-8"))
        db["students"] = data["students"]
        for cid, c in data["courses"].items():
            days = {}
            for key, day in c["days"].items():
                if "marks" not in day:
                    day = {"name": key, "date": key, "marks": day}
                days[uuid.uuid4().hex] = day
            db["courses"][cid] = {**c, "days": days, "max_grade": 10}
        save(db)
    return db


def is_locked(db: dict, sid: str) -> bool:
    return any(c["locked"] and sid in c["students"] for c in db["courses"].values())


def read_table(path: str, columns: list[dict]) -> list[dict[str, str]]:
    if path.lower().endswith(".xlsx"):
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        rows = [list(r) for r in book.worksheets[0].iter_rows(values_only=True)]
        book.close()
    else:
        with open(path, newline="", encoding="utf-8-sig") as f:
            rows = [list(r) for r in csv.reader(f)]
    if not rows:
        return []
    # Map renamed headers back to fields, and ignore computed columns
    renamed, skip = {}, set()
    for col in columns + DEFAULT_COLUMNS:
        if col["source"].startswith("field:"):
            renamed.setdefault(col["title"].casefold(), col["source"][6:])
        else:
            skip.add(col["title"].casefold())
    head = []
    for raw in rows[0]:
        title = str(raw or "").strip()
        if title.casefold() in skip or re.search(r"\(\d{4}-\d\d-\d\d\)( #\d+)?$", title):
            head.append("")
        else:
            lower = title.lower()
            head.append(lower if lower in BASE else renamed.get(title.casefold(), title))
    if "name" not in head:
        raise ValueError("The file needs a 'name' column.")

    def text(v):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return "" if v is None else str(v).strip()

    return [{h: text(v) for h, v in zip(head, r) if h and text(v)} for r in rows[1:]]


def merge_rows(db: dict, rows: list[dict[str, str]]):
    """Returns (added ids, updated ids, skipped descriptions)."""
    students = db["students"]
    added, updated, skipped = [], [], []
    for number, row in enumerate(rows, start=2):
        name, code = row.get("name", ""), row.get("id", "")
        if not name:
            continue
        key = next((k for k, s in students.items() if code and s.get("id") == code), None)
        if key and students[key]["name"].casefold() != name.casefold():
            skipped.append(f"Row {number}: ID {code} belongs to {students[key]['name']}")
            continue
        key = key or next((k for k, s in students.items()
                           if s["name"].casefold() == name.casefold()
                           and not (code and s.get("id"))), None)
        if key and is_locked(db, key):
            skipped.append(f"Row {number}: {name} is in a locked course")
        elif key:
            students[key].update(row)
            if key not in added:
                updated.append(key)
        else:
            key = uuid.uuid4().hex
            students[key] = dict(row)
            added.append(key)
    return added, updated, skipped


def make_table(db: dict, ids: list[str], course_ids: list[str]):
    """Build rows from the saved column layout. Returns (table, cell colours)."""
    students, courses = db["students"], db["courses"]
    single = len(course_ids) == 1
    days = [(cid, day) for cid in course_ids for day in sorted(
        courses[cid]["days"].values(), key=lambda d: (d["date"], d["name"]))]
    used = {c["source"] for c in db["columns"]}
    columns = []  # (title, kind, data)
    for col in db["columns"]:
        source = col["source"]
        if source == "extra":
            extra = dict.fromkeys(k for i in ids for k in students[i]
                                  if k not in BASE and f"field:{k}" not in used)
            columns += [(k, f"field:{k}", None) for k in extra]
        elif source == "days":
            titles = set()
            for cid, day in days:
                title = base = ("" if single else f"{courses[cid]['name']} | ") + \
                    f"{day['name']} ({day['date']})"
                n = 2
                while title in titles:
                    title, n = f"{base} #{n}", n + 1
                titles.add(title)
                columns.append((title, "day", (cid, day)))
        else:
            columns.append((col["title"], source, None))
    table, colours = [[c[0] for c in columns]], {}
    for r, sid in enumerate(ids, start=2):
        mine = [(cid, d) for cid, d in days if sid in courses[cid]["students"]]
        marks = [d["marks"].get(sid, {}) for _, d in mine]
        here = [m for m in marks if m.get("present")]
        joined = [c for c in course_ids if sid in courses[c]["students"]]
        computed = {
            "course": ", ".join(courses[c]["name"] for c in joined),
            "enrolled": ", ".join(courses[c]["students"][sid] for c in joined),
            "total": sum(m.get("grade") or 0 for m in here),
            "max": sum(courses[c]["max_grade"] for c, _ in mine),
            "present": len(here), "absent": len(marks) - len(here), "blank": ""}
        row = []
        for n, (_, kind, data) in enumerate(columns, start=1):
            if kind == "day":
                cid, day = data
                value = ""
                if sid in courses[cid]["students"]:
                    mark = day["marks"].get(sid, {})
                    if mark.get("present"):
                        value = "" if mark.get("grade") is None else mark["grade"]
                        colours[r, n] = "C6EFCE"  # attended
                    else:
                        value = 0
                        colours[r, n] = "FF6B6B"  # absent
            elif kind.startswith("field:"):
                value = students[sid].get(kind[6:], "")
            else:
                value = computed[kind]
            row.append(value)
        table.append(row)
    return table, colours


def export_bytes(db: dict, kind: str, ids: list[str], course_ids: list[str]) -> bytes:
    if not db["columns"]:
        raise ValueError("Add at least one export column in Settings.")
    if kind == "csv":  # CSV cannot store colours: absent is just 0
        text = io.StringIO()
        csv.writer(text).writerows(make_table(db, ids, course_ids)[0])
        return text.getvalue().encode("utf-8-sig")
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    book = Workbook()
    book.remove(book.worksheets[0])
    sheets = [("All students", ids, course_ids)]
    if len(course_ids) > 1:
        sheets += [(db["courses"][c]["name"],
                    [s for s in db["courses"][c]["students"] if s in ids], [c])
                   for c in course_ids]
    for title, sheet_ids, sheet_courses in sheets:
        sheet = book.create_sheet(re.sub(r"[\[\]:*?/\\]", " ", title)[:28] or "Course")
        table, colours = make_table(db, sheet_ids, sheet_courses)
        for row in table:
            sheet.append(row)
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.data_type == "f":
                    cell.data_type = "s"  # keep "=..." as plain text
        for (r, c), colour in colours.items():
            sheet.cell(r, c).fill = PatternFill("solid", fgColor=colour)
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F6B52")
            sheet.column_dimensions[cell.column_letter].width = min(
                40, max(12, len(str(cell.value)) + 3))
        sheet.freeze_panes = "B2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()