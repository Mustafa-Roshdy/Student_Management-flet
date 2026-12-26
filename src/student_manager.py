import asyncio
import copy
import inspect
import itertools
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import flet as ft

from storage import (BASE, DEFAULT_COLUMNS, SOURCES, backup, export_bytes, is_locked,
                     list_backups, load, merge_rows, read_table, restore, save as write_db,
                     backup_label, upsert_mark)


def main(page: ft.Page):
    page.title = "Student Management"
    page.theme = ft.Theme(color_scheme_seed="#1F6B52")
    page.dark_theme = ft.Theme(color_scheme_seed="#1F6B52")
    mobile = page.platform in (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS)
    if not mobile:
        page.window.width, page.window.height = 1000, 700
        page.window.min_width, page.window.min_height = 760, 560
    page.padding = 12 if mobile else 16

    db = load()
    page.theme_mode = ft.ThemeMode.LIGHT if db["settings"]["theme"] == "light" else ft.ThemeMode.DARK
    pending: dict = {}  # grade writes waiting to be saved
    tickets = itertools.count(1)
    students: dict = db["students"]
    courses: dict = db["courses"]
    nav = {"scroller": None, "settings": "Export columns", "page": "home", "course": "", "tab": "Students", "day": "", "filter": "All", "shown": None,
           "limit": 30, "more": None, "direction": 1}

    def save():
        write_db(db)

    active: dict = {"snack": None}

    def close_snack(bar):
        if bar is not None and bar.open:
            bar.open = False
            page.update()

    KINDS = {  # title, icon, accent colour
        "success": ("Done", ft.Icons.CHECK_ROUNDED, "#2E9E6B"),
        "error": ("Something went wrong", ft.Icons.ERROR_OUTLINE_ROUNDED, "#D9534F"),
        "warning": ("Please check", ft.Icons.PRIORITY_HIGH_ROUNDED, "#D98E04"),
        "info": ("Updated", ft.Icons.HISTORY_ROUNDED, "#3D8BD4")}

    def toast(message, kind="success", seconds=4, undo=None, title=""):
        close_snack(active["snack"])  # one at a time, so its timer is accurate
        heading, symbol, accent = KINDS[kind]
        light, soft = ft.Colors.ON_INVERSE_SURFACE, ft.Colors.with_opacity(
            0.72, ft.Colors.ON_INVERSE_SURFACE)
        progress = ft.ProgressBar(value=1, bar_height=3, color=accent,
                                  bgcolor=ft.Colors.TRANSPARENT)
        left = ft.Text(f"{seconds}s", size=12, color=soft)

        def run_undo(_):
            close_snack(bar)
            undo()

        actions: list[ft.Control] = [left]
        if undo:
            actions.append(ft.TextButton(
                content=ft.Text("UNDO", weight=ft.FontWeight.BOLD,
                                color=ft.Colors.INVERSE_PRIMARY), on_click=run_undo))
        actions.append(ft.IconButton(icon=ft.Icons.CLOSE_ROUNDED, icon_size=18, icon_color=soft,
                                     tooltip="Dismiss", on_click=lambda _: close_snack(bar)))
        card_body = ft.Column(tight=True, spacing=0, controls=[
            ft.Container(
                padding=ft.Padding.only(left=14, top=8, right=4, bottom=8),
                content=ft.Row(spacing=12, controls=[
                    ft.Icon(symbol, size=22, color=accent),
                    ft.Column(expand=True, tight=True, spacing=0, controls=[
                        ft.Text(title or heading, size=14, weight=ft.FontWeight.BOLD,
                                color=light),
                        ft.Text(message, size=12, color=soft, max_lines=2,
                                overflow=ft.TextOverflow.ELLIPSIS)]),
                    ft.Row(spacing=2, tight=True, controls=actions)])),
            progress])
        bar = ft.SnackBar(
            content=card_body, bgcolor=ft.Colors.INVERSE_SURFACE, padding=0,
            shape=ft.RoundedRectangleBorder(radius=12), elevation=6,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            dismiss_direction=ft.DismissDirection.HORIZONTAL,  # swipe away
            width=None if mobile else 440, persist=False, duration=seconds * 1000,
            behavior=ft.SnackBarBehavior.FLOATING)
        active["snack"] = bar

        async def countdown():
            end = time.monotonic() + seconds
            while (bar.open and active["snack"] is bar
                   and (remaining := end - time.monotonic()) > 0):
                progress.value = remaining / seconds
                left.value = f"{int(remaining) + 1}s"
                try:
                    card_body.update()  # redraw only the snack bar
                except RuntimeError:  # already removed from the screen
                    return
                await asyncio.sleep(0.1)
            close_snack(bar)

        page.show_dialog(bar)
        page.run_task(countdown)

    def undoable(message, action, title="Updated"):
        def snapshot():
            return copy.deepcopy({"students": students, "courses": courses})

        before = snapshot()
        action()
        after = snapshot()
        commit()

        deadline = time.monotonic() + 10

        def undo():
            if time.monotonic() > deadline:
                toast("Undo is only available for 10 seconds.", "warning", title="Time is up")
                return
            if snapshot() != after:
                toast("The data changed after this action.", "warning", title="Can’t undo")
                return
            for target, key in ((students, "students"), (courses, "courses")):
                target.clear()
                target.update(before[key])
            commit()

        toast(message, "info", 10, undo, title)

    def commit():
        save()
        pending.clear()  # everything in memory is saved now
        show()

    def settle():
        """Before leaving a screen, save waiting grades and cancel their timers."""
        if pending:
            save()
            pending.clear()

    history: list[dict] = []  # screens visited, newest last

    def screen_id(state):
        page_name = state["page"]
        return (page_name,
                (state["course"], state["tab"]) if page_name == "course" else None,
                state["settings"] if page_name == "settings" else None)

    def go(**to):
        before = {k: nav[k] for k in ("page", "course", "tab", "day", "settings")}
        settle()
        nav.update(limit=30, direction=1)
        nav.update(to)
        if screen_id(before) != screen_id(nav):
            history.append(before)
            del history[:-50]
        show()

    def prune_history():
        """Drop deleted courses and repeats of the current screen."""
        while history and (screen_id(history[-1]) == screen_id(nav) or (
                history[-1]["page"] == "course" and history[-1]["course"] not in courses)):
            history.pop()

    def go_back():
        prune_history()
        if history:
            settle()
            nav.update(limit=30, direction=-1)
            nav.update(history.pop())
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

    def link_attendance(changed, present, online):
        """Online students are present; absent students are not online."""
        if changed is online and online.value:
            present.value = True
        elif changed is present and not present.value:
            online.value = False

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

    def dialog(title, controls, on_ok, ok="Save", width=380, height=None, changes=True):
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
            if changes:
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

    def menu(items, ic=ft.Icons.MORE_VERT, tip="More"):
        """items: (label, icon, action, disabled)"""
        return ft.PopupMenuButton(icon=ic, tooltip=tip, items=[
            ft.PopupMenuItem(content=label, icon=i, disabled=off,
                             on_click=lambda _, a=action: a())
            for label, i, action, off in items])

    def actions_for(items):
        """Icon buttons on desktop, one overflow menu on phones."""
        if mobile:
            return [menu(items)]
        return [icon(i, label, action, off) for label, i, action, off in items]

    def searchable(records, make_row, empty):
        """A search box over records [(key, searchable text)]."""
        rows = (ft.ResponsiveRow(spacing=8, run_spacing=8) if mobile
                else ft.Column(spacing=8, horizontal_alignment=ft.CrossAxisAlignment.STRETCH))

        texts = [(k, t.casefold()) for k, t in records]
        found: list = []
        typing_id = {"n": 0}

        def build_row(key):
            row = make_row(key)
            if mobile:  # one column on phones, two on wide phones and tablets
                row.col = {"xs": 12, "md": 6}
            return row

        def more_button(left):
            button = ft.TextButton(content=f"Show more ({left} left)", on_click=load_more)
            if mobile:
                button.col = 12
            return button

        def fill(query=""):
            q = query.casefold()
            found[:] = [k for k, t in texts if q in t]
            limit = nav["limit"]
            shown: list[ft.Control] = [build_row(k) for k in found[:limit]]
            if len(found) > limit:
                shown.append(more_button(len(found) - limit))
            rows.controls = shown or [ft.Text(empty)]

        def load_more(_=None):
            start = nav["limit"]
            if start >= len(found):
                return
            nav["limit"] = start + 30
            rows.controls.pop()  # the old "Show more" button
            rows.controls.extend(build_row(k) for k in found[start:start + 30])
            if len(found) > nav["limit"]:
                rows.controls.append(more_button(len(found) - nav["limit"]))
            rows.update()

        async def typed(e):
            typing_id["n"] += 1
            ticket = typing_id["n"]
            await asyncio.sleep(0.2)  # wait until typing pauses
            if ticket == typing_id["n"]:
                nav["limit"] = 30
                fill(e.control.value or "")
                rows.update()

        nav["more"] = load_more
        fill()
        return ft.Column(horizontal_alignment=ft.CrossAxisAlignment.STRETCH, controls=[
            ft.TextField(hint_text="Search", prefix_icon=ft.Icons.SEARCH,
                         border_radius=20, on_change=typed), rows])

    # ---------- Students ----------
    def enroll(cid, sid):
        courses[cid]["students"].setdefault(sid, datetime.now().strftime("%Y-%m-%d %H:%M"))

    def student_form(sid="", cid=""):
        if sid and is_locked(db, sid):
            toast("Unlock the course in its settings first.", "warning", title="Student is locked")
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
            toast("Unlock the course in its settings first.", "warning", title="Student is locked")
            return

        def ok():
            students.pop(sid, None)
            for c in courses.values():
                c["students"].pop(sid, None)
                for day in c["days"].values():
                    day["marks"].pop(sid, None)

        undoable(f"{students[sid]['name']} was removed from all courses.", ok, "Student deleted")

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
        if len(actions) == 1:  # a single overflow menu
            info.expand = True
            return card(ft.Row(controls=[info, *actions]))
        return card(ft.Column(spacing=8, controls=[
            info, ft.Row(wrap=True, run_spacing=8, controls=actions)]))

    # ---------- Import / export ----------
    async def import_file(cid=""):
        files = await ft.FilePicker().pick_files(allowed_extensions=["csv", "xlsx"])
        if not files or not files[0].path:
            return
        try:
            rows = await asyncio.to_thread(
                read_table, files[0].path, copy.deepcopy(db["settings"]["columns"]))
        except Exception as error:  # bad file, missing openpyxl, wrong encoding
            toast(str(error), "error", 8, title="Import failed")
            return
        added, updated, unchanged, skipped = merge_rows(db, rows)
        if cid:
            for key in added + updated + unchanged:
                enroll(cid, key)
        commit()
        result = (f"Added {len(added)}, updated {len(updated)}, "
                  f"unchanged {len(unchanged)}, skipped {len(skipped)}.")
        if skipped:
            dialog("Import summary", [ft.Text(result), *[ft.Text(x) for x in skipped]],
                   lambda: None, "Close", width=420, height=360, changes=False)
        else:
            toast(result, title="Import complete")

    async def export_file(kind, cid=""):
        ids = list(courses[cid]["students"]) if cid else list(students)
        try:
            data = await asyncio.to_thread(
                export_bytes, copy.deepcopy(db), kind, ids, [cid] if cid else list(courses))
            phone = page.web or page.platform in (ft.PagePlatform.ANDROID,
                                                  ft.PagePlatform.IOS)
            path = await ft.FilePicker().save_file(
                file_name=f"students.{kind}", allowed_extensions=[kind],
                src_bytes=data if phone else None)
            if path and not phone:
                Path(path).write_bytes(data)
            if path or page.web:
                toast(f"Saved as {Path(path).name if path else f'students.{kind}'}", title="Export complete")
        except Exception as error:
            toast(str(error), "error", 8, title="Export failed")

    def file_buttons(cid="", locked=False):
        if mobile:
            return [menu([
                ("Import CSV/XLSX", ft.Icons.UPLOAD_FILE,
                 lambda: page.run_task(import_file, cid), locked),
                ("Export CSV", ft.Icons.DOWNLOAD,
                 lambda: page.run_task(export_file, "csv", cid), False),
                ("Export XLSX", ft.Icons.DOWNLOAD,
                 lambda: page.run_task(export_file, "xlsx", cid), False),
                ("Export columns", ft.Icons.VIEW_COLUMN,
                 lambda: go(page="settings", settings="Export columns"), False)],
                ft.Icons.IMPORT_EXPORT, "Import and export")]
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
        if cid not in courses:
            return

        def remove():
            courses.pop(cid)
            nav.update(page="courses", course="")

        undoable(f"{courses[cid]['name']} and its attendance were removed.", remove, "Course deleted")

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

            undoable(f"{students[sid]['name']} is no longer in this course.", ok, "Student removed")

        def row(sid):
            return student_row(sid, f"Enrolled {c['students'][sid]}  |  {details(sid)}", [
                *actions_for([
                    ("Edit", ft.Icons.EDIT, lambda: student_form(sid), c["locked"]),
                    ("Remove", ft.Icons.PERSON_REMOVE, lambda: remove(sid), c["locked"])])])

        return ft.Column(controls=[
            ft.Row(wrap=True, controls=[
                *([] if mobile else [btn("New student", ft.Icons.PERSON_ADD,
                                         lambda: student_form(cid=cid), disabled=blocked)]),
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

        picks: dict = {}  # student id: (present, online), new days only
        lines: list[ft.Control] = []

        def link(present, online, changed):
            link_attendance(changed, present, online)
            page.update()

        def everyone(value):
            for present, online in picks.values():
                present.value = value
                if not value:
                    online.value = False
            page.update()

        if not key:
            for sid in courses[cid]["students"]:
                present, online = ft.Checkbox(label="Present"), ft.Checkbox(label="Online")
                present.on_change = lambda _, p=present, o=online: link(p, o, p)
                online.on_change = lambda _, p=present, o=online: link(p, o, o)
                picks[sid] = (present, online)
                lines.append(ft.Column(spacing=0, controls=[
                    ft.Text(students[sid]["name"], weight=ft.FontWeight.BOLD),
                    ft.Row(wrap=True, controls=[present, online])]))
            if lines:
                lines.insert(0, ft.Row(wrap=True, controls=[
                    ft.TextButton(content="All present", on_click=lambda _: everyone(True)),
                    ft.TextButton(content="All absent", on_click=lambda _: everyone(False))]))

        def ok():
            if not (name.value or "").strip():
                return "Enter a name for this day."
            new_key = key or uuid.uuid4().hex
            days[new_key] = {"name": name.value.strip(), "date": chosen["date"],
                             "marks": old.get("marks", {}) if key else {
                                 sid: {"present": bool(p.value), "online": bool(o.value)}
                                 for sid, (p, o) in picks.items()}}
            nav["day"], nav["filter"] = new_key, "All"

        dialog("Edit day" if key else "New day", [
            name, shown, ft.OutlinedButton(content="Choose date", icon=ft.Icons.CALENDAR_MONTH,
                                           on_click=choose), *lines], ok,
               width=420, height=460 if lines else None)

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
            ft.Row(wrap=True, controls=file_buttons(cid, c["locked"]) if mobile else [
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

        def flush(sid):
            day = courses.get(cid, {}).get("days", {}).get(current)
            if day and sid in day["marks"]:
                upsert_mark(current, sid, day["marks"][sid])

        async def write_later(sid, ticket):
            await asyncio.sleep(0.4)
            if pending.get((current, sid)) == ticket:
                pending.pop((current, sid))
                flush(sid)

        def mark(sid, key, value, later=False):
            marks.setdefault(sid, {})[key] = value
            if later:
                pending[current, sid] = ticket = next(tickets)
                page.run_task(write_later, sid, ticket)
            else:
                upsert_mark(current, sid, marks[sid])
            count()
            summary.update()

        def all_present():
            for sid in c["students"]:
                marks.setdefault(sid, {})["present"] = True

        def all_absent():
            for sid in c["students"]:
                marks.setdefault(sid, {}).update(present=False, online=False)

        def matches(sid):
            m = marks.get(sid, {})
            here, online = bool(m.get("present")), bool(m.get("online"))
            return {"All": True, "Present": here, "Absent": not here,
                    "Online": here and online, "Offline": here and not online}[nav["filter"]]

        shown = [i for i in c["students"] if matches(i)]
        filters: list[ft.Control] = [
            ft.Chip(label=ft.Text(f), selected=nav["filter"] == f,
                    on_select=lambda _, f=f: go(filter=f))
            for f in ("All", "Present", "Absent", "Online", "Offline")]

        def row(sid):
            m = marks.get(sid, {})
            top_grade = c["max_grade"]
            saved = m.get("grade")
            grade = ft.TextField(
                label=f"Grade / {top_grade:g}" if m.get("present") else "Not counted",
                width=None if mobile else 130, dense=True,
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
                    mark(sid, "grade", value, later=True)
                grade.update()

            grade.on_change = graded
            grade.on_blur = lambda _: flush(sid)

            def toggled(key):
                link_attendance(online if key == "online" else present, present, online)
                marks.setdefault(sid, {})["online"] = bool(online.value)
                mark(sid, "present", bool(present.value))  # writes the whole row
                grade.disabled = not present.value
                grade.label = f"Grade / {top_grade:g}" if present.value else "Not counted"
                for control in (present, online, grade):
                    control.update()

            def toggle(label, key):
                return ft.Switch(label=label, value=m.get(key, False), disabled=c["locked"],
                                 on_change=lambda _: toggled(key))

            present, online = toggle("Present", "present"), toggle("Online", "online")

            return student_row(sid, students[sid].get("id", ""), [
                present, online, grade])

        count()
        return ft.Column(controls=top + [
            summary,
            ft.Row(wrap=True, controls=[
                btn("Mark all present", ft.Icons.DONE_ALL,
                    lambda: undoable("Every student is marked present.", all_present, "All present"), disabled=c["locked"]),
                btn("Mark all absent", ft.Icons.REMOVE_DONE,
                    lambda: undoable("Every student is marked absent.", all_absent, "All absent"), disabled=c["locked"]),
                btn("Clear day", ft.Icons.CLEAR_ALL,
                    lambda: undoable("All marks for this day were cleared.", marks.clear, "Day cleared"),
                    disabled=c["locked"]),
                icon(ft.Icons.EDIT, "Rename or change date",
                     lambda: day_form(cid, current), c["locked"]),
                icon(ft.Icons.DELETE, "Delete this day",
                     lambda: undoable("The day and its marks were removed.",
                                      lambda: days.pop(current, None), "Day deleted"),
                     c["locked"])]),
            ft.Row(wrap=True, controls=filters),
            searchable([(i, students[i]["name"]) for i in shown], row,
                       "No students match." if c["students"]
                       else "Add students to this course first.")])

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
                toast(f"Enter a positive number, at least {highest:g}.", "warning", title="Check the full grade")
                return
            c["max_grade"] = value
            c["name"] = (name.value or "").strip() or c["name"]
            c["description"] = about.value or ""
            commit()
            toast("Your course changes are saved.", title="Course saved")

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
        columns = db["settings"]["columns"]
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
            if mobile:  # dragging would fight with page scrolling
                return body
            return ft.Draggable(group="data", data=source, content=body)

        def item(i, col):
            parts: list[ft.Control] = [
                ft.TextField(
                    value=col["title"], expand=True, dense=True,
                    label=f"Data: {sources.get(col['source'], col['source'])}",
                    disabled=col["source"] in ("days", "extra"),
                    on_change=lambda e: rename(e, col))]
            if mobile:
                parts.append(menu([(label, None, lambda k=k: replace(i, k), False)
                                   for k, label in sources.items()],
                                  ft.Icons.SWAP_HORIZ, "Change data"))
            parts.append(icon(ft.Icons.DELETE, "Delete column", lambda: remove(i)))
            line = ft.Container(
                content=ft.Row(controls=parts), height=80 if mobile else 68, padding=8, border_radius=14,
                bgcolor=ft.Colors.SURFACE_CONTAINER,
                margin=ft.Margin.only(right=0 if mobile else 40, bottom=8))
            if mobile:
                return line
            return ft.DragTarget(group="data", content=line,
                                 on_accept=lambda e: replace(i, e.src.data))

        return ft.Column(controls=[
            ft.Text("Tap data to add a column. Long-press a column to reorder it." if mobile else
                    "Drag data onto a column to change it, or click data to add one. "
                    "Drag the handle to reorder."),
            ft.Row(wrap=True, controls=[chip(k, v) for k, v in sources.items()]),
            ft.ReorderableListView(
                height=(88 if mobile else 76) * len(columns) + 8, on_reorder=reorder,
                controls=[item(i, col) for i, col in enumerate(columns)]),
            ft.Row(wrap=True, controls=[
                *([] if mobile else [ft.DragTarget(
                    group="data", on_accept=lambda e: add(e.src.data),
                    content=ft.Container(
                        content=ft.Text("Drop here for a new column"), padding=12,
                        border=ft.Border.all(1, ft.Colors.PRIMARY), border_radius=10))]),
                btn("Reset layout", ft.Icons.RESTART_ALT, reset)])])

    def backups_tab():
        def make():
            backup("manual")
            toast("A copy of your data is saved.", title="Backup created")
            show()

        def bring_back(path):
            def ok():
                restore(db, path)
                nonlocal students, courses
                students, courses = db["students"], db["courses"]

            confirm(f"Restore {backup_label(path)}?", ok, "Restore")

        def discard(path):
            confirm(f"Delete backup from {backup_label(path)}?",
                    lambda: path.unlink(missing_ok=True))

        rows: list[ft.Control] = [card(ft.Row(controls=[
            ft.Text(backup_label(path), expand=True),
            icon(ft.Icons.RESTORE, "Restore", lambda p=path: bring_back(p)),
            icon(ft.Icons.DELETE, "Delete backup", lambda p=path: discard(p))]))
            for path in list_backups()]
        return ft.Column(controls=[
            ft.Text("A backup is made every time the app opens."),
            btn("Back up now", ft.Icons.BACKUP, make),
            ft.Column(spacing=8, controls=rows or [ft.Text("No backups yet.")])])

    def settings_screen():
        tabs: list[ft.Control] = [
            ft.Chip(label=ft.Text(t), selected=nav["settings"] == t,
                    on_select=lambda _, t=t: go(settings=t))
            for t in ("Export columns", "Backups")]
        build = columns_tab if nav["settings"] == "Export columns" else backups_tab
        return ft.Column(controls=[ft.Row(controls=tabs), build()])

    # ---------- Screens ----------
    def home():
        def tile(title, ic, count, target):
            return card(ft.Column(
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                controls=[ft.Icon(ic, size=72, color=ft.Colors.PRIMARY),
                          ft.Text(title, size=28, weight=ft.FontWeight.BOLD),
                          ft.Text(f"{count} saved")]),
                click=lambda _: go(page=target),
                        width=min((page.width or 360) - 48, 320) if mobile else 260,
                        height=180 if mobile else 200)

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

        return ft.Column(controls=[
            *([] if mobile else [btn("New course", ft.Icons.ADD, new_course)]),
            searchable([(k, c["name"]) for k, c in courses.items()], row,
                       "No courses yet. Create your first one.")])

    def students_screen():
        def row(sid):
            joined = ", ".join(c["name"] for c in courses.values() if sid in c["students"])
            return student_row(sid, f"{details(sid)}\nCourses: {joined or 'none'}", [
                *actions_for([
                    ("Edit", ft.Icons.EDIT, lambda: student_form(sid), is_locked(db, sid)),
                    ("Delete", ft.Icons.DELETE, lambda: delete_student(sid), False)])])

        return ft.Column(controls=[
            ft.Row(wrap=True, controls=[
                *([] if mobile else [btn("New student", ft.Icons.PERSON_ADD, student_form)]),
                *file_buttons()]),
            searchable([(i, f"{students[i]['name']} {details(i)}") for i in students],
                       row, "No students yet. Add or import some.")])

    switcher = ft.AnimatedSwitcher(
        content=ft.Container(), expand=True, duration=420, reverse_duration=200,
        switch_in_curve=ft.AnimationCurve.EASE_OUT,
        switch_out_curve=ft.AnimationCurve.EASE_IN)

    async def slide_in(screen):
        await asyncio.sleep(0.02)  # let the start position reach the screen
        screen.offset, screen.scale = ft.Offset(0, 0), 1
        page.update()

    def near_bottom(e):
        if nav["more"] and e.pixels >= e.max_scroll_extent - 400:
            nav["more"]()

    def show():
        where, cid = nav["page"], nav["course"]
        nav["more"] = None
        title = {"home": "Student Management", "courses": "Courses",
                 "students": "Students", "settings": "Settings"}.get(where) or courses[cid]["name"]
        if where == "course":
            tabs: list[ft.Control] = [
                ft.Chip(label=ft.Text(t), selected=nav["tab"] == t,
                        on_select=lambda _, t=t: go(tab=t))
                for t in ("Students", "Attendance", "Settings")]
            build = {"Students": students_tab, "Attendance": attendance_tab,
                     "Settings": settings_tab}[nav["tab"]]
            body = ft.Column(controls=[ft.Row(wrap=True, controls=tabs), build(cid)])
        else:
            body = {"home": home, "courses": courses_screen,
                    "students": students_screen,
                    "settings": settings_screen}[where]()
        prune_history()
        key = (where, cid, nav["tab"], nav["settings"])
        changed = nav["shown"] != key
        if where == "home" and (page.height or 700) >= 540:
            area = body  # enough room: keep the tiles centred
        else:
            if changed or nav["scroller"] is None:
                nav["scroller"] = ft.Column(
                    expand=True, scroll=ft.ScrollMode.AUTO,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                    scroll_interval=100, on_scroll=near_bottom)
            area = nav["scroller"]  # reused, so saving keeps the scroll position
            spacer = [ft.Container(height=80)] if mobile else []
            area.controls = [body, *spacer]
        theme = theme_slot
        if mobile:
            page.appbar = ft.AppBar(
                title=ft.Text(title), actions=[theme],
                bgcolor=ft.Colors.SURFACE_CONTAINER,
                automatically_imply_leading=False,
                leading=icon(ft.Icons.ARROW_BACK, "Back", go_back) if history else None)
            page.floating_action_button = floating_button(where, cid)
            view = ft.Column(expand=True, controls=[area],
                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        else:
            header = ft.Row(controls=[
                icon(ft.Icons.ARROW_BACK, "Back", go_back, not history),
                ft.Text(title, size=22, weight=ft.FontWeight.BOLD, expand=True,
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                theme])
            view = ft.Column(expand=True, controls=[header, area],
                             horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        bar.selected_index = rail.selected_index = {"home": 0, "courses": 1, "course": 1, "students": 2, "settings": 3}[where]
        if changed:  # animate only when moving between screens
            entering = ft.Container(
                content=view, expand=True, offset=ft.Offset(0.22 * nav["direction"], 0),
                scale=0.94,
                animate_offset=ft.Animation(420, ft.AnimationCurve.EASE_OUT_CUBIC),
                animate_scale=ft.Animation(420, ft.AnimationCurve.EASE_OUT_CUBIC))
            switcher.content = entering
            nav["shown"] = key
            page.run_task(slide_in, entering)
        else:
            if isinstance(switcher.content, ft.Container):
                switcher.content.content = view
        page.update()

    def floating_button(where, cid):
        if where == "courses":
            label, action = "New course", new_course
        elif where == "students":
            label, action = "New student", student_form
        elif where == "course" and nav["tab"] == "Attendance" and not courses[cid]["locked"]:
            label, action = "Add day", lambda: day_form(cid)
        elif (where == "course" and nav["tab"] == "Students"
              and not (courses[cid]["locked"] or courses[cid]["no_add"])):
            label, action = "New student", lambda: student_form(cid=cid)
        else:
            return None
        return ft.FloatingActionButton(icon=ft.Icons.ADD, tooltip=label,
                                       on_click=lambda _: action())

    def resized(_):
        if nav["page"] == "home" and not modal:  # re-centre after rotating
            show()

    def theme_icon():
        dark = page.theme_mode == ft.ThemeMode.DARK
        return ft.IconButton(
            icon=ft.Icons.LIGHT_MODE_ROUNDED if dark else ft.Icons.DARK_MODE_ROUNDED,
            tooltip="Light mode" if dark else "Dark mode",
            on_click=lambda _: page.run_task(toggle_theme))

    theme_slot = ft.AnimatedSwitcher(
        content=theme_icon(), duration=450, reverse_duration=200,
        transition=ft.AnimatedSwitcherTransition.ROTATION)
    switching = {"on": False}

    async def toggle_theme():
        if switching["on"]:
            return
        switching["on"] = True
        to_light = page.theme_mode == ft.ThemeMode.DARK
        # a circle in the new background colour grows from the theme button
        size = 2.4 * max(page.width or 1000, page.height or 800)
        circle = ft.Container(
            width=size, height=size, border_radius=size, right=-size / 2 + 36,
            top=-size / 2 + 36, bgcolor="#F5FBF5" if to_light else "#0F1512", scale=0,
            animate_scale=ft.Animation(450, ft.AnimationCurve.EASE_IN_OUT_CUBIC),
            animate_opacity=ft.Animation(300, ft.AnimationCurve.EASE_OUT))
        try:
            page.overlay.append(circle)
            page.update()
            await asyncio.sleep(0.02)
            circle.scale = 1
            page.update()
            await asyncio.sleep(0.45)
            page.theme_mode = ft.ThemeMode.LIGHT if to_light else ft.ThemeMode.DARK
            theme_slot.content = theme_icon()
            db["settings"]["theme"] = "light" if to_light else "dark"
            save()
            page.update()
            await asyncio.sleep(0.05)
            circle.opacity = 0  # fade away to show the new theme
            page.update()
            await asyncio.sleep(0.3)
        finally:
            page.overlay.remove(circle)
            switching["on"] = False
            page.update()

    async def back_pressed(e):
        leave = False
        if modal:
            press(0)
        else:
            prune_history()
            if history:
                go_back()
            else:
                leave = True
        result = e.control.confirm_pop(leave)
        if inspect.isawaitable(result):
            await result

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
        page.on_resize = resized
        page.views[0].can_pop = False
        page.views[0].on_confirm_pop = back_pressed
        page.add(ft.SafeArea(content=switcher, expand=True))
    else:
        page.add(ft.Row(expand=True, controls=[rail, ft.VerticalDivider(width=1), switcher]))
    show()


if __name__ == "__main__":
    ft.run(main)