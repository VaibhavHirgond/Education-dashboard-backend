import frappe

from backend_custom_app.api.messages import _notification_link_for, _message_marker_groups

MESSAGE_MARKER_PREFIX = "[messages:"


def execute():
    logs = frappe.get_all(
        "Notification Log",
        filters={"description": ["like", "%[messages:%"]},
        fields=["name", "description", "link", "document_type", "document_name", "for_user"],
        order_by="creation desc",
        limit_page_length=0,
    )

    changed = 0
    i = 0
    while i < len(logs):
        log = logs[i]
        marker_at = (log.description or "").find(MESSAGE_MARKER_PREFIX)
        groups = _message_marker_groups(log.description)
        desired_link = _notification_link_for(log.for_user, groups[0]) if groups else ""
        needs_link = bool(desired_link) and log.link != desired_link
        needs_document = bool(log.document_type or log.document_name)
        if marker_at >= 0 and (needs_link or needs_document):
            frappe.db.set_value(
                "Notification Log",
                log.name,
                {
                    "link": desired_link,
                    "document_type": None,
                    "document_name": None,
                },
                update_modified=False,
            )
            changed = changed + 1
        i = i + 1

    if changed:
        frappe.db.commit()
