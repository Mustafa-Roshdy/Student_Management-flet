import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import flet as ft

from storage import (BASE, DEFAULT_COLUMNS, SOURCES, backup, export_bytes, is_locked,
                     list_backups, load, merge_rows, read_table, restore, save as write_db)


def main(page: ft.Page):
    page.title = "Student Management"
    page.theme = ft.Theme(color_scheme_seed="#1F6B52")
    page.dark_theme = ft.Theme(color_scheme_seed="#1F6B52")
    page.theme_mode = ft.ThemeMode.DARK
    mobile = page.platform in (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS)
    if not mobile:
        page.window.width, page.window.height = 1000, 700
        page.window.min_width, page.window.min_height = 760, 560
    page.padding = 12 if mobile else 16

    db = load()
    students: dict = db["students"]
    courses: dict = db["courses"]
    nav = {"settings": "Export columns", "page": "home", "course": "", "tab": "Students", "day": "", "shown": None}

    def save():
        write_db(db)

    def toast(message):
        page.show_dialog(ft.SnackBar(content=ft.Text(message),
                                     behavior=ft.SnackBarBehavior.FLOATING))

    def commit():
        save()
        show()

    def go(**to):
        nav.update(to)
        show()

    def btn(text, icon, action, **kw):
        return ft.Button(content=text, icon=icon, on_click=lambda _: action(), **kw)

    def icon(ic, tip, action, disabled=False):
        return ft.IconButton(icon=ic, tooltip=tip, disabled=disabled,
                             on_click=lambda _: action())

    def card(content, click=None, **kw):
        def hover(e):
            e.control.scale = 1.015 if e.data in (True, "true") else 1
            e.control.update()

        return ft.Container(
            content=content, padding=14, border_radius=16,
            bgcolor=ft.Colors.SURFACE_CONTAINER, on_click=click,
            animate_scale=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            on_hover=hover if click else None, **kw)

    modal: dict = {}  # the open dialog, if any

    def wire(control):
        """Make every text field in a dialog submit on Enter."""
        if isinstance(control, ft.TextField):
            control.on_focus = lambda _: modal.update(typing=True) if modal else None
            control.on_blur = lambda _: modal.update(typing=False) if modal else None
            control.on_submit = lambda _: press()
        for child in getattr(control, "controls", []):
            wire(child)

    def press(choice=None):
        if modal and not modal["picking"]:
            modal["actions"][modal["focus"] if choice is None else choice]()

    def highlight(index):
        modal["focus"] = index
        for i, button in enumerate(modal["buttons"]):
            button.bgcolor = ft.Colors.PRIMARY if i == index else None
            button.color = ft.Colors.ON_PRIMARY if i == index else ft.Colors.PRIMARY
        page.update()

    def on_key(e: ft.KeyboardEvent):
        if not modal or modal["picking"]:
            return
        typing = modal["typing"]
        if e.key == "Escape":
            press(0)
        elif e.key in ("Arrow Up", "Arrow Down") or (
                e.key in ("Arrow Left", "Arrow Right") and not typing):
            highlight(1 - modal["focus"])
        elif e.key in ("Enter", "Numpad Enter") and not typing:
            press()  # inside a text field, on_submit handles Enter

    page.on_keyboard_event = on_key

    def dialog(title, controls, on_ok, ok="Save", width=380, height=None):
        error = ft.Text(color=ft.Colors.ERROR, visible=False)
        width = min(width, (page.width or 420) - 80)
        if height:
            height = min(height, max(160, (page.height or 700) - 260))

        def close():
            modal.clear()
            window.open = False
            page.update()

        def submit():
            problem = on_ok()
            if isinstance(problem, str):
                error.value, error.visible = problem, True
                page.update()
                return
            close()
            commit()

        buttons = [ft.Button(content="Cancel", on_click=lambda _: close()),
                   ft.Button(content=ok, on_click=lambda _: submit())]
        window = ft.AlertDialog(
            modal=True, title=ft.Text(title), actions=buttons,
            content=ft.Column(tight=True, controls=[
                ft.Container(
                    width=width, height=height, padding=ft.Padding.only(top=8),
                    content=ft.Column(controls=controls, tight=True, spacing=12,
                                      scroll=ft.ScrollMode.AUTO if height else None)),
                error]))
        for control in controls:
            wire(control)
        modal.update(actions=[close, submit], buttons=buttons, focus=1,
                     typing=False, picking=False)
        page.show_dialog(window)
        highlight(1)

    def confirm(title, action, ok="Delete"):
        dialog(title, [ft.Text("This can't be undone. Use arrow keys and Enter.")],
               action, ok, width=340)

    def searchable(records, make_row, empty):
        """A search box over records [(key, searchable text)]."""
        rows = ft.ListView(expand=True, spacing=8, padding=6)

        def fill(query=""):
            found: list[ft.Control] = [make_row(k) for k, t in records
                                       if query.casefold() in t.casefold()]
            rows.controls = found or [ft.Text(empty)]

        def typed(e):
            fill(e.control.value or "")
            rows.update()

        fill()
        return ft.Column(expand=True, controls=[
            ft.TextField(hint_text="Search", prefix_icon=ft.Icons.SEARCH,
                         border_radius=20, on_change=typed), rows])

    # ---------- Students ----------
    def enroll(cid, sid):
        courses[cid]["students"].setdefault(sid, datetime.now().strftime("%Y-%m-%d %H:%M"))

    def student_form(sid="", cid=""):
        if sid and is_locked(db, sid):
            toast("This student is in a locked course. Unlock it first.")
            return
        old = students.get(sid, {})
        keys = list(dict.fromkeys(BASE + list(old)))
        boxes = {k: ft.TextField(label=k if k == "name" else f"{k} (optional)",
                                 value=old.get(k, "")) for k in keys}
        added = ft.Column(tight=True, spacing=8)
        new_fields: list[tuple[ft.TextField, ft.TextField]] = []

        def add_field(_):
            label = ft.TextField(label="Field name", expand=True, autofocus=True)
            value = ft.TextField(label="Value", expand=True)
            pair = (label, value)
            line = ft.Row(controls=[label, value])

            def discard(_):
                new_fields.remove(pair)
                added.controls.remove(line)
                page.update()

            line.controls.append(ft.IconButton(
                icon=ft.Icons.CLOSE, tooltip="Discard field", on_click=discard))
            new_fields.append(pair)
            added.controls.append(line)
            wire(line)
            page.update()

        def ok():
            info = {k: (b.value or "").strip() for k, b in boxes.items()}
            used = {k.casefold() for k in info}
            for label, value in new_fields:
                key_name = (label.value or "").strip()
                text = (value.value or "").strip()
                if not key_name and not text:
                    continue
                if not key_name or not text:
                    return "Each new field needs both a name and a value."
                if key_name.casefold() in used:
                    return f"The field '{key_name}' already exists."
                used.add(key_name.casefold())
                info[key_name] = text
            if not info["name"]:
                return "Name is required."
            if info["id"] and any(s.get("id") == info["id"] and k != sid
                                  for k, s in students.items()):
                return "Another student already has this ID."
            key = sid or uuid.uuid4().hex
            students[key] = {k: v for k, v in info.items() if v}
            if cid:
                enroll(cid, key)

        dialog("Edit student" if sid else "New student",
               [*boxes.values(), added,
                ft.TextButton(content="Add another field", icon=ft.Icons.ADD,
                              on_click=add_field)], ok, width=480,
               height=min(460, 62 * len(boxes) + 60))

    def delete_student(sid):
        if sid not in students:
            return
        if is_locked(db, sid):
            toast("This student is in a locked course. Unlock it first.")
            return

        def ok():
            students.pop(sid, None)
            for c in courses.values():
                c["students"].pop(sid, None)
                for day in c["days"].values():
                    day["marks"].pop(sid, None)

        confirm(f"Delete {students.get(sid, {}).get('name', 'student')} everywhere?", ok)

    def details(sid):
        return "  |  ".join(f"\u2068{k}: {v}\u2069" for k, v in students[sid].items() if k != "name")

    def student_row(sid, subtitle, actions):
        name = students[sid]["name"]
        info = ft.Row(controls=[
            ft.CircleAvatar(content=ft.Text(name[0].upper())),
            ft.Column(expand=True, spacing=2, controls=[
                ft.Text(name, size=16, weight=ft.FontWeight.BOLD),
                ft.Text(subtitle, size=12)])])
        if not mobile:
            info.expand = True
            return card(ft.Row(controls=[info, *actions]))
        return card(ft.Column(spacing=6, controls=[
            info,
            ft.Row(wrap=True, alignment=ft.MainAxisAlignment.END, controls=actions)]),
        )

    # ---------- Import / export ----------
    async def import_file(cid=""):
        files = await ft.FilePicker().pick_files(allowed_extensions=["csv", "xlsx"])
        if not files or not files[0].path:
            return
        try:
            rows = read_table(files[0].path, db["columns"])
        except Exception as error:  # bad file, missing openpyxl, wrong encoding
            toast(f"Import failed: {error}")
            return
        added, updated, skipped = merge_rows(db, rows)
        if cid:
            for key in added + updated:
                enroll(cid, key)
        commit()
        note = f". First problem: {skipped[0]}" if skipped else ""
        toast(f"Added {len(added)}, updated {len(updated)}, skipped {len(skipped)}{note}")

    async def export_file(kind, cid=""):
        ids = list(courses[cid]["students"]) if cid else list(students)
        try:
            data = export_bytes(db, kind, ids, [cid] if cid else list(courses))
            phone = page.web or page.platform in (ft.PagePlatform.ANDROID,
                                                  ft.PagePlatform.IOS)
            path = await ft.FilePicker().save_file(
                file_name=f"students.{kind}", allowed_extensions=[kind],
                src_bytes=data if phone else None)
            if path and not phone:
                Path(path).write_bytes(data)
            if path or page.web:
                toast("Export complete.")
        except Exception as error:
            toast(f"Export failed: {error}")

    def file_buttons(cid="", locked=False):
        return [
            btn("Import CSV/XLSX", ft.Icons.UPLOAD_FILE,
                lambda: page.run_task(import_file, cid), disabled=locked),
            btn("CSV", ft.Icons.DOWNLOAD, lambda: page.run_task(export_file, "csv", cid)),
            btn("XLSX", ft.Icons.DOWNLOAD, lambda: page.run_task(export_file, "xlsx", cid)),
            btn("Export columns", ft.Icons.VIEW_COLUMN,
                lambda: go(page="settings", settings="Export columns"))]

    # ---------- Courses ----------
    def new_course():
        box = ft.TextField(label="Course name", autofocus=True)

        def ok():
            if not (box.value or "").strip():
                return "Enter a course name."
            courses[uuid.uuid4().hex] = {
                "name": box.value.strip(), "description": "", "locked": False,
                "no_add": False, "max_grade": 10, "students": {}, "days": {}}

        dialog("New course", [box], ok, "Create")

    def delete_course(cid):
        def ok():
            courses.pop(cid, None)
            nav.update(page="courses", course="")

        confirm(f"Delete {courses[cid]['name']}?", ok)

    def add_existing(cid):
        boxes = {sid: ft.Checkbox(label=f"{s['name']} {s.get('id', '')}")
                 for sid, s in students.items() if sid not in courses[cid]["students"]}
        listed = ft.Column(tight=True, controls=list(boxes.values()))

        def typed(e):
            for box in boxes.values():
                box.visible = (e.control.value or "").casefold() in str(box.label).casefold()
            page.update()

        def select_all(_):
            for box in boxes.values():
                if box.visible:
                    box.value = True
            page.update()

        def ok():
            for sid, box in boxes.items():
                if box.value:
                    enroll(cid, sid)

        dialog("Add students", [
            ft.TextField(label="Search", on_change=typed),
            ft.TextButton(content="Select all shown", on_click=select_all),
            listed], ok, "Add", width=420, height=420)

    def students_tab(cid):
        c = courses[cid]
        blocked = c["locked"] or c["no_add"]

        def remove(sid):
            def ok():
                c["students"].pop(sid, None)
                for day in c["days"].values():
                    day["marks"].pop(sid, None)

            confirm(f"Remove {students[sid]['name']} from this course?", ok)

        def row(sid):
            return student_row(sid, f"Enrolled {c['students'][sid]}  |  {details(sid)}", [
                icon(ft.Icons.EDIT, "Edit", lambda: student_form(sid), c["locked"]),
                icon(ft.Icons.PERSON_REMOVE, "Remove", lambda: remove(sid), c["locked"])])

        return ft.Column(expand=True, controls=[
            ft.Row(wrap=True, controls=[
                btn("New student", ft.Icons.PERSON_ADD,
                    lambda: student_form(cid=cid), disabled=blocked),
                btn("Add existing", ft.Icons.GROUP_ADD,
                    lambda: add_existing(cid), disabled=blocked),
                *file_buttons(cid, blocked)]),
            searchable([(i, f"{students[i]['name']} {details(i)}") for i in c["students"]],
                       row, "No students in this course yet.")])

    def day_form(cid, key=""):
        days = courses[cid]["days"]
        old = days.get(key, {})
        chosen = {"date": old.get("date", date.today().isoformat())}
        name = ft.TextField(label="Day name", autofocus=True,
                            value=old.get("name", f"Day {len(days) + 1}"))
        shown = ft.Text(f"Date: {chosen['date']}")

        def picked(e):
            value = e.control.value
            if value:  # the picker can report UTC, so convert to the local day
                day = (value.astimezone() if value.tzinfo
                       else value + timedelta(hours=12)).date()
                chosen["date"] = day.isoformat()
                shown.value = f"Date: {chosen['date']}"
            if modal:
                modal["picking"] = False
            page.update()

        def choose(_):
            modal["picking"] = True
            page.show_dialog(ft.DatePicker(
                value=datetime.fromisoformat(chosen["date"]),
                first_date=datetime(2000, 1, 1), last_date=datetime(2100, 12, 31),
                on_change=picked,
                on_dismiss=lambda _: modal.update(picking=False) if modal else None))

        def ok():
            if not (name.value or "").strip():
                return "Enter a name for this day."
            new_key = key or uuid.uuid4().hex
            days[new_key] = {"name": name.value.strip(), "date": chosen["date"],
                             "marks": old.get("marks", {})}
            nav["day"] = new_key

        dialog("Edit day" if key else "New day", [
            name, shown, ft.OutlinedButton(content="Choose date", icon=ft.Icons.CALENDAR_MONTH,
                                           on_click=choose)], ok)

    def attendance_tab(cid):
        c = courses[cid]
        days = c["days"]
        ordered = sorted(days, key=lambda k: (days[k]["date"], days[k]["name"]))
        if nav["day"] not in days:
            nav["day"] = ordered[-1] if ordered else ""
        current = nav["day"]
        tabs: list[ft.Control] = [
            ft.Chip(label=ft.Text(f"{days[k]['name']} ({days[k]['date']})"),
                    selected=k == current, on_select=lambda _, k=k: go(day=k))
            for k in ordered]
        top: list[ft.Control] = [
            ft.Row(wrap=True, controls=[
                btn("Add day", ft.Icons.EVENT, lambda: day_form(cid), disabled=c["locked"]),
                btn("Export CSV", ft.Icons.DOWNLOAD,
                    lambda: page.run_task(export_file, "csv", cid)),
                btn("Export XLSX", ft.Icons.DOWNLOAD,
                    lambda: page.run_task(export_file, "xlsx", cid))]),
            ft.Row(controls=tabs, scroll=ft.ScrollMode.AUTO)]
        if not current:
            return ft.Column(controls=top + [ft.Text("Add a day to take attendance.")])
        marks = days[current]["marks"]
        summary = ft.Text(weight=ft.FontWeight.BOLD)

        def count():
            found = [marks.get(i, {}) for i in c["students"]]
            here = [m for m in found if m.get("present")]
            online = sum(bool(m.get("online")) for m in here)
            summary.value = (
                f"Present {len(here)}  |  Absent {len(found) - len(here)}  |  "
                f"Online {online}  |  Offline {len(here) - online}  |  "
                f"Total grade {sum(m.get('grade') or 0 for m in here):g}")

        def mark(sid, key, value):
            marks.setdefault(sid, {})[key] = value
            save()
            count()
            summary.update()

        def all_present():
            for sid in c["students"]:
                marks.setdefault(sid, {})["present"] = True
            commit()

        def row(sid):
            m = marks.get(sid, {})
            top_grade = c["max_grade"]
            saved = m.get("grade")
            grade = ft.TextField(
                label=f"Grade / {top_grade:g}", width=130, dense=True,
                value="" if saved is None else f"{saved:g}",
                keyboard_type=ft.KeyboardType.NUMBER,
                disabled=c["locked"] or not m.get("present"))

            def graded(_):
                text = (grade.value or "").strip()
                try:
                    value = float(text) if text else None
                    if value is not None and not 0 <= value <= top_grade:
                        raise ValueError
                except ValueError:
                    grade.error = f"0 to {top_grade:g}"
                else:
                    grade.error = None
                    mark(sid, "grade", value)
                grade.update()

            grade.on_change = graded

            def toggled(e, key):
                mark(sid, key, bool(e.control.value))
                if key == "present":
                    grade.disabled = not e.control.value
                    grade.update()

            def toggle(label, key):
                return ft.Switch(label=label, value=m.get(key, False), disabled=c["locked"],
                                 on_change=lambda e: toggled(e, key))

            return student_row(sid, students[sid].get("id", ""), [
                toggle("Present", "present"), toggle("Online", "online"), grade])

        count()
        return ft.Column(expand=True, controls=top + [
            summary,
            ft.Row(wrap=True, controls=[
                btn("Mark all present", ft.Icons.DONE_ALL, all_present, disabled=c["locked"]),
                btn("Clear day", ft.Icons.CLEAR_ALL,
                    lambda: confirm("Clear all marks for this day?", marks.clear),
                    disabled=c["locked"]),
                icon(ft.Icons.EDIT, "Rename or change date",
                     lambda: day_form(cid, current), c["locked"]),
                icon(ft.Icons.DELETE, "Delete this day",
                     lambda: confirm("Delete this day?", lambda: days.pop(current, None)),
                     c["locked"])]),
            searchable([(i, students[i]["name"]) for i in c["students"]], row,
                       "Add students to this course first.")])

    def settings_tab(cid):
        c = courses[cid]
        name = ft.TextField(label="Course name", value=c["name"], disabled=c["locked"])
        about = ft.TextField(label="Description", value=c["description"],
                             multiline=True, disabled=c["locked"])

        top_grade = ft.TextField(label="Full grade for each day (e.g. 10 or 100)",
                                 value=f"{c['max_grade']:g}", disabled=c["locked"],
                                 keyboard_type=ft.KeyboardType.NUMBER)

        def rename():
            try:
                value = float(top_grade.value or "")
            except ValueError:
                value = 0
            highest = max((m.get("grade") or 0 for d in c["days"].values()
                           for m in d["marks"].values()), default=0)
            if not 0 < value < 1_000_000 or value < highest:
                toast(f"Enter a positive number, at least {highest:g}.")
                return
            c["max_grade"] = value
            c["name"] = (name.value or "").strip() or c["name"]
            c["description"] = about.value or ""
            commit()
            toast("Course saved.")

        def flag(key, label):
            def changed(e):
                c[key] = bool(e.control.value)
                commit()

            return ft.Switch(label=label, value=c[key], on_change=changed)

        return ft.Column(spacing=14, controls=[
            name, about, top_grade, btn("Save changes", ft.Icons.SAVE, rename, disabled=c["locked"]),
            flag("locked", "Disable updates (lock this course)"),
            flag("no_add", "Disable adding students"),
            btn("Delete course", ft.Icons.DELETE, lambda: delete_course(cid),
                color=ft.Colors.RED)])

    # ---------- App settings ----------
    def columns_tab():
        columns = db["columns"]
        sources = dict(SOURCES)
        for info in students.values():
            sources.update({f"field:{k}": k for k in info if k not in BASE})

        def add(source):
            columns.append({"source": source, "title": sources[source]})
            commit()

        def replace(i, source):
            columns[i] = {"source": source, "title": sources[source]}
            commit()

        def remove(i):
            columns.pop(i)
            commit()

        def reorder(e):
            columns.insert(e.new_index, columns.pop(e.old_index))
            commit()

        def reset():
            columns[:] = [dict(x) for x in DEFAULT_COLUMNS]
            commit()

        def rename(e, col):
            col["title"] = e.control.value or sources.get(col["source"], "Column")
            save()

        def chip(source, label):
            body = ft.Container(
                content=ft.Text(label), padding=8, border_radius=10,
                bgcolor=ft.Colors.PRIMARY_CONTAINER, on_click=lambda _: add(source))
            return ft.Draggable(group="data", data=source, content=body)

        def item(i, col):
            line = card(ft.Row(controls=[
                ft.TextField(
                    value=col["title"], expand=True, dense=True,
                    label=f"Data: {sources.get(col['source'], col['source'])}",
                    disabled=col["source"] in ("days", "extra"),
                    on_change=lambda e: rename(e, col)),
                icon(ft.Icons.DELETE, "Delete column", lambda: remove(i))]),
                margin=ft.Margin.only(right=40, bottom=6))
            return ft.DragTarget(group="data", content=line,
                                 on_accept=lambda e: replace(i, e.src.data))

        return ft.Column(expand=True, controls=[
            ft.Text("Drag data onto a column to change it, or tap data to add a column. "
                    "Drag the handle to reorder. Changes save automatically."),
            ft.Row(wrap=True, controls=[chip(k, v) for k, v in sources.items()]),
            ft.ReorderableListView(
                expand=True, on_reorder=reorder,
                controls=[item(i, col) for i, col in enumerate(columns)]),
            ft.Row(wrap=True, controls=[
                ft.DragTarget(
                    group="data", on_accept=lambda e: add(e.src.data),
                    content=ft.Container(
                        content=ft.Text("Drop here for a new column"), padding=12,
                        border=ft.Border.all(1, ft.Colors.PRIMARY), border_radius=10)),
                btn("Reset layout", ft.Icons.RESTART_ALT, reset)])])

    def backups_tab():
        def make():
            backup("manual")
            toast("Backup created.")
            show()

        def bring_back(path):
            def ok():
                restore(db, path)
                nonlocal students, courses
                students, courses = db["students"], db["courses"]

            confirm(f"Restore {path.stem}?", ok, "Restore")

        rows: list[ft.Control] = [card(ft.Row(controls=[
            ft.Text(path.stem, expand=True),
            btn("Restore", ft.Icons.RESTORE, lambda p=path: bring_back(p))]))
            for path in list_backups()]
        return ft.Column(expand=True, controls=[
            ft.Text("A backup is made every time the app opens."),
            btn("Back up now", ft.Icons.BACKUP, make),
            ft.ListView(expand=True, spacing=8,
                        controls=rows or [ft.Text("No backups yet.")])])

    def settings_screen():
        tabs: list[ft.Control] = [
            ft.Chip(label=ft.Text(t), selected=nav["settings"] == t,
                    on_select=lambda _, t=t: go(settings=t))
            for t in ("Export columns", "Backups")]
        build = columns_tab if nav["settings"] == "Export columns" else backups_tab
        return ft.Column(expand=True, controls=[ft.Row(controls=tabs), build()])

    # ---------- Screens ----------
    def home():
        def tile(title, ic, count, target):
            return card(ft.Column(
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[ft.Icon(ic, size=72, color=ft.Colors.PRIMARY),
                          ft.Text(title, size=28, weight=ft.FontWeight.BOLD),
                          ft.Text(f"{count} saved")]),
                click=lambda _: go(page=target), width=260, height=200)

        tiles = ft.Row(
            wrap=True, spacing=16, run_spacing=16,
            alignment=ft.MainAxisAlignment.CENTER,
            run_alignment=ft.MainAxisAlignment.CENTER,
            controls=[tile("Courses", ft.Icons.MENU_BOOK, len(courses), "courses"),
                      tile("Students", ft.Icons.GROUPS, len(students), "students")])
        return ft.Container(content=tiles, expand=True, alignment=ft.Alignment.CENTER)

    def courses_screen():
        def row(cid):
            c = courses[cid]
            return card(ft.Row(controls=[
                ft.Icon(ft.Icons.LOCK if c["locked"] else ft.Icons.MENU_BOOK),
                ft.Text(c["name"], size=18, expand=True),
                ft.Text(f"{len(c['students'])} students")]),
                click=lambda _: go(page="course", course=cid, tab="Students", day=""))

        return ft.Column(expand=True, controls=[
            btn("New course", ft.Icons.ADD, new_course),
            searchable([(k, c["name"]) for k, c in courses.items()], row,
                       "No courses yet. Create your first one.")])

    def students_screen():
        def row(sid):
            joined = ", ".join(c["name"] for c in courses.values() if sid in c["students"])
            return student_row(sid, f"{details(sid)}\nCourses: {joined or 'none'}", [
                icon(ft.Icons.EDIT, "Edit", lambda: student_form(sid), is_locked(db, sid)),
                icon(ft.Icons.DELETE, "Delete", lambda: delete_student(sid))])

        return ft.Column(expand=True, controls=[
            ft.Row(wrap=True, controls=[
                btn("New student", ft.Icons.PERSON_ADD, student_form),
                *file_buttons()]),
            searchable([(i, f"{students[i]['name']} {details(i)}") for i in students],
                       row, "No students yet. Add or import some.")])

    switcher = ft.AnimatedSwitcher(content=ft.Container(), expand=True, duration=350,
                                   reverse_duration=150)

    def show():
        where, cid = nav["page"], nav["course"]
        title = {"home": "Student Management", "courses": "Courses",
                 "students": "Students", "settings": "Settings"}.get(where) or courses[cid]["name"]
        if where == "course":
            tabs: list[ft.Control] = [
                ft.Chip(label=ft.Text(t), selected=nav["tab"] == t,
                        on_select=lambda _, t=t: go(tab=t))
                for t in ("Students", "Attendance", "Settings")]
            build = {"Students": students_tab, "Attendance": attendance_tab,
                     "Settings": settings_tab}[nav["tab"]]
            body = ft.Column(expand=True, controls=[ft.Row(controls=tabs), build(cid)])
        else:
            body = {"home": home, "courses": courses_screen,
                    "students": students_screen,
                    "settings": settings_screen}[where]()
        back = "courses" if where == "course" else "home"
        header = ft.Row(controls=[
            icon(ft.Icons.ARROW_BACK, "Back", lambda: go(page=back), where == "home"),
            ft.Text(title, size=22, weight=ft.FontWeight.BOLD, expand=True,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            icon(ft.Icons.BRIGHTNESS_6, "Toggle theme", toggle_theme)])
        view = ft.Column(expand=True, controls=[header, body],
                         horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        bar.selected_index = rail.selected_index = {"home": 0, "courses": 1, "course": 1, "students": 2, "settings": 3}[where]
        key = (where, cid, nav["tab"])
        if nav["shown"] != key:  # animate only when moving between screens
            switcher.content = ft.Container(content=view, expand=True)
            nav["shown"] = key
        else:
            if isinstance(switcher.content, ft.Container):
                switcher.content.content = view
        page.update()

    def toggle_theme():
        dark = page.theme_mode == ft.ThemeMode.DARK
        page.theme_mode = ft.ThemeMode.LIGHT if dark else ft.ThemeMode.DARK
        page.update()

    bar = ft.NavigationBar(
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.HOME, label="Home"),
            ft.NavigationBarDestination(icon=ft.Icons.MENU_BOOK, label="Courses"),
            ft.NavigationBarDestination(icon=ft.Icons.GROUPS, label="Students"),
            ft.NavigationBarDestination(icon=ft.Icons.SETTINGS, label="Settings")],
        on_change=lambda e: go(
            page=("home", "courses", "students", "settings")[e.control.selected_index]))
    rail = ft.NavigationRail(
        selected_index=0, min_width=80, label_type=ft.NavigationRailLabelType.ALL,
        destinations=[
            ft.NavigationRailDestination(icon=ft.Icons.HOME, label="Home"),
            ft.NavigationRailDestination(icon=ft.Icons.MENU_BOOK, label="Courses"),
            ft.NavigationRailDestination(icon=ft.Icons.GROUPS, label="Students"),
            ft.NavigationRailDestination(icon=ft.Icons.SETTINGS, label="Settings")],
        on_change=bar.on_change)
    if mobile:
        page.navigation_bar = bar
        page.add(ft.SafeArea(content=switcher, expand=True))
    else:
        page.add(ft.Row(expand=True, controls=[rail, ft.VerticalDivider(width=1), switcher]))
    show()


if __name__ == "__main__":
    ft.run(main)
