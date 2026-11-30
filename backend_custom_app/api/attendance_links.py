import frappe
from frappe.model.utils.user_settings import get_user_settings, update_user_settings

from backend_custom_app.api.attendance_scope import (
	docstatus_value,
	matching_student_groups,
	normalize_date_range,
	normalize_status,
)
from backend_custom_app.api.dashboard import _instructor_employees
from backend_custom_app.api.permissions import is_instructor_portal, require_staff


@frappe.whitelist(methods=["GET"])
def get_attendance_list_filters(
	start_date=None,
	end_date=None,
	status=None,
	docstatus="Submitted",
	academic_year=None,
	academic_term=None,
	program=None,
	student_group=None,
):
	require_staff()

	start, end = normalize_date_range(start_date, end_date)
	status = normalize_status(status)

	if not status:
		frappe.throw("Status is required.", frappe.ValidationError)

	docstatus = docstatus_value(docstatus)

	groups = matching_student_groups(
		{
			"academic_year": academic_year,
			"academic_term": academic_term,
			"program": program,
			"student_group": student_group,
		}
	)

	attendance_exists = bool(frappe.db.exists("DocType", "Attendance"))
	employees = [name for name in _instructor_employees() if name] if attendance_exists else []
	available = bool(attendance_exists and employees)

	if not attendance_exists:
		message = "HRMS Attendance is not available. Install HRMS and link Instructors to Employees."
	elif not employees:
		message = "No active Instructor is linked to an Employee. Link an Instructor to an Employee to use teacher attendance."
	else:
		message = ""

	return {
		"start_date": start,
		"end_date": end,
		"status": status,
		"docstatus": docstatus or 1,
		"student_groups": [] if groups is None else groups,
		"employees": employees,
		"attendance_doctype": "Attendance",
		"attendance_doctype_exists": attendance_exists,
		"available": available,
		"message": message,
	}


@frappe.whitelist(methods=["POST"])
def clear_attendance_list_filters(doctype=None):
	doctype = str(doctype or "").strip()
	if doctype not in ("Student Attendance", "Attendance"):
		frappe.throw("Unsupported doctype.", frappe.ValidationError)

	if not (doctype == "Student Attendance" and is_instructor_portal()):
		require_staff()

	data = frappe.parse_json(get_user_settings(doctype, for_update=True))
	if not isinstance(data, dict):
		data = {}

	list_settings = data.get("List")
	if not isinstance(list_settings, dict):
		list_settings = {}

	list_settings["filters"] = []
	data["List"] = list_settings

	update_user_settings(doctype, frappe.as_json(data), for_update=True)
	frappe.db.sql(
		"""update `__UserSettings` set data=%s where user=%s and doctype=%s""",
		(frappe.as_json(data), frappe.session.user, doctype),
	)

	return {"doctype": doctype, "cleared": True}


@frappe.whitelist(methods=["GET"])
def get_admin_attendance_filter_options():
	require_staff()

	return {
		"academic_years": _options("Academic Year", "name"),
		"academic_terms": _options("Academic Term", "name"),
		"programs": _options("Program", "program_name"),
		"student_groups": _group_options(),
	}


def _options(doctype, label_field):
	meta = frappe.get_meta(doctype)
	field = label_field if meta.has_field(label_field) else "name"
	rows = frappe.get_list(
		doctype,
		fields=["name", field],
		order_by="name asc",
		limit_page_length=0,
	)

	values = []
	for row in rows:
		values.append(
			{
				"value": row.name,
				"label": row.get(field) or row.name,
			}
		)
	return values


def _group_options():
	meta = frappe.get_meta("Student Group")
	label_field = (
		"student_group_name" if meta.has_field("student_group_name") else "name"
	)
	rows = frappe.get_list(
		"Student Group",
		fields=["name", label_field],
		order_by=label_field + " asc",
		limit_page_length=0,
	)

	values = []
	for row in rows:
		values.append(
			{
				"value": row.name,
				"label": row.get(label_field) or row.name,
			}
		)
	return values
