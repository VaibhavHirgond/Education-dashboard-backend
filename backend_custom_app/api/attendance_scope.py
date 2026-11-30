import frappe
from frappe.utils import getdate


def normalize_date_range(start, end):
	start_value = str(start or "").strip()
	end_value = str(end or "").strip()

	if not start_value or not end_value:
		frappe.throw("Both start date and end date are required.", frappe.ValidationError)

	try:
		start_date = getdate(start_value)
		end_date = getdate(end_value)
	except Exception:
		frappe.throw("Enter valid start and end dates.", frappe.ValidationError)

	if start_date > end_date:
		frappe.throw("Start date cannot be later than end date.", frappe.ValidationError)

	return start_date.isoformat(), end_date.isoformat()


def normalize_status(value):
	status = str(value or "").strip()

	if not status:
		return ""

	if status not in ("Present", "Absent"):
		frappe.throw("Status must be Present or Absent.", frappe.ValidationError)

	return status


def docstatus_value(value):
	if value is None or str(value).strip() == "":
		return None

	mapping = {
		"Submitted": 1,
		"Draft": 0,
		"Cancelled": 2,
		"1": 1,
		"0": 0,
		"2": 2,
	}
	key = str(value).strip()

	if key not in mapping:
		frappe.throw(
			"Document status must be Submitted, Draft or Cancelled.",
			frappe.ValidationError,
		)

	return mapping[key]


def existing_fields(doctype, candidates):
	meta = frappe.get_meta(doctype)
	fields = []

	for fieldname in candidates:
		if meta.has_field(fieldname) and fieldname not in fields:
			fields.append(fieldname)

	return fields


def matching_student_groups(filters, allowed_groups=None):
	conditions = {}

	for fieldname in ("academic_year", "academic_term", "program", "batch"):
		value = str(filters.get(fieldname) or "").strip()
		if value:
			conditions[fieldname] = value

	student_group = str(filters.get("student_group") or "").strip()
	if student_group:
		if allowed_groups is not None and student_group not in allowed_groups:
			return [""]
		conditions["name"] = student_group
	elif allowed_groups is not None:
		conditions["name"] = ["in", allowed_groups or [""]]

	if not conditions:
		return None

	groups = frappe.get_list(
		"Student Group",
		filters=conditions,
		pluck="name",
		order_by="name asc",
		limit_page_length=0,
	)

	return groups or [""]


def student_attendance_rows(filters, start, end, group_names=None, student_ids=None):
	docstatus = docstatus_value(filters.get("docstatus"))
	if docstatus is None:
		docstatus = 1

	conditions = [
		["date", "between", [start, end]],
		["docstatus", "=", docstatus],
	]

	status = normalize_status(filters.get("status"))
	if status:
		conditions.append(["status", "=", status])
	else:
		conditions.append(["status", "in", ["Present", "Absent"]])

	if group_names is not None:
		conditions.append(["student_group", "in", group_names or [""]])

	if student_ids is not None:
		conditions.append(["student", "in", student_ids or [""]])

	fields = existing_fields(
		"Student Attendance",
		[
			"name",
			"student",
			"student_name",
			"student_group",
			"date",
			"status",
			"course_schedule",
			"link_nvfk",
			"modified_by",
			"owner",
			"creation",
		],
	)

	return frappe.get_list(
		"Student Attendance",
		filters=conditions,
		fields=fields,
		order_by="date desc, name desc",
		limit_page_length=0,
	)


def dedupe_student_rows(rows, prefer_present=True):
	best = {}

	for row in rows:
		key = (row.student, row.date)
		current = best.get(key)

		if current is None:
			best[key] = row
			continue

		if prefer_present and row.status == "Present" and current.status != "Present":
			best[key] = row
		elif not prefer_present:
			best[key] = row

	return list(best.values())
