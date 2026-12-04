import json
import re

import frappe

from frappe.utils.pdf import get_pdf

from frappe.utils import (
    add_days,
    get_first_day,
    get_last_day,
    add_months,
    escape_html,
    flt,
    formatdate,
    getdate,
    nowdate
)

from backend_custom_app.api.dashboard import summarize_student_attendance
from backend_custom_app.api.permissions import (
    get_instructor_courses,
    get_instructor_groups,
    get_instructor_record,
    get_instructor_students,
    get_student_record,
    is_instructor_portal,
    is_staff,
    is_student_portal,
    require_education_access,
    require_education_scope,
    require_staff,
)


# =========================================================
# HELPER FUNCTIONS
# =========================================================

def _existing_fields(doctype, fields):
    """
    Return only fields that actually exist in the DocType.

    This keeps the dashboard APIs safe when optional fields
    differ between Education versions or customizations.

    Standard columns (name, owner, creation, ...) are not DocFields, so
    they are checked against ``meta.default_fields`` - otherwise passing
    ``name`` here would silently drop it and every row would come back
    without an id.
    """
    meta = frappe.get_meta(doctype)

    existing = []

    for field in fields:
        if field in meta.default_fields or meta.has_field(field):
            existing.append(field)

    return existing


def _safe_value(value):
    """
    Convert None values into empty strings for frontend use.
    """
    return value if value is not None else ""


def _student_standard(student, groups=None, program=None):
    standard = ""

    if frappe.db.has_column("Student", "standard"):
        standard = frappe.db.get_value("Student", student, "standard") or ""

    if not standard and frappe.db.has_column("Student", "division"):
        division = frappe.db.get_value("Student", student, "division")
        if division:
            standard = frappe.db.get_value("Division", division, "standard") or ""

    if not standard and groups:
        for group in groups:
            group_program = frappe.db.get_value("Student Group", group, "program")
            if group_program:
                standard = (
                    frappe.db.get_value("Program", group_program, "program_name")
                    or group_program
                )
                break

    if not standard and program:
        standard = frappe.db.get_value("Program", program, "program_name") or program

    return standard or ""


def _get_student_results(student):
    results = []

    rows = frappe.get_all(
        "Assessment Result",
        filters={"student": student, "docstatus": 1},
        fields=[
            "name",
            "assessment_plan",
            "course",
            "program",
            "academic_year",
            "academic_term",
            "student_group",
            "maximum_score",
            "total_score",
            "grade",
            "comment",
            "creation",
        ],
        order_by="creation desc",
        limit_page_length=100,
    )

    plan_dates = {}
    plan_groups = {}
    for row in rows:
        if row.assessment_plan and row.assessment_plan not in plan_dates:
            plan_dates[row.assessment_plan] = frappe.db.get_value(
                "Assessment Plan", row.assessment_plan, "schedule_date"
            )
            plan_groups[row.assessment_plan] = _assessment_group(row.assessment_plan)

    def _assessment_date(row):
        value = plan_dates.get(row.assessment_plan)

        if hasattr(value, "isoformat"):
            value = value.isoformat()

        return str(value or row.creation or "")

    rows = sorted(rows, key=_assessment_date, reverse=True)

    for row in rows:
        course_name = frappe.db.get_value("Course", row.course, "course_name") or (
            row.course or ""
        )

        plan_name = ""
        if row.assessment_plan:
            plan_name = (
                frappe.db.get_value(
                    "Assessment Plan", row.assessment_plan, "assessment_name"
                )
                or row.assessment_plan
            )

        subject_name = course_name

        if not subject_name and row.assessment_plan:
            plan_course = frappe.db.get_value(
                "Assessment Plan", row.assessment_plan, "course"
            )
            subject_name = (
                frappe.db.get_value("Course", plan_course, "course_name")
                or plan_course
                or ""
            )

        details = [
            {
                "criteria": detail.assessment_criteria or "",
                "maximumScore": detail.maximum_score or 0,
                "score": detail.score or 0,
                "grade": detail.grade or "",
            }
            for detail in frappe.get_all(
                "Assessment Result Detail",
                filters={"parent": row.name},
                fields=[
                    "assessment_criteria",
                    "maximum_score",
                    "score",
                    "grade",
                ],
                order_by="idx asc",
            )
        ]

        ag = plan_groups.get(row.assessment_plan) or ""
        results.append({
            "id": row.name,
            "assessmentId": row.assessment_plan or "",
            "assessment": plan_name,
            "assessmentGroup": ag,
            "course": course_name,
            "subject": subject_name,
            "program": row.program or "",
            "academicYear": row.academic_year or "",
            "academicTerm": row.academic_term or "",
            "group": row.student_group or "",
            "maximumScore": row.maximum_score or 0,
            "totalScore": row.total_score or 0,
            "grade": row.grade or "",
            "comment": row.comment or "",
            "details": details,
        })

    return results


def _student_assessment_rows(student):
    return frappe.get_all(
        "Assessment Result",
        filters={"student": student, "docstatus": 1},
        fields=["assessment_plan"],
        order_by="creation desc",
        limit_page_length=0,
    )


def _assessment_label(plan):
    if not plan:
        return ""
    return str(frappe.db.get_value("Assessment Plan", plan, "assessment_name") or plan)


def _assessment_group(plan):
    if not plan:
        return ""
    return str(frappe.db.get_value("Assessment Plan", plan, "assessment_group") or "")


def _all_assessment_groups():
    rows = frappe.get_all(
        "Assessment Group",
        fields=["name", "parent_assessment_group", "is_group"],
        order_by="name asc",
    )
    by_parent = {}
    parents = {}
    is_group_map = {}
    for row in rows:
        name = str(row.name or "")
        parent = str(row.parent_assessment_group or "")
        if not name:
            continue
        parents[name] = parent
        is_group_map[name] = int(row.is_group or 0)
        by_parent.setdefault(parent, []).append(name)
    return parents, by_parent, is_group_map


def _descendants_of(group_name, by_parent):
    out = []
    stack = list(by_parent.get(group_name, []))
    seen = set()
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        out.append(cur)
        children = by_parent.get(cur, [])
        for child in children:
            if child not in seen:
                stack.append(child)
    return out


# =========================================================
# EDUCATION DASHBOARD
# =========================================================


def _normalize_dashboard_dates(start_date=None, end_date=None):
    """Return a safe start/end pair for the dashboard range."""
    today = getdate(nowdate())

    def _as_date(value):
        if not value:
            return None

        try:
            return getdate(value)
        except Exception:
            return None

    start = _as_date(start_date) or today
    end = _as_date(end_date) or today

    if start > end:
        start, end = end, start

    return start, end


@frappe.whitelist()
def get_dashboard(start_date=None, end_date=None):

    require_education_scope()

    if is_student_portal():
        return _student_dashboard(*_normalize_dashboard_dates(start_date, end_date))

    if is_instructor_portal():
        return _instructor_dashboard(*_normalize_dashboard_dates(start_date, end_date))

    # Staff dashboard: default to the 1st of the current month up to
    # today so the attendance figures always describe a real range
    # instead of "everything that has ever been recorded".
    if not start_date and not end_date:
        start_date, end_date = get_first_day(nowdate()), nowdate()

    return _admin_dashboard(*_normalize_dashboard_dates(start_date, end_date))


def _validate_student_attendance_dates(start_date=None, end_date=None):
    today = getdate(nowdate())
    start_value = str(start_date or "").strip()
    end_value = str(end_date or "").strip()

    if not start_value and not end_value:
        return today, today

    if not start_value or not end_value:
        frappe.throw(
            "Both start date and end date are required.",
            frappe.ValidationError,
        )

    try:
        start = getdate(start_value)
        end = getdate(end_value)
    except Exception:
        frappe.throw(
            "Enter valid start and end dates.",
            frappe.ValidationError,
        )

    if start > end:
        frappe.throw(
            "Start date cannot be later than end date.",
            frappe.ValidationError,
        )

    return start, end


def _get_instructor_students_attendance(
    start_date=None,
    end_date=None,
    student_group=None,
):
    user = frappe.session.user

    if not is_instructor_portal(user):
        frappe.throw(
            "This dashboard is only available to instructor accounts.",
            frappe.PermissionError,
        )

    groups = get_instructor_groups(user)
    start, end = _validate_student_attendance_dates(start_date, end_date)
    selected_group = str(student_group or "").strip()

    if selected_group and selected_group not in groups:
        frappe.throw(
            "Student group is not assigned to this instructor.",
            frappe.PermissionError,
        )

    students = sorted(set(get_instructor_students(user)))
    enabled_students = []

    if students:
        enabled_students = frappe.get_all(
            "Student",
            filters={"name": ["in", students], "enabled": 1},
            pluck="name",
            limit_page_length=0,
        )

    summary = summarize_student_attendance(
        {"from_date": start.isoformat(), "to_date": end.isoformat()},
        {"student_group": selected_group, "docstatus": "Submitted"},
        allowed_groups=groups,
        student_total=len(set(enabled_students)),
    )

    options = []

    if groups:
        rows = frappe.get_all(
            "Student Group",
            filters={"name": ["in", groups]},
            fields=["name", "student_group_name"],
            order_by="student_group_name asc",
            limit_page_length=0,
        )

        for row in rows:
            options.append(
                {
                    "value": row.name,
                    "label": row.student_group_name or row.name,
                }
            )

    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "student_group": selected_group,
        "student_groups": options,
        "total_students": summary["total"],
        "present": summary["present"],
        "absent": summary["absent"],
        "present_records": summary["present_records"],
        "absent_records": summary["absent_records"],
    }


@frappe.whitelist(methods=["GET"])
def get_instructor_students_attendance(
    start_date=None,
    end_date=None,
    student_group=None,
):
    try:
        return _get_instructor_students_attendance(
            start_date,
            end_date,
            student_group,
        )
    except Exception:
        frappe.logger("instructor_dashboard").exception(
            "Instructor student attendance failed for %s",
            frappe.session.user,
        )
        frappe.throw(
            "Could not load attendance. Try again.",
            frappe.ValidationError,
        )


# =========================================================
# INSTRUCTOR DASHBOARD
#
# Students and groups come only from the Student Groups that list this
# Instructor in their ``instructors`` child table - never from the whole
# school - and courses come from the assignments the Administrator
# recorded on this Instructor's own ``instructor_log`` table.
# =========================================================


def _instructor_dashboard(start_date=None, end_date=None):

    record = get_instructor_record()
    groups = get_instructor_groups()
    students = sorted(set(get_instructor_students()))

    start, end = _normalize_dashboard_dates(start_date, end_date)

    group_cards = []
    groups_by_course = {}
    groups_without_course = {}
    groups_by_program = {}

    if groups:
        for group in frappe.get_all(
            "Student Group",
            filters={"name": ["in", groups]},
            fields=[
                "name",
                "student_group_name",
                "program",
                "course",
                "batch",
                "academic_year",
                "academic_term",
            ],
        ):
            group_card = {
                "id": group.name,
                "name": group.student_group_name or group.name,
                "program": group.program or "",
                "course": frappe.db.get_value("Course", group.course, "course_name")
                or group.course
                or "",
                "batch": group.batch or "",
                "academicYear": group.academic_year or "",
                "academicTerm": group.academic_term or "",
                "studentCount": frappe.db.count(
                    "Student Group Student",
                    {"parent": group.name, "parenttype": "Student Group"},
                ),
            }
            group_cards.append(group_card)

            # Lookups used to attach an Instructor Log assignment to the
            # class that actually runs it. Every entry comes from the
            # groups this instructor teaches, never from the whole school.
            if group.course and group.course not in groups_by_course:
                groups_by_course[group.course] = group_card

            if group.program:
                if not group.course:
                    groups_without_course.setdefault(group.program, group_card)

                groups_by_program.setdefault(group.program, group_card)

    student_cards = []

    if students:
        student_rows = frappe.get_all(
            "Student",
            filters={"name": ["in", students]},
            fields=_existing_fields(
                "Student",
                [
                    "name",
                    "student_name",
                    "title",
                    "image",
                    "enabled",
                ],
            ),
            order_by="student_name asc",
            limit_page_length=500,
        )

        for student_row in student_rows:
            student_cards.append(
                {
                    "id": student_row.name,
                    "name": (
                        student_row.get("student_name")
                        or student_row.get("title")
                        or student_row.name
                    ),
                    "image": student_row.get("image") or "",
                    "enabled": student_row.get("enabled"),
                }
            )

    course_cards = []
    seen_courses = set()

    def _add_course(course_name, group_name, student_count, program="", batch=""):
        if not course_name or course_name in seen_courses:
            return

        seen_courses.add(course_name)

        course_cards.append(
            {
                "name": course_name,
                "group": group_name or "",
                "studentCount": student_count or 0,
                "program": program or "",
                "batch": batch or "",
            }
        )

    # "My Courses" is read from the Instructor Log rows the Administrator
    # wrote on this Instructor document - the actual assignment - and never
    # from another instructor's records or from the whole course list.
    assigned_courses = _instructor_log_courses(
        record,
        group_cards,
        groups_by_course,
        groups_without_course,
        groups_by_program,
    )

    for assigned in assigned_courses:
        _add_course(
            assigned["name"],
            assigned["group"],
            assigned["studentCount"],
            assigned["program"],
            assigned["batch"],
        )

    # Fallback: instructors whose Instructor Log carries no course row yet
    # still see the courses of the groups they actually teach.
    if not course_cards:
        for group in group_cards:
            course_name = group.get("course") or ""
            student_count = group.get("studentCount", 0)

            # Batch / activity based groups never set a course, so fall back
            # to the curriculum of the program the group belongs to - the
            # instructor still teaches those courses in that class.
            if not course_name:
                for program_course in frappe.get_all(
                    "Program Course",
                    filters={"parent": group.get("program") or "__none__"},
                    fields=["course", "course_name"],
                    order_by="idx asc",
                ):
                    _add_course(
                        program_course.course_name or program_course.course,
                        group.get("name") or "",
                        student_count,
                        group.get("program") or "",
                        group.get("batch") or "",
                    )

                continue

            _add_course(
                course_name,
                group.get("name") or "",
                student_count,
                group.get("program") or "",
                group.get("batch") or "",
            )

    def _session_rows(filters, limit):
        rows = frappe.get_all(
            "Course Schedule",
            filters=filters,
            fields=[
                "name",
                "student_group",
                "course",
                "room",
                "schedule_date",
                "from_time",
                "to_time",
            ],
            order_by="schedule_date asc, from_time asc",
            limit_page_length=limit,
        )

        return [
            {
                "id": row.name,
                "studentGroup": row.student_group or "",
                "course": frappe.db.get_value("Course", row.course, "course_name")
                or row.course,
                "room": row.room or "",
                "date": row.schedule_date.isoformat() if row.schedule_date else "",
                "fromTime": str(row.from_time) if row.from_time else "",
                "toTime": str(row.to_time) if row.to_time else "",
                "isToday": bool(row.schedule_date)
                and getdate(row.schedule_date) == getdate(nowdate()),
            }
            for row in rows
        ]

    instructor_name = record.name if record else "__none__"

    session_filters = {"instructor": instructor_name, "schedule_date": ["between", [start, end]]}
    scheduled_sessions = _session_rows(session_filters, 50)

    # The panel shows every class inside the selected range: without a
    # filter that range is a single day (today), with a filter the footer
    # labels the list as "filtered schedule", so both stay honest.
    today_sessions = scheduled_sessions
    upcoming_sessions = [
        session for session in scheduled_sessions if session["date"] > nowdate()
    ]

    pending_leaves = []

    if students:
        leave_rows = frappe.get_all(
            "Student Leave Application",
            filters={"student": ["in", students], "docstatus": 0},
            fields=[
                "name",
                "student",
                "student_name",
                "from_date",
                "to_date",
                "reason",
                "docstatus",
            ],
            order_by="creation desc",
            limit_page_length=20,
        )

        pending_leaves = [
            {
                "id": row.name,
                "student": row.student,
                "studentName": row.student_name or "",
                "fromDate": row.from_date.isoformat() if row.from_date else "",
                "toDate": row.to_date.isoformat() if row.to_date else "",
                "reason": row.reason or "",
                "status": "Pending",
            }
            for row in leave_rows
        ]

    attendance_stats = {"total": 0, "present": 0, "absent": 0, "leave": 0, "percentage": 0, "students": 0}

    if students:
        attendance_stats = _attendance_stats(
            {
                "student": ["in", students],
                "date": ["between", [start, end]],
            }
        )

    attendance_stats.update(
        _instructor_attendance_today_and_trend(
            students=students,
            start_date=start,
            end_date=end,
        )
    )

    instructor_payload = {
        "id": record.name if record else "",
        "name": (record.instructor_name if record else "") or "",
        "email": (record.get("custom_instructor_email") if record else "") or "",
        "status": (record.get("status") if record else "") or "",
        "image": (record.get("image") if record else "") or "",
    }

    return {
        "mode": "instructor",
        "instructor": instructor_payload,
        "students": student_cards,
        "courses": course_cards,
        "groups": group_cards,
        "students_count": len(students),
        "sessions_count": frappe.db.count("Course Schedule", {"instructor": instructor_name}),
        "today_sessions": today_sessions,
        "upcoming_sessions": upcoming_sessions,
        "pending_leave_requests": pending_leaves,
        "attendance": attendance_stats,
        "trends": _instructor_trends(attendance_stats, scheduled_sessions, start, end),
        "filters": {"start_date": start.isoformat(), "end_date": end.isoformat()},
    }


def _instructor_trends(attendance_stats, scheduled_sessions, start, end):
    """Real daily trend series (numbers, no dummy data) for key-metric sparklines."""
    trend = attendance_stats.get("trend") or []

    percentage = []
    present = []
    absent = []
    students = []
    for day in trend:
        percentage.append(day.get("percentage"))
        present.append(int(day.get("present") or 0))
        absent.append(int(day.get("absent") or 0))
        students.append(int(day.get("present") or 0))

    trend_range = attendance_stats.get("trend_range") or {}
    range_start = getdate(trend_range.get("start_date") or start)
    range_end = getdate(trend_range.get("end_date") or end)

    sessions_by_day = {}
    for session in scheduled_sessions:
        day_key = session.get("date") or ""
        if day_key:
            sessions_by_day[day_key] = sessions_by_day.get(day_key, 0) + 1

    sessions = []
    cursor = range_start
    while cursor <= range_end:
        sessions.append(sessions_by_day.get(cursor.isoformat(), 0))
        cursor = add_days(cursor, 1)

    return {
        "attendance": percentage,
        "present": present,
        "absent": absent,
        "students": students,
        "sessions": sessions,
    }


def _instructor_log_courses(
    record,
    group_cards,
    groups_by_course,
    groups_without_course,
    groups_by_program,
):
    """Course cards read from this Instructor's own ``Instructor Log`` rows.

    The Administrator assigns courses (AI, Programming Fundamentals, ...)
    on the ``instructor_log`` child table of the Instructor document, one
    row per academic year / program / course. Those rows are the actual
    assignment, so they - and not the Student Groups, which often carry no
    course at all - decide what "My Courses" shows.

    Only rows whose ``parent`` is this instructor are read, every course
    code is emitted once (the same course may be assigned for several
    programs or years) and the class shown on the card, if any, is picked
    from the groups this instructor teaches.
    """

    if not record:
        return []

    rows = frappe.get_all(
        "Instructor Log",
        filters={"parenttype": "Instructor", "parent": record.name},
        fields=["course", "program", "student_group", "idx"],
        order_by="idx asc",
        limit_page_length=0,
    )

    groups_by_id = {card.get("id"): card for card in group_cards}

    courses = []
    seen = set()

    for row in rows:
        course_code = row.course or ""

        if not course_code or course_code in seen:
            continue

        seen.add(course_code)

        group_card = (
            groups_by_id.get(row.student_group or "")
            or groups_by_course.get(course_code)
            or groups_without_course.get(row.program or "")
            or groups_by_program.get(row.program or "")
            or {}
        )

        courses.append(
            {
                "name": frappe.db.get_value("Course", course_code, "course_name")
                or course_code,
                "group": group_card.get("name") or "",
                "studentCount": group_card.get("studentCount", 0),
                "program": group_card.get("program") or row.program or "",
                "batch": group_card.get("batch") or "",
            }
        )

    return courses


def _instructor_attendance_today_and_trend(
    students,
    start_date=None,
    end_date=None,
    days=14,
):
    """Today's attendance snapshot + a daily trend for the last ``days``.

    The range defaults to the last 14 calendar days. When callers provide a
    date range, the trend is limited to that selected window so filters visibly
    affect the data returned to the dashboard.
    """

    if isinstance(end_date, str):
        end_date = getdate(end_date)

    if isinstance(start_date, str):
        start_date = getdate(start_date)

    effective_end = end_date or getdate(nowdate())
    effective_start = start_date or add_days(effective_end, -(days - 1))

    if effective_end < effective_start:
        effective_start, effective_end = effective_end, effective_start

    # Keep the requested range compact; when a wider range is selected, clamp to
    # the newest 14-day window so the chart remains readable.
    span_days = (effective_end - effective_start).days + 1
    if span_days > days:
        effective_start = add_days(effective_end, -(days - 1))

    empty = {
        "attendance_date": effective_end.isoformat(),
        "today_present": 0,
        "today_absent": 0,
        "today_leave": 0,
        "today_recorded": 0,
        "today_percentage": None,
        "trend": [],
        "trend_range": {
            "start_date": effective_start.isoformat(),
            "end_date": effective_end.isoformat(),
        },
    }

    if not students:
        return empty

    rows = frappe.get_all(
        "Student Attendance",
        filters={
            "student": ["in", students],
            "date": ["between", [effective_start, effective_end]],
            "docstatus": 1,
        },
        fields=["student", "date", "status"],
        order_by="date asc, creation asc",
    )

    by_date = {}

    for row in rows:
        date_key = row.date.isoformat() if hasattr(row.date, "isoformat") else str(row.date)
        statuses = by_date.setdefault(date_key, {})
        current = statuses.get(row.student)
        if not current or (row.status == "Present" and current != "Present"):
            statuses[row.student] = row.status or ""

    def _day_summary(date_key):
        statuses = by_date.get(date_key) or {}

        present = sum(1 for status in statuses.values() if status == "Present")
        absent = sum(1 for status in statuses.values() if status == "Absent")
        leave = sum(1 for status in statuses.values() if status == "Leave")
        recorded = len(statuses)

        parsed = getdate(date_key)

        return {
            "date": date_key,
            "label": parsed.strftime("%d %b %Y"),
            "short": parsed.strftime("%d"),
            "present": present,
            "absent": absent,
            "leave": leave,
            "recorded": recorded,
            "percentage": round((present / recorded) * 100, 1) if recorded else None,
        }

    trend = []
    cursor = effective_end

    while cursor >= effective_start:
        date_key = cursor.isoformat()
        trend.append(_day_summary(date_key))
        cursor = add_days(cursor, -1)

    trend.reverse()

    today_summary = _day_summary(effective_end.isoformat())

    return {
        "attendance_date": effective_end.isoformat(),
        "today_present": today_summary["present"],
        "today_absent": today_summary["absent"],
        "today_leave": today_summary["leave"],
        "today_recorded": today_summary["recorded"],
        "today_percentage": today_summary["percentage"],
        "trend": trend,
        "trend_range": {
            "start_date": effective_start.isoformat(),
            "end_date": effective_end.isoformat(),
        },
    }


# =========================================================
# STUDENT (LEARNER) DASHBOARD
#
# Only ever built from the Student record linked to the signed-in
# session, so a learner can never see another student or the
# school-wide statistics.
# =========================================================


def _student_dashboard(start_date=None, end_date=None):

    record = get_student_record()

    if not record:
        return {
            "mode": "student",
            "student": None,
            "profile": None,
            "message": (
                "No student record is linked to this account yet. "
                "Contact your administrator."
            ),
            "trends": {"attendance": [], "present": [], "absent": []},
        }

    student = record.name

    payload = dict(record)
    for key, value in list(payload.items()):
        if hasattr(value, "isoformat"):
            payload[key] = value.isoformat()

    # ---------------------------------------------------------
    # Academic enrollment
    # ---------------------------------------------------------

    enrollment_rows = frappe.get_all(
        "Program Enrollment",
        filters={"student": student},
        fields=[
            "name",
            "program",
            "academic_year",
            "academic_term",
            "student_batch_name",
            "student_category",
            "enrollment_date",
        ],
        order_by="creation desc",
        limit_page_length=1,
    )

    enrollment = dict(enrollment_rows[0]) if enrollment_rows else {}

    groups = frappe.get_all(
        "Student Group Student",
        filters={"student": student},
        pluck="parent",
    )

    payload.update(
        {
            "program": enrollment.get("program") or "",
            "academic_year": enrollment.get("academic_year") or "",
            "academic_term": enrollment.get("academic_term") or "",
            "batch": enrollment.get("student_batch_name") or "",
            "category": enrollment.get("student_category") or "",
            "groups": groups,
        }
    )

    # ---------------------------------------------------------
    # Profile extras: photo, address, guardians
    #
    # ``get_student_record`` deliberately returns a lean field set
    # (it is cached and reused across every learner API), so the
    # optional profile fields are read here only for this payload.
    # ---------------------------------------------------------

    profile_extra = (
        frappe.db.get_value(
            "Student",
            student,
            [
                "image",
                "address_line_1",
                "address_line_2",
                "city",
                "state",
                "pincode",
                "country",
            ],
            as_dict=True,
        )
        or {}
    )

    image = profile_extra.get("image") or ""

    if not image and record.get("user"):
        image = frappe.db.get_value("User", record.user, "user_image") or ""

    payload["image"] = image
    payload["address_line_1"] = profile_extra.get("address_line_1") or ""
    payload["address_line_2"] = profile_extra.get("address_line_2") or ""
    payload["city"] = profile_extra.get("city") or ""
    payload["state"] = profile_extra.get("state") or ""
    payload["pincode"] = profile_extra.get("pincode") or ""
    payload["country"] = profile_extra.get("country") or ""

    guardians = []

    for row in frappe.get_all(
        "Student Guardian",
        filters={"parent": student, "parenttype": "Student"},
        fields=["guardian", "guardian_name", "relation"],
        order_by="idx asc",
    ):
        guardian_detail = {}

        if row.guardian:
            guardian_detail = (
                frappe.db.get_value(
                    "Guardian",
                    row.guardian,
                    ["guardian_name", "mobile_number", "email_address"],
                    as_dict=True,
                )
                or {}
            )

        guardians.append(
            {
                "name": row.guardian_name
                or guardian_detail.get("guardian_name")
                or "",
                "relation": row.relation or "",
                "mobile": guardian_detail.get("mobile_number") or "",
                "email": guardian_detail.get("email_address") or "",
            }
        )

    payload["guardians"] = guardians

    # ---------------------------------------------------------
    # Courses / classes the learner is enrolled in
    # ---------------------------------------------------------

    courses = []

    if enrollment:
        course_rows = frappe.get_all(
            "Program Enrollment Course",
            filters={
                "parent": enrollment.get("name"),
                "parenttype": "Program Enrollment",
            },
            fields=["course", "course_name"],
        )

        for row in course_rows:
            courses.append(
                row.get("course_name")
                or row.get("course")
                or ""
            )

    if not courses:
        course_rows = frappe.get_all(
            "Student Group",
            filters={"name": ["in", groups]},
            fields=["course"],
        )
        courses = [
            frappe.db.get_value("Course", row.course, "course_name") or row.course
            for row in course_rows
            if row.get("course")
        ]

    courses = [course for course in dict.fromkeys(courses) if course]

    # ---------------------------------------------------------
    # Timetable - own groups only
    # ---------------------------------------------------------

    today = nowdate()

    sessions = []

    if groups:
        session_rows = frappe.get_all(
            "Course Schedule",
            filters={
                "student_group": ["in", groups],
                "schedule_date": [">=", today],
            },
            fields=[
                "name",
                "student_group",
                "course",
                "instructor",
                "room",
                "schedule_date",
                "from_time",
                "to_time",
            ],
            order_by="schedule_date asc, from_time asc",
            limit_page_length=20,
        )

        sessions = [
            {
                "id": row.name,
                "studentGroup": row.student_group,
                "course": frappe.db.get_value("Course", row.course, "course_name")
                or row.course,
                "instructor": frappe.db.get_value(
                    "Instructor", row.instructor, "instructor_name"
                )
                or row.instructor,
                "room": row.room,
                "date": row.schedule_date.isoformat()
                if row.schedule_date
                else "",
                "fromTime": str(row.from_time) if row.from_time else "",
                "toTime": str(row.to_time) if row.to_time else "",
                "isToday": bool(row.schedule_date)
                and str(row.schedule_date) == today,
            }
            for row in session_rows
        ]

    # ---------------------------------------------------------
    # Attendance summary
    # ---------------------------------------------------------

    attendance_rows = frappe.get_all(
        "Student Attendance",
        filters={"student": student, "docstatus": ["!=", 2]},
        fields=["name", "date", "status", "student_group", "course_schedule"],
        order_by="date desc",
        limit_page_length=200,
    )

    present = sum(1 for row in attendance_rows if row.status == "Present")
    absent = sum(1 for row in attendance_rows if row.status == "Absent")
    leave = sum(1 for row in attendance_rows if row.status == "Leave")
    total = len(attendance_rows)

    # ---------------------------------------------------------
    # Fees
    # ---------------------------------------------------------

    fees_payload = _fees_payload(student)

    # ---------------------------------------------------------
    # Recent notifications addressed to this learner
    # ---------------------------------------------------------

    notifications = get_notifications().get("notifications", [])

    # ---------------------------------------------------------
    # Pending leave applications
    # ---------------------------------------------------------

    leave_rows = frappe.get_all(
        "Student Leave Application",
        filters={"student": student},
        fields=["name", "from_date", "to_date", "docstatus", "reason"],
        order_by="creation desc",
        limit_page_length=10,
    )

    leave_applications = [
        {
            "id": row.name,
            "from_date": row.from_date.isoformat() if row.from_date else "",
            "to_date": row.to_date.isoformat() if row.to_date else "",
            "reason": row.reason or "",
            "status": {0: "Pending", 1: "Approved", 2: "Rejected"}.get(
                row.docstatus, "Pending"
            ),
        }
        for row in leave_rows
    ]

    return {
        "mode": "student",
        "student": student,
        "profile": payload,
        "courses": courses,
        "timetable": sessions,
        "attendance": {
            "total": total,
            "present": present,
            "absent": absent,
            "leave": leave,
            "attendance_percentage": round((present / total) * 100, 2)
            if total
            else 0,
            "recent": [
                {
                    "id": row.name,
                    "date": row.date.isoformat() if row.date else "",
                    "status": row.status,
                    "group": row.student_group or "",
                }
                for row in attendance_rows[:10]
            ],
        },
        "fees": fees_payload,
        "trends": _student_trends(attendance_rows),
        "notifications": notifications[:5],
        "leave_applications": leave_applications,
    }


def _student_trends(attendance_rows):
    """Real chronological cumulative-attendance trend (numbers, no dummy data)."""
    ordered = sorted(
        attendance_rows,
        key=lambda row: (row.date.isoformat() if row.date else "", row.name or ""),
    )

    attendance = []
    present_running = 0
    recorded_running = 0
    present = []
    absent = []
    present_running_count = 0
    absent_running_count = 0

    for row in ordered:
        status = row.status or ""
        if status == "Present":
            present_running += 1
            present_running_count += 1
            recorded_running += 1
        elif status == "Absent":
            absent_running_count += 1
            recorded_running += 1
        present.append(present_running_count)
        absent.append(absent_running_count)
        if recorded_running:
            attendance.append(round((present_running / recorded_running) * 100, 1))

    return {
        "attendance": attendance,
        "present": present,
        "absent": absent,
    }


def _admin_dashboard(start_date=None, end_date=None):

    # Keep the requested range in its own names: the monthly fee loop
    # below reuses ``start_date`` / ``end_date`` as its own iteration
    # variables.
    range_start, range_end = _normalize_dashboard_dates(start_date, end_date)

    # ---------------------------------------------------------
    # Total Students
    # ---------------------------------------------------------

    total_students = frappe.db.count("Student")

    # ---------------------------------------------------------
    # Paid Sales Invoices
    # ---------------------------------------------------------

    paid_invoices = frappe.get_all(
        "Sales Invoice",
        filters={
            "docstatus": 1,
            "status": "Paid"
        },
        fields=[
            "name",
            "grand_total"
        ]
    )

    # ---------------------------------------------------------
    # Outstanding Sales Invoices
    # ---------------------------------------------------------

    outstanding_invoices = frappe.get_all(
        "Sales Invoice",
        filters={
            "docstatus": 1,
            "outstanding_amount": [">", 0]
        },
        fields=[
            "name",
            "outstanding_amount"
        ]
    )

    total_fees_collected = sum(
        invoice.grand_total or 0
        for invoice in paid_invoices
    )

    total_outstanding = sum(
        invoice.outstanding_amount or 0
        for invoice in outstanding_invoices
    )

    # ---------------------------------------------------------
    # Recent Payments
    # ---------------------------------------------------------

    recent_payments = []

    payment_entries = frappe.get_all(
        "Payment Entry",
        filters={
            "docstatus": 1,
            "payment_type": "Receive"
        },
        fields=[
            "name",
            "posting_date",
            "paid_amount",
            "party"
        ],
        order_by="posting_date desc, creation desc",
        limit_page_length=10
    )

    for payment in payment_entries:

        invoice_name = frappe.db.get_value(
            "Payment Entry Reference",
            {
                "parent": payment.name,
                "reference_doctype": "Sales Invoice"
            },
            "reference_name"
        )

        if not invoice_name:
            continue

        student = frappe.db.get_value(
            "Sales Invoice",
            invoice_name,
            "student"
        )

        student_name = None

        if student:
            student_name = frappe.db.get_value(
                "Student",
                student,
                "student_name"
            )

        recent_payments.append({
            "student": student_name or payment.party or "Unknown",
            "invoice": invoice_name,
            "amount": payment.paid_amount or 0,
            "status": "Paid",
            "date": payment.posting_date
        })

    # ---------------------------------------------------------
    # Monthly Fee Collection - Last 6 Months
    # ---------------------------------------------------------

    monthly_fees = []

    current_date = getdate(nowdate())

    for month_offset in range(5, -1, -1):

        month_date = add_months(
            current_date,
            -month_offset
        )

        start_date = get_first_day(month_date)
        end_date = get_last_day(month_date)

        payments = frappe.get_all(
            "Payment Entry",
            filters={
                "docstatus": 1,
                "payment_type": "Receive",
                "posting_date": [
                    "between",
                    [start_date, end_date]
                ]
            },
            fields=[
                "paid_amount"
            ]
        )

        amount = sum(
            payment.paid_amount or 0
            for payment in payments
        )

        monthly_fees.append({
            "month": month_date.strftime("%b"),
            "amount": amount
        })

    # ---------------------------------------------------------
    # Attendance statistics (school wide, inside the date range)
    # ---------------------------------------------------------

    attendance_stats = _attendance_stats(
        {"date": ["between", [range_start, range_end]]}
    )

    # ---------------------------------------------------------
    # Dashboard Response
    # ---------------------------------------------------------

    return {
        "mode": "admin",
        "total_students": total_students,
        "total_fees_collected": total_fees_collected,
        "total_outstanding": total_outstanding,
        "paid_invoices": len(paid_invoices),
        "unpaid_invoices": len(outstanding_invoices),
        "recent_payments": recent_payments,
        "monthly_fees": monthly_fees,
        "attendance": attendance_stats,
        "filters": {
            "start_date": range_start.isoformat(),
            "end_date": range_end.isoformat(),
        },
    }


def _attendance_stats(filters=None):

    rows = frappe.get_all(
        "Student Attendance",
        filters=dict(filters or {}, **{"docstatus": ["!=", 2]}),
        fields=["student", "status"],
    )

    total = len(rows)
    present = sum(1 for row in rows if row.status == "Present")
    absent = sum(1 for row in rows if row.status == "Absent")
    leave = sum(1 for row in rows if row.status == "Leave")

    return {
        "total": total,
        "present": present,
        "absent": absent,
        "leave": leave,
        "percentage": round((present / total) * 100, 2) if total else 0,
        "students": len({row.student for row in rows}),
    }


# =========================================================
# STUDENTS
# =========================================================


@frappe.whitelist()
def get_students():

    require_education_scope()

    # ---------------------------------------------------------
    # Get Students
    # ---------------------------------------------------------

    # Learners only ever receive their own row; instructors only
    # receive the students of their own groups.
    filters = None

    if is_student_portal():
        record = get_student_record()
        filters = {"name": record.name if record else "__none__"}
    elif is_instructor_portal():
        allowed = get_instructor_students()
        filters = {"name": ["in", allowed or ["__none__"]]}

    # branch / standard / division are custom Student fields; only
    # request them when the site actually has them.
    student_master_fields = _existing_fields(
        "Student",
        [
            "branch",
            "standard",
            "division"
        ]
    )

    students = frappe.get_all(
        "Student",
        filters=filters,
        fields=[
            "name",
            "student_name",
            "student_email_id",
            "enabled"
        ] + student_master_fields,
        order_by="creation desc"
    )

    result = []

    # ---------------------------------------------------------
    # Get Program Information
    # ---------------------------------------------------------

    for student in students:

        enrollment = frappe.get_all(
            "Program Enrollment",
            filters={
                "student": student.name
            },
            fields=[
                "program",
                "academic_year"
            ],
            order_by="creation desc",
            limit_page_length=1
        )

        program = ""
        academic_year = ""

        if enrollment:
            program = enrollment[0].program or ""
            academic_year = enrollment[0].academic_year or ""

        result.append({
            "id": student.name,
            "name": student.student_name,
            "program": program,
            "year": academic_year,
            "branch": _safe_value(student.get("branch")),
            "standard": _safe_value(student.get("standard")),
            "division": _safe_value(student.get("division")),
            "email": student.student_email_id or "",
            "status": "Active" if student.enabled else "Disabled"
        })

    # ---------------------------------------------------------
    # Students Response
    # ---------------------------------------------------------

    return result


# =========================================================
# FEES & PAYMENTS
# =========================================================


@frappe.whitelist()
def get_fees(payload=None):

    require_education_scope()

    if is_instructor_portal():
        frappe.throw(
            "Instructors do not have access to fee records.",
            frappe.PermissionError,
        )

    student = None

    if is_student_portal():
        # Learners only ever receive their own invoices.
        record = get_student_record()

        if not record:
            return {
                "mode": "student",
                "total_collected": 0,
                "total_outstanding": 0,
                "paid_invoices": 0,
                "unpaid_invoices": 0,
                "fees": [],
            }

        student = record.name

    return _fees_payload(student=student, filters=_payload(payload))


def _payload(payload):
    """Accept a dict, a JSON string or nothing at all."""

    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except ValueError:
            data = {}
    else:
        data = payload or {}

    return data if isinstance(data, dict) else {}


def _fees_payload(student=None, filters=None):
    """Invoice rows (real Sales Invoices only) for admin or learner."""

    filters = filters or {}

    invoice_filters = {
        "docstatus": 1,
        "student": student or ["is", "set"],
    }

    # Staff-only server side filters.
    if not student:
        if filters.get("status") in ("Paid", "Unpaid"):
            if filters["status"] == "Paid":
                invoice_filters["outstanding_amount"] = ["<=", 0]
            else:
                invoice_filters["outstanding_amount"] = [">", 0]

        if filters.get("student"):
            invoice_filters["student"] = filters["student"]

    # ---------------------------------------------------------
    # Get Submitted Sales Invoices
    # ---------------------------------------------------------

    invoices = frappe.get_all(
        "Sales Invoice",
        filters=invoice_filters,
        fields=[
            "name",
            "student",
            "customer",
            "posting_date",
            "due_date",
            "grand_total",
            "outstanding_amount",
            "status",
            "fee_schedule"
        ],
        order_by="posting_date desc, creation desc",
        limit_page_length=500,
    )

    # ---------------------------------------------------------
    # Student master details (branch / standard / division)
    # ---------------------------------------------------------

    student_ids = {invoice.student for invoice in invoices if invoice.student}

    student_details = {}

    if student_ids:
        master_fields = [
            "name",
            "student_name",
        ] + [
            fieldname
            for fieldname in ("branch", "standard", "division")
            if frappe.get_meta("Student").has_field(fieldname)
        ]

        for row in frappe.get_all(
            "Student",
            filters={"name": ["in", list(student_ids)]},
            fields=master_fields,
        ):
            student_details[row.name] = row

    # ---------------------------------------------------------
    # Payments applied to these invoices
    # ---------------------------------------------------------

    payments_by_invoice = {}

    if invoices:
        references = frappe.get_all(
            "Payment Entry Reference",
            filters={
                "reference_doctype": "Sales Invoice",
                "reference_name": ["in", [invoice.name for invoice in invoices]],
                "docstatus": 1,
            },
            fields=["parent", "reference_name", "allocated_amount"],
        )

        entry_dates = {
            row.name: row.posting_date
            for row in frappe.get_all(
                "Payment Entry",
                filters={
                    "name": ["in", [ref.parent for ref in references]],
                    "docstatus": 1,
                },
                fields=["name", "posting_date"],
            )
        }

        for ref in references:
            payments_by_invoice.setdefault(ref.reference_name, []).append(
                {
                    "date": (
                        entry_dates[ref.parent].isoformat()
                        if entry_dates.get(ref.parent)
                        else ""
                    ),
                    "amount": ref.allocated_amount or 0,
                    "entry": ref.parent,
                }
            )

    fees = []

    total_collected = 0
    total_outstanding = 0
    paid_invoices = 0
    unpaid_invoices = 0
    partial_invoices = 0

    # ---------------------------------------------------------
    # Process Each Invoice
    # ---------------------------------------------------------

    for invoice in invoices:

        # -----------------------------------------------------
        # Student Name
        # -----------------------------------------------------

        details = student_details.get(invoice.student)

        student_name = details.student_name if details else None

        if not student_name:
            student_name = frappe.db.get_value(
                "Student",
                invoice.student,
                "student_name"
            )

        # -----------------------------------------------------
        # Item / Fee Type
        # -----------------------------------------------------

        item_name = frappe.db.get_value(
            "Sales Invoice Item",
            {
                "parent": invoice.name
            },
            "item_name"
        )

        # -----------------------------------------------------
        # Amount Calculation
        # -----------------------------------------------------

        grand_total = invoice.grand_total or 0

        outstanding_amount = (
            invoice.outstanding_amount or 0
        )

        paid_amount = (
            grand_total - outstanding_amount
        )

        # -----------------------------------------------------
        # Payment Status
        # -----------------------------------------------------

        if outstanding_amount <= 0:

            payment_status = "Paid"
            paid_invoices += 1

        elif paid_amount > 0:

            payment_status = "Partially Paid"
            partial_invoices += 1

        else:

            payment_status = "Unpaid"
            unpaid_invoices += 1

        # -----------------------------------------------------
        # Summary Totals
        # -----------------------------------------------------

        total_collected += paid_amount
        total_outstanding += outstanding_amount

        payments = payments_by_invoice.get(invoice.name, [])

        last_payment = max(
            (payment["date"] for payment in payments),
            default="",
        )

        # -----------------------------------------------------
        # Fee Record
        # -----------------------------------------------------

        fees.append({
            "student": student_name or "Unknown",
            "studentId": invoice.student,
            "invoice": invoice.name,
            "feeType": item_name or "Fee",
            "amount": grand_total,
            "paidAmount": paid_amount,
            "outstandingAmount": outstanding_amount,
            "status": payment_status,
            "date": invoice.posting_date,
            "dueDate": invoice.due_date,
            "lastPaymentDate": last_payment,
            "payments": payments,
            "customer": invoice.customer or "",
            "branch": (details.branch if details else "") or "",
            "standard": (details.standard if details else "") or "",
            "division": (details.division if details else "") or "",
            "feeSchedule": invoice.fee_schedule or ""
        })

    # ---------------------------------------------------------
    # Staff only filters applied after the master join
    # ---------------------------------------------------------

    if not student:
        for key in ("branch", "standard", "division"):
            if filters.get(key):
                fees = [row for row in fees if row[key] == filters[key]]

        if fees:
            # Re-run the totals for the filtered set.
            total_collected = sum(row["paidAmount"] for row in fees)
            total_outstanding = sum(row["outstandingAmount"] for row in fees)
            paid_invoices = sum(1 for row in fees if row["status"] == "Paid")
            unpaid_invoices = sum(1 for row in fees if row["status"] == "Unpaid")
            partial_invoices = sum(
                1 for row in fees if row["status"] == "Partially Paid"
            )

    # ---------------------------------------------------------
    # Fees Response
    # ---------------------------------------------------------

    payload = {
        "mode": "student" if student else "admin",
        "total_collected": total_collected,
        "total_outstanding": total_outstanding,
        "paid_invoices": paid_invoices,
        "unpaid_invoices": unpaid_invoices,
        "partial_invoices": partial_invoices,
        "balance_due_invoices": unpaid_invoices + partial_invoices,
        "fees": fees,
    }

    if student:
        payload["student"] = student
        payload["student_name"] = frappe.db.get_value(
            "Student", student, "student_name"
        )

    return payload


# =========================================================
# NOTIFICATIONS
# =========================================================


@frappe.whitelist()
def get_notifications():

    require_education_scope()

    notifications = []

    # ---------------------------------------------------------
    # Get Recent Fee Payment Email Queue Records
    #
    # Only Fee Payment notifications are shown. Emails created
    # for other purposes (welcome mail on Student creation,
    # password reset, etc.) are excluded by matching the email
    # subject line, e.g. "Fee Payment Successful" or
    # "Student Fee Payment Received".
    # ---------------------------------------------------------

    email_queue = frappe.db.sql(
        """
        SELECT
            name,
            status,
            creation,
            reference_doctype,
            reference_name
        FROM `tabEmail Queue`
        WHERE status IN ('Sent', 'Error', 'Not Sent')
            AND SUBSTRING_INDEX(
                SUBSTRING_INDEX(LEFT(message, 1000), 'Subject: ', -1),
                CHAR(10),
                1
            ) LIKE '%Fee Payment%'
        ORDER BY creation DESC
        LIMIT 20
        """,
        as_dict=True,
    )

    # ---------------------------------------------------------
    # Process Email Notifications
    # ---------------------------------------------------------

    for email in email_queue:

        recipients = frappe.get_all(
            "Email Queue Recipient",
            filters={
                "parent": email.name
            },
            fields=[
                "recipient",
                "status",
                "error"
            ]
        )

        for recipient_row in recipients:

            recipient = (
                recipient_row.recipient or ""
            ).strip()

            if not recipient:
                continue

            # -------------------------------------------------
            # Identify Student
            # -------------------------------------------------

            student = frappe.db.get_value(
                "Student",
                {
                    "student_email_id": recipient
                },
                "student_name"
            )

            # -------------------------------------------------
            # Identify Instructor
            # -------------------------------------------------

            instructor = frappe.db.get_value(
                "Instructor",
                {
                    "custom_instructor_email": recipient
                },
                "instructor_name"
            )

            if student:

                recipient_name = student
                role = "Student"

            elif instructor:

                recipient_name = instructor
                role = "Instructor"

            else:

                recipient_name = recipient
                role = "Recipient"

            # -------------------------------------------------
            # Determine Notification Status
            # -------------------------------------------------

            if recipient_row.status == "Sent":

                notification_status = "Sent"

            elif recipient_row.status == "Error":

                notification_status = "Failed"

            elif email.status == "Sent":

                notification_status = "Sent"

            elif email.status == "Error":

                notification_status = "Failed"

            else:

                notification_status = "Pending"

            # -------------------------------------------------
            # Add Notification
            # -------------------------------------------------

            notifications.append({
                "id": f"{email.name}-{recipient}",
                "recipient": recipient_name,
                "contact": recipient,
                "role": role,
                "channel": "Email",
                "purpose": "Fee Payment",
                "status": notification_status,
                "date": email.creation
            })

    # ---------------------------------------------------------
    # Learners only ever see their own notifications
    # ---------------------------------------------------------

    if is_student_portal():

        record = get_student_record()

        own_addresses = set()

        if record:
            own_addresses = {
                (record.student_email_id or "").strip().lower(),
                (record.user or "").strip().lower(),
            }

        notifications = [
            notification
            for notification in notifications
            if (notification.get("contact") or "").strip().lower()
            in own_addresses
        ]

    elif is_instructor_portal():
        # Instructors only see notifications addressed to themselves
        # or to the students of their own groups.
        own_addresses = {(frappe.session.user or "").strip().lower()}

        student_ids = get_instructor_students()
        if student_ids:
            for row in frappe.get_all(
                "Student",
                filters={"name": ["in", student_ids]},
                fields=["student_email_id", "user"],
            ):
                own_addresses.add((row.student_email_id or "").strip().lower())
                own_addresses.add((row.user or "").strip().lower())

        notifications = [
            notification
            for notification in notifications
            if (notification.get("contact") or "").strip().lower()
            in own_addresses
        ]

    # ---------------------------------------------------------
    # WhatsApp Configuration
    # ---------------------------------------------------------

    whatsapp_configured = bool(
        frappe.conf.get("whatsapp_phone_number_id")
        and frappe.conf.get("whatsapp_access_token")
    )

    whatsapp_status = (
        "Configured"
        if whatsapp_configured
        else "Not Configured"
    )

    # ---------------------------------------------------------
    # Summary
    # ---------------------------------------------------------

    total_notifications = len(notifications)

    email_sent = sum(
        1
        for notification in notifications
        if notification["channel"] == "Email"
        and notification["status"] == "Sent"
    )

    email_failed = sum(
        1
        for notification in notifications
        if notification["channel"] == "Email"
        and notification["status"] == "Failed"
    )

    return {
        "total_notifications": total_notifications,
        "email_sent": email_sent,
        "whatsapp_sent": 0,
        "failed": email_failed,
        "whatsapp_status": whatsapp_status,
        "notifications": notifications
    }


# =========================================================
# ATTENDANCE
# =========================================================


@frappe.whitelist()
def get_attendance(payload=None):

    require_education_scope()

    filters = _payload(payload)
    mode = "admin"
    student_filter = None
    instructor_allowed = None

    # ---------------------------------------------------------
    # Learners: own attendance only, whatever was posted
    # ---------------------------------------------------------

    if is_student_portal():
        mode = "student"
        record = get_student_record()
        student_filter = record.name if record else "__none__"

    # ---------------------------------------------------------
    # Instructors: only the students of their own groups
    # ---------------------------------------------------------

    elif is_instructor_portal():
        mode = "instructor"
        instructor_allowed = set(get_instructor_students())

    query_filters = {"docstatus": ["!=", 2]}

    if student_filter:
        query_filters["student"] = student_filter
    elif filters.get("student"):
        if instructor_allowed is not None:
            if filters["student"] not in instructor_allowed:
                frappe.throw(
                    "You can only view attendance for your own students.",
                    frappe.PermissionError,
                )
        query_filters["student"] = filters["student"]

    # ---------------------------------------------------------
    # Staff filters: branch / standard / division / group /
    # date range / status / free text search
    # ---------------------------------------------------------

    if mode in ("admin", "instructor"):

        # branch / standard / division are optional Student fields; a
        # site without them must not receive filters on missing columns.
        master_filters = {
            key: filters.get(key)
            for key in ("branch", "standard", "division")
            if filters.get(key) and frappe.get_meta("Student").has_field(key)
        }

        # Student scoped filters are combined (AND) before they are
        # handed to the attendance query.
        student_sets = []

        # Instructors may only ever reach their own students.
        if instructor_allowed is not None:
            student_sets.append(set(instructor_allowed))

        if master_filters:
            student_sets.append(
                set(
                    frappe.get_all(
                        "Student",
                        filters=master_filters,
                        pluck="name",
                    )
                )
            )

        if filters.get("search"):
            term = f"%{filters['search'].strip()}%"
            student_sets.append(
                set(
                    frappe.get_all(
                        "Student",
                        or_filters=[
                            ("student_name", "like", term),
                            ("name", "like", term),
                            ("student_email_id", "like", term),
                        ],
                        pluck="name",
                    )
                )
            )

        if student_sets:
            common = set.intersection(*student_sets)
            query_filters["student"] = ["in", sorted(common) or ["__none__"]]

        if filters.get("group"):
            if instructor_allowed is not None:
                if filters["group"] not in get_instructor_groups():
                    frappe.throw(
                        "You can only view attendance for your own groups.",
                        frappe.PermissionError,
                    )
            query_filters["student_group"] = filters["group"]

        if filters.get("status") in ("Present", "Absent", "Leave"):
            query_filters["status"] = filters["status"]

        if filters.get("date"):
            query_filters["date"] = filters["date"]
        elif filters.get("from_date") or filters.get("to_date"):
            between = [
                filters.get("from_date") or "1900-01-01",
                filters.get("to_date") or "2999-12-31",
            ]
            query_filters["date"] = ["between", between]

    # ---------------------------------------------------------
    # Get Attendance Records
    # ---------------------------------------------------------

    attendance_fields = _existing_fields(
        "Student Attendance",
        [
            "name",
            "student",
            "student_name",
            "student_mobile_number",
            "student_group",
            "course_schedule",
            "leave_application",
            "date",
            "status"
        ]
    )

    attendance_records = frappe.get_all(
        "Student Attendance",
        filters=query_filters,
        fields=attendance_fields,
        order_by="date desc, creation desc",
        limit_page_length=1000
    )

    # ---------------------------------------------------------
    # Attendance Summary
    # ---------------------------------------------------------

    total = len(attendance_records)

    present = sum(
        1
        for record in attendance_records
        if record.status == "Present"
    )

    absent = sum(
        1
        for record in attendance_records
        if record.status == "Absent"
    )

    leave = sum(
        1
        for record in attendance_records
        if record.status == "Leave"
    )

    attendance_percentage = (
        (present / total) * 100
        if total
        else 0
    )

    # ---------------------------------------------------------
    # Attendance Records Response
    # ---------------------------------------------------------

    student_ids = {record.student for record in attendance_records if record.student}

    student_masters = {}

    if student_ids:
        master_fields = [
            "name",
            "student_email_id",
        ] + [
            fieldname
            for fieldname in ("branch", "standard", "division")
            if frappe.get_meta("Student").has_field(fieldname)
        ]

        for row in frappe.get_all(
            "Student",
            filters={"name": ["in", list(student_ids)]},
            fields=master_fields,
        ):
            student_masters[row.name] = row

    records = []

    for record in attendance_records:

        course = ""

        if record.course_schedule:

            course = frappe.db.get_value(
                "Course Schedule",
                record.course_schedule,
                "course"
            ) or ""

            course = (
                frappe.db.get_value("Course", course, "course_name") or course
            )

        master = student_masters.get(record.student)

        records.append({
            "id": record.name,
            "studentId": record.student,
            "studentName": record.student_name or "",
            "studentEmail": (master.student_email_id if master else "") or "",
            "studentMobile": record.student_mobile_number or "",
            "studentGroup": record.student_group or "",
            "courseSchedule": record.course_schedule or "",
            "course": course,
            "date": record.date,
            "status": record.status or "",
            "leaveApplication": getattr(record, "leave_application", "") or "",
            "branch": (master.branch if master else "") or "",
            "standard": (master.standard if master else "") or "",
            "division": (master.division if master else "") or ""
        })

    # ---------------------------------------------------------
    # Attendance Response
    # ---------------------------------------------------------

    return {
        "mode": mode,
        "total": total,
        "present": present,
        "absent": absent,
        "leave": leave,
        "attendance_percentage": round(
            attendance_percentage,
            2
        ),
        "records": records
    }


# =========================================================
# COURSES
# =========================================================


@frappe.whitelist()
def get_courses():

    require_education_scope()

    # ---------------------------------------------------------
    # Course Fields
    # ---------------------------------------------------------

    fields = _existing_fields(
        "Course",
        [
            "name",
            "course_name",
            "department",
            "description",
            "default_grading_scale"
        ]
    )

    if "name" not in fields:
        fields.insert(0, "name")

    courses = frappe.get_all(
        "Course",
        fields=fields,
        order_by="creation desc"
    )

    # Instructors only ever see the courses on their own Instructor Log,
    # exactly like the Course desk list, its Link field searches and the
    # Course documents themselves. Staff keep the full directory.
    if is_instructor_portal():

        assigned = set(get_instructor_courses())

        courses = [
            course for course in courses
            if (course.get("name") or "") in assigned
        ]

    result = []

    for course in courses:

        course_name = (
            course.get("course_name")
            or course.get("name")
            or ""
        )

        department = (
            course.get("department")
            or ""
        )

        description = (
            course.get("description")
            or ""
        )

        result.append({
            "id": course.get("name"),
            "name": course_name,
            "department": department,
            "description": description
        })

    return {
        "total": len(result),
        "courses": result
    }


# =========================================================
# COURSE SCHEDULE / TIMETABLE
# =========================================================


@frappe.whitelist()
def get_course_schedules(payload=None):

    require_education_scope()

    filters = _payload(payload)
    mode = "admin"
    query_filters = {}

    # ---------------------------------------------------------
    # Learners: only the sessions of their own student groups
    # ---------------------------------------------------------

    if is_student_portal():

        mode = "student"
        record = get_student_record()

        groups = (
            frappe.get_all(
                "Student Group Student",
                filters={"student": record.name},
                pluck="parent",
            )
            if record
            else []
        )

        query_filters["student_group"] = ["in", groups or ["__none__"]]

    elif is_instructor_portal():

        # -----------------------------------------------------
        # Instructors: only their own sessions, optionally
        # narrowed by group / course / date filters
        # -----------------------------------------------------

        mode = "instructor"
        record = get_instructor_record()
        my_groups = get_instructor_groups()

        query_filters["instructor"] = record.name if record else "__none__"

        # Group and academic year narrow each other down instead of the
        # last one winning, and both are restricted to the instructor's
        # own groups.
        instructor_group_sets = []

        if filters.get("group"):
            if filters["group"] not in my_groups:
                frappe.throw(
                    "You can only view sessions for your own groups.",
                    frappe.PermissionError,
                )
            instructor_group_sets.append({filters["group"]})

        if filters.get("academic_year"):
            instructor_group_sets.append(
                set(
                    frappe.get_all(
                        "Student Group",
                        filters={
                            "name": ["in", my_groups or ["__none__"]],
                            "academic_year": filters["academic_year"],
                        },
                        pluck="name",
                    )
                )
            )

        if instructor_group_sets:
            common = set.intersection(*instructor_group_sets)
            query_filters["student_group"] = ["in", sorted(common) or ["__none__"]]

        if filters.get("course"):
            query_filters["course"] = filters["course"]

        if filters.get("date"):
            query_filters["schedule_date"] = filters["date"]
        elif filters.get("from_date") or filters.get("to_date"):
            query_filters["schedule_date"] = [
                "between",
                [
                    filters.get("from_date") or "1900-01-01",
                    filters.get("to_date") or "2999-12-31",
                ],
            ]

    else:

        # -----------------------------------------------------
        # Staff filters validated against real relationships
        # -----------------------------------------------------

        group_sets = []

        student_filters = {
            key: filters.get(key)
            for key in ("branch", "standard", "division")
            if filters.get(key) and frappe.get_meta("Student").has_field(key)
        }

        if student_filters:
            students = frappe.get_all(
                "Student",
                filters=student_filters,
                pluck="name",
            )
            group_sets.append(
                set(
                    frappe.get_all(
                        "Student Group Student",
                        filters={"student": ["in", students or ["__none__"]]},
                        pluck="parent",
                    )
                )
            )

        if filters.get("academic_year"):
            group_sets.append(
                set(
                    frappe.get_all(
                        "Student Group",
                        filters={"academic_year": filters["academic_year"]},
                        pluck="name",
                    )
                )
            )

        # A picked group is intersected with the other filters instead of
        # replacing them, so "Branch X + Group Y" can no longer return
        # sessions from other branches.
        if filters.get("group"):
            group_sets.append({filters["group"]})

        if group_sets:
            common = set.intersection(*group_sets)
            query_filters["student_group"] = ["in", sorted(common) or ["__none__"]]

        if filters.get("course"):
            query_filters["course"] = filters["course"]

        if filters.get("instructor"):
            query_filters["instructor"] = filters["instructor"]

        if filters.get("date"):
            query_filters["schedule_date"] = filters["date"]
        elif filters.get("from_date") or filters.get("to_date"):
            query_filters["schedule_date"] = [
                "between",
                [
                    filters.get("from_date") or "1900-01-01",
                    filters.get("to_date") or "2999-12-31",
                ],
            ]

    # ---------------------------------------------------------
    # Course Schedule
    # ---------------------------------------------------------

    fields = _existing_fields(
        "Course Schedule",
        [
            "name",
            "student_group",
            "course",
            "instructor",
            "program",
            "room",
            "schedule_date",
            "from_time",
            "to_time",
            "status"
        ]
    )

    if "name" not in fields:
        fields.insert(0, "name")

    schedules = frappe.get_all(
        "Course Schedule",
        filters=query_filters,
        fields=fields,
        order_by="schedule_date desc, from_time asc",
        limit_page_length=500
    )

    # Academic year of each group (used by the timetable filters).
    group_years = {
        row.name: row.academic_year
        for row in frappe.get_all(
            "Student Group",
            filters={"name": ["in", list({s.student_group for s in schedules if s.student_group}) or ["__none__"]]},
            fields=["name", "academic_year"],
        )
    }

    result = []

    for schedule in schedules:

        course_name = (
            schedule.get("course")
            or ""
        )

        instructor_name = (
            schedule.get("instructor")
            or ""
        )

        student_group = (
            schedule.get("student_group")
            or ""
        )

        room = (
            schedule.get("room")
            or ""
        )

        # -----------------------------------------------------
        # Resolve Course Name
        # -----------------------------------------------------

        if course_name:
            resolved_course = frappe.db.get_value(
                "Course",
                course_name,
                "course_name"
            )

            if resolved_course:
                course_name = resolved_course

        # -----------------------------------------------------
        # Resolve Instructor Name
        # -----------------------------------------------------

        if instructor_name:
            resolved_instructor = frappe.db.get_value(
                "Instructor",
                instructor_name,
                "instructor_name"
            )

            if resolved_instructor:
                instructor_name = resolved_instructor

        # -----------------------------------------------------
        # Resolve Student Group Name
        # -----------------------------------------------------

        if student_group:

            group_fields = _existing_fields(
                "Student Group",
                [
                    "student_group_name"
                ]
            )

            if "student_group_name" in group_fields:

                resolved_group = frappe.db.get_value(
                    "Student Group",
                    student_group,
                    "student_group_name"
                )

                if resolved_group:
                    student_group = resolved_group

        result.append({
            "id": schedule.get("name"),
            "studentGroup": student_group,
            "groupId": schedule.get("student_group") or "",
            "course": course_name,
            "courseId": schedule.get("course") or "",
            "instructor": instructor_name,
            "instructorId": schedule.get("instructor") or "",
            "program": schedule.get("program") or "",
            "academicYear": group_years.get(
                schedule.get("student_group")
            )
            or "",
            "room": room,
            "date": schedule.get("schedule_date"),
            "fromTime": schedule.get("from_time"),
            "toTime": schedule.get("to_time"),
            "status": schedule.get("status") or ""
        })

    return {
        "mode": mode,
        "total": len(result),
        "schedules": result
    }


# =========================================================
# ASSESSMENTS
# =========================================================


@frappe.whitelist()
def get_assessments():

    require_education_scope()

    # ---------------------------------------------------------
    # Assessment Plan
    # ---------------------------------------------------------

    fields = _existing_fields(
        "Assessment Plan",
        [
            "name",
            "assessment_name",
            "student_group",
            "course",
            "program",
            "academic_year",
            "academic_term",
            "schedule_date",
            "from_time",
            "to_time",
            "room",
            "examiner",
            "docstatus"
        ]
    )

    if "name" not in fields:
        fields.insert(0, "name")

    # ---------------------------------------------------------
    # Scope: instructors and learners only ever see the plans of
    # the student groups they belong to. Staff see everything.
    # ---------------------------------------------------------

    assessment_filters = {"docstatus": ["!=", 2]}

    if is_instructor_portal():

        assessment_filters["student_group"] = [
            "in",
            get_instructor_groups() or ["__none__"],
        ]

    elif is_student_portal():

        record = get_student_record()

        my_groups = (
            frappe.get_all(
                "Student Group Student",
                filters={"student": record.name},
                pluck="parent",
            )
            if record
            else []
        )

        assessment_filters["student_group"] = ["in", my_groups or ["__none__"]]

    assessments = frappe.get_all(
        "Assessment Plan",
        filters=assessment_filters,
        fields=fields,
        order_by="creation desc",
        limit_page_length=50
    )

    result = []

    for assessment in assessments:

        course_name = (
            assessment.get("course")
            or ""
        )

        if course_name:

            resolved_course = frappe.db.get_value(
                "Course",
                course_name,
                "course_name"
            )

            if resolved_course:
                course_name = resolved_course

        instructor_name = (
            assessment.get("examiner")
            or ""
        )

        if instructor_name:

            resolved_instructor = frappe.db.get_value(
                "Instructor",
                instructor_name,
                "instructor_name"
            )

            if resolved_instructor:
                instructor_name = resolved_instructor

        result.append({
            "id": assessment.get("name"),
            "name": (
                assessment.get("assessment_name")
                or assessment.get("name")
                or ""
            ),
            "studentGroup": (
                assessment.get("student_group")
                or ""
            ),
            "course": course_name,
            "program": (
                assessment.get("program")
                or ""
            ),
            "academicYear": (
                assessment.get("academic_year")
                or ""
            ),
            "academicTerm": (
                assessment.get("academic_term")
                or ""
            ),
            "date": assessment.get("schedule_date"),
            "fromTime": assessment.get("from_time"),
            "toTime": assessment.get("to_time"),
            "room": assessment.get("room") or "",
            "examiner": instructor_name
        })

    return {
        "total": len(result),
        "assessments": result
    }


# =========================================================
# GRADES (learners only)
# =========================================================


@frappe.whitelist()
def get_grades(assessment_group=None):
    """Assessment results for the signed-in learner only."""

    require_education_access()

    if not is_student_portal():
        frappe.throw(
            "Grades are only available for students.",
            frappe.PermissionError,
        )

    record = get_student_record()

    if not record:
        return {
            "mode": "student",
            "student": None,
            "results": [],
            "courses": [],
            "assessments": [],
            "message": (
                "No student record is linked to this account yet. "
                "Contact your administrator."
            ),
        }

    student = record.name

    groups = frappe.get_all(
        "Student Group Student",
        filters={"student": student},
        pluck="parent",
    )

    # ---------------------------------------------------------
    # Enrolled courses
    # ---------------------------------------------------------

    courses = []

    enrollment = frappe.get_all(
        "Program Enrollment",
        filters={"student": student},
        fields=["name", "program", "academic_year", "academic_term"],
        order_by="creation desc",
        limit_page_length=1,
    )

    standard = _student_standard(
        student,
        groups,
        enrollment[0].program if enrollment else "",
    )

    if enrollment:
        for row in frappe.get_all(
            "Program Enrollment Course",
            filters={
                "parent": enrollment[0].name,
                "parenttype": "Program Enrollment",
            },
            fields=["course", "course_name"],
        ):
            courses.append(row.course_name or row.course or "")

    courses = [course for course in dict.fromkeys(courses) if course]

    results = _get_student_results(student)

    parents_map, by_parent_map, is_group_map = _all_assessment_groups()
    selected_set = set()
    for row in results:
        ag = str(row.get("assessmentGroup") or "").strip()
        if not ag:
            continue
        if ag == "All Assessment Groups":
            continue
        selected_set.add(ag)
        cur = ag
        guard = 0
        while cur and guard < 100:
            parent = parents_map.get(cur, "")
            if not parent:
                break
            if parent == "All Assessment Groups":
                break
            selected_set.add(parent)
            cur = parent
            guard += 1

    assessments = []
    selected_list = sorted(selected_set)
    for name in selected_list:
        assessments.append({
            "value": name,
            "label": name,
        })

    latest = results[0] if results else None
    latest_score = latest["totalScore"] if latest else 0

    return {
        "mode": "student",
        "student": student,
        "studentName": record.student_name or "",
        "standard": standard,
        "program": enrollment[0].program if enrollment else "",
        "academicYear": enrollment[0].academic_year if enrollment else "",
        "academicTerm": enrollment[0].academic_term if enrollment else "",
        "courses": courses,
        "results": results,
        "assessments": assessments,
        "assessmentGroupParents": parents_map,
        "summary": {
            "total": len(results),
            "averageScore": latest_score,
            "latestScore": latest_score,
            "latestGrade": latest["grade"] if latest else "",
        },
    }


def _esc(value):
    return escape_html(str(value or ""))


def _number(value):
    number = flt(value)
    if number == int(number):
        return str(int(number))
    return str(round(number, 2))


def _institute_name():
    name = frappe.db.get_single_value("Global Defaults", "default_company")
    if not name:
        companies = frappe.get_all("Company", pluck="name", limit_page_length=1)
        if companies:
            name = companies[0]
    return name or ""


def _grade_badge_style(grade):
    g = str(grade or "").strip().upper()
    if g in ("A", "A+", "B", "B+"):
        bg = "#dcfce7"
        fg = "#166534"
        bd = "#86efac"
    elif g in ("C", "C+", "D"):
        bg = "#fef3c7"
        fg = "#92400e"
        bd = "#fcd34d"
    elif g == "F" or g == "FAIL":
        bg = "#fee2e2"
        fg = "#991b1b"
        bd = "#fca5a5"
    else:
        bg = "#eef2ff"
        fg = "#453D89"
        bd = "#c7d2fe"
    return "display:inline-block;padding:2px 8px;border-radius:999px;background:" + bg + ";color:" + fg + ";border:1px solid " + bd + ";font-weight:700;font-size:9px;"


def _marks_card_html(record, rows, assessment_label, standard, academic_year):
    total_obtained = 0
    total_maximum = 0
    for row in rows:
        total_obtained += flt(row["totalScore"])
        total_maximum += flt(row["maximumScore"])

    percentage = 0
    if total_maximum > 0:
        percentage = total_obtained / total_maximum * 100

    body_rows = ""
    for index, row in enumerate(rows, start=1):
        criteria = []
        for detail in row["details"]:
            if detail["criteria"]:
                criteria.append(
                    _esc(detail["criteria"])
                    + ": "
                    + _number(detail["score"])
                    + "/"
                    + _number(detail["maximumScore"])
                )

        if criteria:
            criteria_html = "<br>".join(criteria)
        else:
            criteria_html = "&mdash;"

        grade_text = str(row.get("grade") or "").strip()
        if not grade_text:
            grade_html = "&mdash;"
        else:
            grade_html = "<span style='" + _grade_badge_style(grade_text) + "'>" + _esc(grade_text) + "</span>"

        row_bg = "#ffffff"
        if index % 2 == 0:
            row_bg = "#FAF9FD"

        body_rows += (
            "<tr style='background:" + row_bg + ";'>"
            "<td class='center'>" + str(index) + "</td>"
            "<td class='left'>" + _esc(row["subject"] or row["course"] or "") + "</td>"
            "<td>" + criteria_html + "</td>"
            "<td class='center'>" + _number(row["totalScore"]) + "</td>"
            "<td class='center'>" + _number(row["maximumScore"]) + "</td>"
            "<td class='center'>" + grade_html + "</td>"
            "</tr>"
        )

    meta_line = _esc(assessment_label) + " | " + _esc(academic_year or "—")

    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><style>"
        "@page { size: A4; margin: 18mm 18mm 18mm 18mm; }"
        "body { font-family: Arial, Helvetica, sans-serif; font-size: 10.5px; color: #1a1a1a; -webkit-print-color-adjust: exact; print-color-adjust: exact; }"
        ".card { width: 100%; }"
        ".header { text-align: center; padding-bottom: 8px; }"
        ".institute { font-size: 16px; font-weight: bold; color: #453D89; letter-spacing: 0.4px; }"
        ".title { font-size: 20px; font-weight: bold; letter-spacing: 2.5px; color: #1a1a1a; margin-top: 8px; }"
        ".meta { margin-top: 8px; font-size: 11px; color: #222; white-space: nowrap; }"
        ".accent { height: 3px; background-color: #453D89; background-image: -webkit-linear-gradient(105deg, #453D89, #C8499A); background-image: linear-gradient(105deg, #453D89, #C8499A); margin: 12px 0 14px 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }"
        ".details { width: 100%; border-collapse: collapse; margin-bottom: 14px; }"
        ".details td { border: 1px solid #D9D4EE; padding: 7px 9px; }"
        ".label { font-size: 8px; text-transform: uppercase; letter-spacing: 0.7px; color: #453D89; font-weight: bold; background: #F5F3FA; width: 18%; }"
        ".value { font-size: 11px; color: #111111; font-weight: bold; }"
        "table.marks { width: 100%; border-collapse: collapse; page-break-inside: avoid; }"
        "table.marks th, table.marks td { border: 1px solid #D9D4EE; padding: 7px 8px; vertical-align: top; }"
        "table.marks th { background-color: #453D89; color: #ffffff; text-align: center; font-size: 9px; font-weight: bold; letter-spacing: 0.3px; -webkit-print-color-adjust: exact; print-color-adjust: exact; }"
        ".center { text-align: center; }"
        ".left { text-align: left; }"
        ".summary { width: 100%; border-collapse: collapse; margin-top: 12px; }"
        ".summary td { border: 1px solid #D9D4EE; padding: 7px 9px; }"
        ".summary-label { background: #F5F3FA; font-weight: bold; color: #453D89; width: 30%; }"
        ".summary-value { font-weight: bold; color: #1E1B33; }"
        ".pct { font-size: 14px; font-weight: bold; color: #453D89; }"
        ".signatures { width: 100%; margin-top: 42px; border-collapse: collapse; page-break-inside: avoid; }"
        ".signatures td { border: none; text-align: center; padding-top: 10px; font-size: 10px; color: #333; width: 50%; }"
        ".sig-line { margin-bottom: 6px; color: #444; }"
        ".footer { margin-top: 10px; text-align: center; font-size: 9px; color: #666; }"
        "</style></head><body><div class='card'>"
        "<div class='header'>"
        "<div class='institute'>" + _esc(_institute_name()) + "</div>"
        "<div class='title'>MARKS CARD</div>"
        "<div class='meta'>" + meta_line + "</div>"
        "</div>"
        "<div class='accent'></div>"
        "<table class='details' cellpadding='0' cellspacing='0'>"
        "<tr>"
        "<td class='label'>Student Name</td><td class='value'>" + _esc(record.student_name or record.name) + "</td>"
        "<td class='label'>Student ID</td><td class='value'>" + _esc(record.name) + "</td>"
        "</tr>"
        "<tr>"
        "<td class='label'>Standard / Class</td><td class='value'>" + _esc(standard or "—") + "</td>"
        "<td class='label'>Academic Year</td><td class='value'>" + _esc(academic_year or "—") + "</td>"
        "</tr>"
        "</table>"
        "<table class='marks'>"
        "<thead><tr>"
        "<th style='width: 6%;'>Sr No</th>"
        "<th style='width: 22%;'>Subject</th>"
        "<th>Criteria Breakdown</th>"
        "<th style='width: 12%;'>Total Marks Obtained</th>"
        "<th style='width: 11%;'>Maximum Marks</th>"
        "<th style='width: 8%;'>Grade</th>"
        "</tr></thead><tbody>"
        + body_rows
        + "</tbody></table>"
        "<table class='summary' cellpadding='0' cellspacing='0'>"
        "<tr><td class='summary-label'>Total</td><td class='summary-value'>" + _number(total_obtained) + " / " + _number(total_maximum) + "</td></tr>"
        "<tr><td class='summary-label'>Percentage</td><td class='summary-value'><span class='pct'>" + _number(percentage) + "%</span></td></tr>"
        "<tr><td class='summary-label'>Overall Result</td><td class='summary-value'>&mdash;</td></tr>"
        "</table>"
        "<table class='signatures' cellpadding='0' cellspacing='0'><tr>"
        "<td><div class='sig-line'>____________________________</div>Class Teacher</td>"
        "<td><div class='sig-line'>____________________________</div>Principal</td>"
        "</tr></table>"
        "<div class='footer'>Generated on " + _esc(formatdate(nowdate())) + "</div>"
        "</div></body></html>"
    )
    return html


@frappe.whitelist()
def download_result(assessment_group=None, assessment=None):
    require_education_access()

    if not is_student_portal():
        frappe.throw(
            "Results are only available for students.",
            frappe.PermissionError,
        )

    record = get_student_record()
    if not record:
        frappe.throw(
            "No student record is linked to this account yet. Contact your administrator.",
            frappe.ValidationError,
        )

    group_name = str(assessment_group or assessment or "").strip()
    if not group_name:
        frappe.throw("Select an assessment group first.", frappe.ValidationError)

    parents_map, by_parent_map, is_group_map = _all_assessment_groups()
    if group_name == "All Assessment Groups" or group_name not in parents_map:
        frappe.throw("Invalid assessment group.", frappe.ValidationError)

    allowed = set([group_name])
    for name in _descendants_of(group_name, by_parent_map):
        allowed.add(name)

    rows = []
    for row in _get_student_results(record.name):
        ag = str(row.get("assessmentGroup") or "").strip()
        if ag in allowed:
            rows.append(row)

    if not rows:
        frappe.throw(
            "No submitted results found for this assessment group.",
            frappe.ValidationError,
        )

    groups = frappe.get_all(
        "Student Group Student",
        filters={"student": record.name},
        pluck="parent",
    )

    enrollment = frappe.get_all(
        "Program Enrollment",
        filters={"student": record.name},
        fields=["program", "academic_year"],
        order_by="creation desc",
        limit_page_length=1,
    )

    program = enrollment[0].program if enrollment else ""
    standard = _student_standard(record.name, groups, program)
    academic_year = ""
    if enrollment:
        academic_year = enrollment[0].academic_year or ""
    if not academic_year:
        academic_year = rows[0].get("academicYear") or ""

    html = _marks_card_html(
        record,
        rows,
        group_name,
        standard,
        academic_year,
    )

    pdf = get_pdf(
        html,
        options={
            "page-size": "A4",
            "margin-top": "10mm",
            "margin-bottom": "10mm",
            "margin-left": "10mm",
            "margin-right": "10mm",
        },
    )

    student_part = re.sub(
        r'[\\/:*?"<>|]+',
        "",
        str(record.student_name or record.name).strip(),
    )
    group_part = re.sub(
        r'[\\/:*?"<>|]+',
        "",
        str(group_name).strip(),
    )

    frappe.response.filename = (
        "Result_" + student_part + "_" + group_part + ".pdf"
    )
    frappe.response.filecontent = pdf
    frappe.response.type = "pdf"


@frappe.whitelist()
def download_marks_card(assessment=None, assessment_group=None):
    # backward compatibility
    return download_result(assessment_group=assessment_group or assessment)


# =========================================================
# INSTRUCTORS
# =========================================================


@frappe.whitelist()
def get_instructors():

    # Staff only. This lists every instructor's email and mobile number,
    # so an instructor portal user must never reach it.
    require_staff()

    # ---------------------------------------------------------
    # Instructor Fields
    # ---------------------------------------------------------

    fields = _existing_fields(
        "Instructor",
        [
            "name",
            "instructor_name",
            "employee",
            "department",
            "status",
            "custom_instructor_email",
            "custom_instructor_mobile_number"
        ]
    )

    if "name" not in fields:
        fields.insert(0, "name")

    instructors = frappe.get_all(
        "Instructor",
        fields=fields,
        order_by="creation desc"
    )

    result = []

    for instructor in instructors:

        result.append({
            "id": instructor.get("name"),
            "name": (
                instructor.get("instructor_name")
                or instructor.get("name")
                or ""
            ),
            "employee": (
                instructor.get("employee")
                or ""
            ),
            "department": (
                instructor.get("department")
                or ""
            ),
            "status": (
                instructor.get("status")
                or ""
            ),
            "email": (
                instructor.get(
                    "custom_instructor_email"
                )
                or ""
            ),
            "mobile": (
                instructor.get(
                    "custom_instructor_mobile_number"
                )
                or ""
            )
        })

    return {
        "total": len(result),
        "instructors": result
    }


# =========================================================
# STUDENT GROUPS
# =========================================================


@frappe.whitelist()
def get_student_groups():

    require_education_scope()

    # ---------------------------------------------------------
    # Student Group Fields
    # ---------------------------------------------------------

    fields = _existing_fields(
        "Student Group",
        [
            "name",
            "student_group_name",
            "group_based_on",
            "program",
            "batch",
            "course",
            "academic_year",
            "academic_term",
            "max_strength"
        ]
    )

    if "name" not in fields:
        fields.insert(0, "name")

    # ---------------------------------------------------------
    # Scope: instructors see the groups they teach, learners the
    # groups they belong to. Staff see every group.
    # ---------------------------------------------------------

    group_filters = {}

    if is_instructor_portal():

        group_filters["name"] = [
            "in",
            get_instructor_groups() or ["__none__"],
        ]

    elif is_student_portal():

        record = get_student_record()

        my_groups = (
            frappe.get_all(
                "Student Group Student",
                filters={"student": record.name},
                pluck="parent",
            )
            if record
            else []
        )

        group_filters["name"] = ["in", my_groups or ["__none__"]]

    groups = frappe.get_all(
        "Student Group",
        filters=group_filters,
        fields=fields,
        order_by="creation desc"
    )

    result = []

    # ---------------------------------------------------------
    # Check Child Tables
    # ---------------------------------------------------------

    student_child_doctype = None

    if frappe.db.exists(
        "DocType",
        "Student Group Student"
    ):
        student_child_doctype = (
            "Student Group Student"
        )

    instructor_child_doctype = None

    if frappe.db.exists(
        "DocType",
        "Student Group Instructor"
    ):
        instructor_child_doctype = (
            "Student Group Instructor"
        )

    # ---------------------------------------------------------
    # Process Groups
    # ---------------------------------------------------------

    for group in groups:

        group_name = (
            group.get("student_group_name")
            or group.get("name")
            or ""
        )

        # -----------------------------------------------------
        # Student Count
        # -----------------------------------------------------

        student_count = 0

        if student_child_doctype:

            student_count = frappe.db.count(
                student_child_doctype,
                {
                    "parent": group.get("name"),
                    "parenttype": "Student Group"
                }
            )

        # -----------------------------------------------------
        # Instructor Count
        # -----------------------------------------------------

        instructor_count = 0

        if instructor_child_doctype:

            instructor_count = frappe.db.count(
                instructor_child_doctype,
                {
                    "parent": group.get("name"),
                    "parenttype": "Student Group"
                }
            )

        # -----------------------------------------------------
        # Group Record
        # -----------------------------------------------------

        result.append({
            "id": group.get("name"),
            "name": group_name,
            "groupBasedOn": (
                group.get("group_based_on")
                or ""
            ),
            "program": (
                group.get("program")
                or ""
            ),
            "batch": (
                group.get("batch")
                or ""
            ),
            "course": (
                group.get("course")
                or ""
            ),
            "academicYear": (
                group.get("academic_year")
                or ""
            ),
            "academicTerm": (
                group.get("academic_term")
                or ""
            ),
            "maxStrength": (
                group.get("max_strength")
                or 0
            ),
            "studentCount": student_count,
            "instructorCount": instructor_count
        })

    return {
        "total": len(result),
        "student_groups": result
    }


# =========================================================
# DAILY ATTENDANCE (staff + owning instructor)
#
# The Education app has no "take attendance for a group" workflow of
# its own (instructors hold no DocPerm on Student Attendance), so the
# portal provides one here. Staff may mark any group; instructors are
# restricted to the groups that list them in ``Student Group Instructor``.
# =========================================================


def _require_group_access(group):
    """Staff may act on any group; instructors only their own groups."""

    if is_staff():
        return

    if is_instructor_portal():
        if group not in get_instructor_groups():
            frappe.throw(
                "You can only take attendance for your own groups.",
                frappe.PermissionError,
            )
        return

    frappe.throw(
        "You do not have permission to mark attendance.",
        frappe.PermissionError,
    )


@frappe.whitelist()
def get_group_attendance_roster(payload=None):
    """Students in a group plus their attendance status for one date."""

    require_education_access()

    data = _payload(payload)
    group = data.get("student_group")
    date = data.get("date") or nowdate()

    if not group or not frappe.db.exists("Student Group", group):
        frappe.throw("Student Group is required.")

    _require_group_access(group)

    students = frappe.get_all(
        "Student Group Student",
        filters={"parent": group, "parenttype": "Student Group"},
        fields=["student", "student_name"],
        order_by="idx asc",
    )

    existing = {
        row.student: row
        for row in frappe.get_all(
            "Student Attendance",
            filters={
                "student_group": group,
                "date": date,
                "docstatus": ("!=", 2),
            },
            fields=["name", "student", "status", "docstatus"],
        )
    }

    roster = []

    for row in students:
        record = existing.get(row.student)
        roster.append({
            "student": row.student,
            "studentName": row.student_name or "",
            "status": (record.status if record else "") or "",
            "attendance": record.name if record else "",
            "submitted": bool(record and record.docstatus == 1),
        })

    return {
        "student_group": group,
        "date": date,
        "students": roster,
        "hasAttendance": bool(existing),
    }


@frappe.whitelist(methods=["POST"])
def mark_attendance(payload=None):
    """Create or update Student Attendance rows for a group on one date.

    An existing row for the same student + group + date is updated in
    place instead of raising the Education duplication error, so re-taking
    attendance simply overwrites the previous marks. New rows are
    inserted and submitted (the Education controller validates group
    membership, duplication and holidays).
    """

    require_education_access()

    data = _payload(payload)
    group = data.get("student_group")
    date = data.get("date") or nowdate()
    rows = data.get("rows") or data.get("records") or []

    if not group or not frappe.db.exists("Student Group", group):
        frappe.throw("Student Group is required.")

    _require_group_access(group)

    if getdate(date) > getdate(nowdate()):
        frappe.throw("Attendance cannot be marked for a future date.")

    if not isinstance(rows, list) or not rows:
        frappe.throw("No attendance rows were provided.")

    members = set(
        frappe.get_all(
            "Student Group Student",
            filters={"parent": group, "parenttype": "Student Group"},
            pluck="student",
        )
    )

    existing = {
        row.student: row
        for row in frappe.get_all(
            "Student Attendance",
            filters={
                "student_group": group,
                "date": date,
                "docstatus": ("!=", 2),
            },
            fields=["name", "student", "status", "docstatus"],
        )
    }

    created = 0
    updated = 0

    for row in rows:
        if not isinstance(row, dict):
            continue

        student = row.get("student")
        status = row.get("status")

        if not student or student not in members:
            frappe.throw(f"{student} is not a member of {group}.")

        if status not in ("Present", "Absent", "Leave"):
            frappe.throw(
                f"Invalid attendance status for {student}: {status}. "
                "Choose Present, Absent or Leave."
            )

        record = existing.get(student)

        if record:
            frappe.db.set_value(
                "Student Attendance",
                record.name,
                "status",
                status,
                update_modified=True,
            )
            updated += 1
        else:
            doc = frappe.new_doc("Student Attendance")
            doc.student = student
            doc.student_name = frappe.db.get_value(
                "Student", student, "student_name"
            )
            doc.student_group = group
            doc.date = date
            doc.status = status
            doc.flags.ignore_permissions = True
            doc.insert()
            doc.submit()
            created += 1

    return {
        "success": True,
        "student_group": group,
        "date": date,
        "created": created,
        "updated": updated,
        "message": (
            f"Attendance saved for {group} on {date} "
            f"({created} new, {updated} updated)."
        ),
    }