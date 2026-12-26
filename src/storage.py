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

APP = Path(__file__).parent
FOLDER = Path(os.getenv("FLET_APP_STORAGE_DATA") or APP)  # writable on phones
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
CREATE TABLE IF NOT EXISTS enrollments(
  course TEXT REFERENCES courses(id) ON DELETE CASCADE,
  student TEXT REFERENCES students(id) ON DELETE CASCADE, at TEXT,
  PRIMARY KEY(course, student));
CREATE TABLE IF NOT EXISTS days(id TEXT PRIMARY KEY,
  course TEXT REFERENCES courses(id) ON DELETE CASCADE, name TEXT, date TEXT);
CREATE TABLE IF NOT EXISTS marks(
  day TEXT REFERENCES days(id) ON DELETE CASCADE,
  student TEXT REFERENCES students(id) ON DELETE CASCADE,
  present INTEGER, online INTEGER, grade REAL, PRIMARY KEY(day, student));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
PRAGMA user_version = 1;
"""
# table: (key columns, value columns), parents first
TABLES = {"students": (("id",), ("data",)),
          "courses": (("id",), ("name", "description", "locked", "no_add", "max_grade")),
          "enrollments": (("course", "student"), ("at",)),
          "days": (("id",), ("course", "name", "date")),
          "marks": (("day", "student"), ("present", "online", "grade")),
          "settings": (("key",), ("value",))}


def connect(path: Path | None = None):
    target = path or DB
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(target)
    con.execute("PRAGMA foreign_keys = ON")
    if target == DB:
        con.execute("PRAGMA journal_mode = WAL")
    return closing(con)


def read(path: Path) -> dict:
    db = {"students": {}, "courses": {},
          "settings": {"theme": "dark", "columns": [dict(c) for c in DEFAULT_COLUMNS]}}
    with connect(path) as con:
        have = {r[0] for r in con.execute("SELECT name FROM sqlite_master")}
        if "students" not in have:
            return db
        for sid, data in con.execute("SELECT id, data FROM students ORDER BY rowid"):
            db["students"][sid] = json.loads(data)
        for cid, name, about, locked, no_add, top in con.execute(
                "SELECT * FROM courses ORDER BY rowid"):
            db["courses"][cid] = {"name": name, "description": about, "locked": bool(locked),
                                  "no_add": bool(no_add), "max_grade": top,
                                  "students": {}, "days": {}}
        for cid, sid, at in con.execute("SELECT * FROM enrollments ORDER BY rowid"):
            if cid in db["courses"] and sid in db["students"]:
                db["courses"][cid]["students"][sid] = at
        owner = {}
        for day, cid, name, when in con.execute("SELECT * FROM days"):
            if cid in db["courses"]:
                owner[day] = db["courses"][cid]["days"][day] = {
                    "name": name, "date": when, "marks": {}}
        for day, sid, present, online, grade in con.execute("SELECT * FROM marks"):
            if day in owner and sid in db["students"]:
                owner[day]["marks"][sid] = {"present": bool(present),
                                            "online": bool(online), "grade": grade}
        for key, value in con.execute("SELECT key, value FROM settings"):
            db["settings"][key] = json.loads(value)
    return db


def mark_row(mark: dict) -> tuple:
    return (int(bool(mark.get("present"))), int(bool(mark.get("online"))), mark.get("grade"))


def rows(db: dict) -> dict:
    """The in-memory data as {table: {key: values}}."""
    out = {table: {} for table in TABLES}
    for sid, info in db["students"].items():
        out["students"][(sid,)] = (json.dumps(info, ensure_ascii=False),)
    for cid, c in db["courses"].items():
        out["courses"][(cid,)] = (c["name"], c["description"], int(c["locked"]),
                                  int(c["no_add"]), c["max_grade"])
        for sid, at in c["students"].items():
            if sid in db["students"]:
                out["enrollments"][(cid, sid)] = (at,)
        for did, day in c["days"].items():
            out["days"][(did,)] = (cid, day["name"], day["date"])
            for sid, mark in day["marks"].items():
                if sid in db["students"]:
                    out["marks"][(did, sid)] = mark_row(mark)
    for key, value in db["settings"].items():
        out["settings"][(key,)] = (json.dumps(value, ensure_ascii=False),)
    return out


def upsert(con, table: str, key: tuple, values: tuple):
    keys, fields = TABLES[table]
    names = keys + fields
    con.execute(
        f"INSERT INTO {table}({','.join(names)}) VALUES({','.join('?' * len(names))}) "
        f"ON CONFLICT({','.join(keys)}) DO UPDATE SET "
        + ",".join(f"{f}=excluded.{f}" for f in fields), key + values)


def upsert_mark(day: str, sid: str, mark: dict):
    """One-row write for attendance and grade changes."""
    with connect() as con, con:
        upsert(con, "marks", (day, sid), mark_row(mark))
    if DB in _saved:
        _saved[DB]["marks"][(day, sid)] = mark_row(mark)


_saved: dict = {}  # database path -> the rows last written there


def write(con, wanted: dict, known: dict | None = None):
    """Apply only the differences. The caller owns the transaction."""
    for table, (keys, fields) in TABLES.items():
        old = known[table] if known else {r[:len(keys)]: r[len(keys):] for r in con.execute(
            f"SELECT {','.join(keys + fields)} FROM {table}")}
        where = " AND ".join(f"{k}=?" for k in keys)
        con.executemany(f"DELETE FROM {table} WHERE {where}",
                        [k for k in old if k not in wanted[table]])
        for key, values in wanted[table].items():
            if old.get(key) != values:
                upsert(con, table, key, values)


def save(db: dict):
    wanted = rows(db)
    with connect() as con, con:
        write(con, wanted, _saved.get(DB))
    _saved[DB] = wanted  # only after the transaction succeeded


def create_schema(db: dict):
    """Create tables. Rebuild an older database in a single transaction."""
    wanted = rows(db)  # fails here, before any change, if db is incomplete
    with connect() as con:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version >= 1:
            return
        con.isolation_level = None  # manage the transaction by hand
        con.execute("BEGIN IMMEDIATE")
        try:
            for table in reversed(list(TABLES)):
                con.execute(f"DROP TABLE IF EXISTS {table}")
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    con.execute(statement)
            write(con, wanted)
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise


def backup(label: str = "manual"):
    if not DB.exists():
        return
    BACKUPS.mkdir(exist_ok=True)
    auto = label == "startup"
    name = "startup" if auto else f"{datetime.now():%Y-%m-%d_%H-%M-%S-%f}_{label}"
    temp = BACKUPS / f"{name}.tmp"
    with connect() as source, closing(sqlite3.connect(temp)) as copy:
        source.backup(copy)
    temp.replace(BACKUPS / f"{name}.db")  # the old copy survives a failed backup
    if not auto:
        for old in sorted(BACKUPS.glob(f"*_{label}.db"))[:-10]:  # keep 10 of each kind
            old.unlink()


def list_backups() -> list[Path]:
    return sorted(BACKUPS.glob("*.db"), reverse=True)


def backup_label(path: Path) -> str:
    if path.stem == "startup" and path.exists():
        when = datetime.fromtimestamp(path.stat().st_mtime)
        return f"Automatic backup, updated {when:%b} {when.day}, {when.year} at {when:%H:%M}"
    try:
        when = datetime.strptime(path.stem[:26], "%Y-%m-%d_%H-%M-%S-%f")
    except ValueError:
        return path.stem
    return (f"{when:%b} {when.day}, {when.year} at {when.hour % 12 or 12}:{when:%M %p}"
            f" ({path.stem[27:]})")


def restore(db: dict, path: Path):
    restored = read(path)
    backup("before-restore")
    db.clear()
    db.update(restored)
    save(db)


def load() -> dict:
    _saved.clear()
    local = APP / "school.db"
    if not DB.exists() and local.exists() and local != DB:
        FOLDER.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(local)) as source, closing(sqlite3.connect(DB)) as copy:
            source.backup(copy)
    if DB.exists():
        backup("startup")
        db = read(DB)
        create_schema(db)
        return db
    db = read(DB)
    old = next((f / "school.json" for f in (FOLDER, APP) if (f / "school.json").exists()), None)
    if old:  # one-time import; the JSON file is left untouched
        data = json.loads(old.read_text(encoding="utf-8"))
        db["students"] = data["students"]
        for cid, c in data["courses"].items():
            days = {}
            for key, day in c["days"].items():
                if "marks" not in day:
                    day = {"name": key, "date": key, "marks": day}
                days[uuid.uuid4().hex] = day
            db["courses"][cid] = {**c, "days": days, "max_grade": c.get("max_grade", 10)}
    create_schema(db)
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
    """Returns (added ids, updated ids, unchanged ids, skipped descriptions)."""
    students = db["students"]
    added, updated, unchanged, skipped = [], [], [], []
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
            # never replace an existing ID or change the casing of a name
            changes = {k: v for k, v in row.items()
                       if not (k in ("name", "id") and students[key].get(k))
                       and students[key].get(k) != v}
            students[key].update(changes)
            if key not in added + updated:
                if changes:
                    updated.append(key)
                    if key in unchanged:
                        unchanged.remove(key)
                elif key not in unchanged:
                    unchanged.append(key)
        else:
            key = uuid.uuid4().hex
            students[key] = dict(row)
            added.append(key)
    return added, updated, unchanged, skipped


def make_table(db: dict, ids: list[str], course_ids: list[str]):
    """Build rows from the saved column layout. Returns (table, cell colours)."""
    students, courses = db["students"], db["courses"]
    single = len(course_ids) == 1
    days = [(cid, day) for cid in course_ids for day in sorted(
        courses[cid]["days"].values(), key=lambda d: (d["date"], d["name"]))]
    used = {c["source"] for c in db["settings"]["columns"]}
    columns = []  # (title, kind, data)
    for col in db["settings"]["columns"]:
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
    if not db["settings"]["columns"]:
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