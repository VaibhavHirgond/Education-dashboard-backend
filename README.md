# Backend Custom App

Backend Custom App provides the server-side data model, permissions, hooks and Desk integration for an Education-focused portal. It extends ERPNext documents such as Sales Invoice and Payment Entry, Education documents such as Student, Student Attendance and Assessment Result, and the HRMS Attendance document used for teacher attendance links.

The companion frontend app renders the Student Portal and Messages interface. This app supplies the whitelisted APIs, realtime events, fixtures, DocTypes, patches and browser scripts used by that interface.

## Table of contents

1. Features
2. How it works
3. Requirements
4. Installation and update
5. Configuration
6. Project structure
7. DocTypes
8. API reference
9. Permissions and roles
10. Scheduled jobs and hooks
11. Development
12. Troubleshooting
13. Known limitations and roadmap
14. Contributing and licence

## Features

### Administrator

- Admin Dashboard API: returns student, teacher, fee and attendance cards with date and Education filters.
- Attendance list filters: applies Student Attendance or HRMS Attendance list filters before opening the Desk list.
- Attendance list fixtures: add Student Attendance and Attendance columns and standard filters.
- Admissions APIs: list and edit applicants, admission cycles and enrolment actions.
- Fee notification hooks: react to Sales Invoice and Payment Entry submission and cancellation.
- Messages administration: custom groups, members, group admins, send rules, archives, deletion and meeting policy.
- Group meetings: start, schedule, update, cancel and end meetings with Jitsi or approved external links.
- Education sidebar customisation: adds and configures the Messages item in the Education workspace sidebar.
- Login routing: sends Student accounts to the Student Portal through hooks without modifying core files.
- Permission scoping: limits students and instructors to the records they are linked to.

### Instructor

- Instructor Dashboard API: returns the instructor's classes, students, attendance and pending leave context.
- Own-student scoping: attendance, students, leave requests and results are limited to linked student groups.
- Course scoping: Course list and permission hooks use the instructor's Instructor Log assignments.
- Attendance marking: group attendance can be read and marked for instructor-owned groups.
- Messages: read and send in member groups, use polls, attachments, voice notes and group meetings.
- Send restrictions: instructors can restrict students in groups where send-rule management is allowed.

### Student

- Student Portal data APIs: dashboard, fees, attendance, timetable, courses, grades, assessments and notifications.
- Result download: generates an A4 PDF result for a selected assessment group.
- Fees and invoices: reads the student's own fee status and downloads submitted Sales Invoices.
- Leave workflow: lists own leave applications and applies for leave.
- Messages: participate in member groups, use rich message types and join permitted meetings.
- Notifications: scoped student notifications with read-state endpoints.

### Shared platform

- Realtime messaging: publishes group events to group members and suppresses the sender's own toast.
- Private attachments: stores message files as private Frappe files and validates type and size.
- Scheduler jobs: send meeting reminders and daily upcoming-class notifications.
- Desk integration: loads browser scripts for message toasts and attendance list drilldowns.

## How it works

### Architecture

The backend app owns DocTypes, permissions, hooks, scheduled jobs and whitelisted APIs. The frontend app owns the Vue pages and components. The Vue app calls `backend_custom_app.api.*` methods through the Frappe session.

The Messages Desk page embeds the built frontend bundle in an iframe with `embed=1`. The Student Portal serves the same bundle through `student-portal.html`. Meetings use a standalone `group-meeting.html` page served by this app.

```text
Student Portal or Desk iframe
        |
        | Frappe session cookies and CSRF header
        v
backend_custom_app.api.*
        |
        +--> Education / ERPNext / HRMS documents
        +--> custom DocTypes
        +--> realtime events to group members
        +--> scheduler events and notifications
```

### Dashboards and attendance links

`backend_custom_app.api.dashboard.get_admin_dashboard` builds the administrator view. The frontend sends date, academic year, term, program and student-group filters to `backend_custom_app.api.attendance_links` and `backend_custom_app.api.education`. Present and Absent cards open the existing Student Attendance or Attendance list with server-provided filters.

The frontend calls `get_attendance_list_filters` before navigating. `attendance_list_filters.js` removes the drilldown query parameter after the Desk list renders and calls `clear_attendance_list_filters`.

### Fee notification hooks

Sales Invoice and Payment Entry document events call notification helpers in `backend_custom_app.api.student_notifications` and `backend_custom_app.api.payment`. The hooks cover submit and cancel events. Notification rows are scoped to the linked student and exposed through the student notification APIs.

### Messaging

Group membership is resolved at read time from the session user, default groups, class groups and custom group member rows. Removed members are excluded. Every message, send-rule, admin, poll and meeting API rechecks the caller's membership or management rights.

Text, attachments, polls, contacts and meeting messages are stored as `Group Message` records. Private files are created as Frappe `File` documents with `is_private = 1`; downloads require login and group membership. Realtime events use `frappe.publish_realtime` targeted at member users, and the sender is excluded from new-message toasts and unread counts.

### Meetings

Meetings are stored as `Message Group Meeting` records. Creation, editing and policy changes check membership, staff status, group admin status and organiser status. Join information is returned only to group members.

For Jitsi meetings, the backend generates a room id and can add a JWT when the Jitsi site-config keys are present. For external-link meetings, only approved HTTPS hosts are accepted. `process_meeting_schedule` sends 15-minute and start reminders, marks missed meetings and auto-ends long-running live meetings.

### Security model

- Identity comes from the Frappe session user; client-supplied student or instructor ids are not accepted as identity.
- Education access checks reject guests and users without an Education access role.
- Student and instructor scopes are derived from `Student.user`, `Student.student_email_id`, `Student Group Instructor`, `Student Group Student` and `Instructor Log`.
- Message APIs require group membership; custom-group management requires group admin or staff rights.
- Meeting join APIs require group membership.
- Instructor query and permission hooks limit access to assigned students, attendance, results, groups and schedules.
- Message attachments are private and download responses disable caching and sniffing.
- Realtime events are sent to member users only; senders are marked read for their own messages.

## Requirements

- A Frappe v16 bench; `frappe` is installed and managed by bench. The app is named `backend_custom_app` (`app_name = "backend_custom_app"`).
- Python 3.14 or newer, as declared in `pyproject.toml`. No `frappe` Python dependency is listed; `frappe` is supplied by bench. `hooks.py` `required_apps` is commented out, but the code requires the apps below on the site.
- ERPNext, because the app uses Sales Invoice and Payment Entry and ERPNext fixtures.
- Education, because the app uses Student, Student Attendance, Student Group, Assessment Result, Assessment Plan, Program Enrollment, Instructor, Course Enrollment and related documents.
- HRMS, because fixtures and dashboard links use the Attendance document.
- `frontend_custom_app` is required for the Student Portal and Messages UI; install `backend_custom_app` first, then `frontend_custom_app`, then `bench migrate`.
- `frontend_custom_app` `npm install` + `npm run build` must be run in `apps/frontend_custom_app/frontend`; `backend_custom_app` itself needs no Node/npm package install. No Node or npm version is pinned in this repository; `bench build --app backend_custom_app` uses Frappe’s bundled `esbuild`.
- `backend_custom_app` app directory `apps/backend_custom_app`; Python package `apps/backend_custom_app/backend_custom_app`; APIs `backend_custom_app.api.*`; Desk `apps/backend_custom_app/backend_custom_app/backend_custom_app/page`.
- `custom_login` is read-only and not required. Do not edit `frappe`, `erpnext`, `education`, `hrms`, `custom_login`, `hospitality_custom`, `healthcare`, or any other app.

## Installation and update

Run from the Frappe bench root `frappe-bench`. Use real repository URLs or local `apps/` paths instead of `<repository-url>` placeholders. `bench get-app` installs into `apps/`; `bench --site ... install-app ...` installs on a site; `bench build` builds assets; `bench migrate` applies migrations/fixtures.

```bash
cd frappe-bench

# Required core apps are installed/managed by bench: frappe, erpnext, education, hrms.
# Their installation is separate from installing these custom apps.
# If not already apps/ in this bench, fetch core apps with `bench get-app ...` using your organization's sources.
# Custom apps:
bench get-app <repository-url>                 # backend_custom_app
bench get-app <frontend-repository-url>        # frontend_custom_app

bench --site your-site.local install-app backend_custom_app
bench --site your-site.local install-app frontend_custom_app
bench --site your-site.local migrate
bench --site your-site.local clear-cache
bench --site your-site.local clear-website-cache

# Vue frontend dependencies + production output
cd apps/frontend_custom_app/frontend
npm install
npm run build
cd ../../..

# Desk/custom assets + frontend assets
bench build --app backend_custom_app
bench build --app frontend_custom_app
bench restart
```

- `backend_custom_app` app directory: `apps/backend_custom_app`; Python module: `apps/backend_custom_app/backend_custom_app`.
- `frontend_custom_app` app directory: `apps/frontend_custom_app`; npm package: `apps/frontend_custom_app/frontend`; production assets `apps/frontend_custom_app/frontend_custom_app/public/frontend`; generated `apps/frontend_custom_app/frontend_custom_app/www/student-portal.html`.
- `bench build --app backend_custom_app` builds this app’s Desk/browser assets; `bench build --app frontend_custom_app` builds `frontend_custom_app`; `npm run build` in `apps/frontend_custom_app/frontend` is still required for Vue output.
- `bench build --app backend_custom_app` links `backend_custom_app/public`; `bench build --app frontend_custom_app` links `frontend_custom_app/public`; `npm run build` must create `frontend_custom_app/public/frontend` first; `bench build` does not replace `npm run build`.
- `bench get-app` order: `frappe`, `erpnext`, `education`, `hrms`, `backend_custom_app`, `frontend_custom_app`. No extra `custom_login`, `hospitality_custom`, `healthcare`, `kamra`, `crm`, `raven`, `payments`, `pwa_frappe`, `demo_hospitality`, `cars_management`, `changai`, `mcp-erpnext`, `kamra_git`, `nul` install is added by this app. Site roles/fixtures still need normal configuration.
- No persistent test users, dummy data, database reset, secret printing or `sites/hotel_site_admin_credentials.txt`.
- The frontend app must also be built before the portal or Desk iframe is used. See `apps/frontend_custom_app/README.md`.

After Python changes, run migrate when DocType metadata changed, clear cache, and restart the bench. After frontend changes, rebuild the frontend and hard-refresh the browser.

## Configuration

Site-config key names only are listed here. Values are intentionally omitted.

| Key | Purpose | Default defined in code |
| --- | --- | --- |
| `messages_jitsi_domain` | Jitsi host used for generated meeting rooms | `meet.jit.si` |
| `messages_jitsi_app_id` | Jitsi JWT app id when signed tokens are used | Empty string |
| `messages_jitsi_secret` | Jitsi JWT signing secret when signed tokens are used | Empty string |
| `max_file_size` | Upper bound used with per-category message attachment limits | `10485760` bytes |
| `socketio_port` | Port returned by the message socket config API | `9000` |
| `developer_mode` | Returned by the message socket config API | Boolean from site config |
| `whatsapp_phone_number_id` | WhatsApp notification helper identifier | None |
| `whatsapp_access_token` | WhatsApp notification helper credential | None |
| `ignore_csrf` | Development-only key documented for the Vite dev server | None stated |
| `webserver_port` | Frappe web port used by the Vite dev proxy | None stated |

Scheduler events must be enabled for meeting reminders and daily upcoming-class notifications.

Roles used by the code include Administrator, System Manager, Education Manager, Academics User, Education User, Instructor, Student and Guardian. Staff role checks use Administrator, System Manager, Education Manager and Academics User.

## Project structure

```text
apps/backend_custom_app/
├── backend_custom_app/                 Python package `backend_custom_app`
│   ├── api/                            whitelisted APIs and helpers; `set_activity`, `get_activity`, `upload_chat_attachment`
│   ├── backend_custom_app/             app inner folder
│   │   ├── doctype/                    custom DocType folders
│   │   └── page/                       Desk pages; EDIT ONLY THIS `page`; `messages/messages.js`; `#backend-dashboard-topbar`; `backend-dashboard-topbar`; `backend-dashboard-topbar-style`; `backendDashboardThemeSync`; `desk_dashboard_topbar.js?v=`; `minmax(0, 460px)`
│   ├── page/                           stale duplicate Desk `page`; never edit
│   ├── config/                         app configuration module
│   ├── fixtures/                       Property Setter, List View Settings, Custom Field/Property Setter fixtures
│   ├── hooks.py                        app hooks, `app_name`, `app_include_js`, `app_include_css`, `required_apps` commented, `fixtures`, `on_login`, `after_install`
│   ├── patches/                        data and permission patches; never edit patches/migrations for doc changes here
│   ├── patches.txt                     post-model-sync patch list
│   ├── public/js/                      Desk browser scripts `messages_notifications.js`, `desk_dashboard_topbar.js`, `attendance_list_filters.js`, `backend-dashboard-topbar`
│   ├── public/css/                     Desk CSS `desk_dashboard_topbar.css`, `qb-theme-syncing`, `msg-hit`, `minmax(0, 460px)`
│   ├── public/frontend/                generated frontend output if linked; not hand-edited
│   ├── templates/                      template modules
│   └── www/group-meeting.html          standalone meeting join page; do not touch meeting pages unless requested
├── license.txt
├── pyproject.toml
└── README.md
```

## DocTypes

| DocType | Purpose | Key fields |
| --- | --- | --- |
| Group Message | Stores chat messages and meeting messages | `group`, `sender`, `message_text`, `sent_at`, `message_type`, `attachment_file`, `poll`, `meeting` |
| Group Message Read | Stores per-user read, archive and clear state | `user`, `group`, `last_read_on`, `archived`, `cleared_at` |
| Group Poll | Stores a group poll | `group`, `question`, `created_by`, `is_closed`, `message`, `options` |
| Group Poll Option | Child row for poll choices | `option_text`, `option_index` |
| Group Poll Vote | Stores a user's poll choice | `poll`, `user`, `option_index` |
| Message Group | Stores default, class and custom groups | `group_name`, `group_type`, `student_group`, `is_default`, `send_mode`, `meeting_policy`, `members` |
| Message Group Member | Child row for group membership and rights | `user`, `is_admin`, `read_only`, `can_send`, `added_by`, `added_on` |
| Message Group Meeting | Stores meeting metadata and reminder state | `group`, `title`, `meeting_type`, `provider`, `status`, `scheduled_start`, `started_at`, `ended_at`, `organiser`, `message` |
| Message Group Removed Member | Audit of removed members | `group`, `user`, `removed_by`, `removed_on`, `reason` |
| Message Send Rule Audit | Audit of send-rule changes | `changed_by`, `group`, `member`, `setting`, `old_value`, `new_value`, `changed_on` |
| Message Group Admin Audit | Audit of group admin changes | `group`, `actor`, `target`, `action`, `time` |

## API reference

All methods below are decorated with `frappe.whitelist`.

### Admissions

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.admissions.get_applicants` | List applicants | Staff |
| `backend_custom_app.api.admissions.get_applicant` | Read one applicant | Staff |
| `backend_custom_app.api.admissions.get_admissions` | List admission cycles | Staff |
| `backend_custom_app.api.admissions.get_admission` | Read one admission cycle | Staff |
| `backend_custom_app.api.admissions.get_link_options` | Return link-field options | Staff |
| `backend_custom_app.api.admissions.save_admission` | Create or update an admission cycle | Staff |
| `backend_custom_app.api.admissions.delete_admission` | Delete an admission cycle | Staff |
| `backend_custom_app.api.admissions.save_applicant` | Create or update an applicant | Staff |
| `backend_custom_app.api.admissions.set_applicant_status` | Change applicant status | Staff |
| `backend_custom_app.api.admissions.enroll_applicant` | Enrol an applicant | Staff |

### Attendance links and context

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.attendance_links.get_attendance_list_filters` | Build Student Attendance or Attendance list filters | Staff |
| `backend_custom_app.api.attendance_links.clear_attendance_list_filters` | Clear drilldown filters after list render | Staff; instructor portal exception |
| `backend_custom_app.api.attendance_links.get_admin_attendance_filter_options` | Return dashboard filter options | Staff |
| `backend_custom_app.api.context.get_context` | Return role and portal context | Users with Education access |
| `backend_custom_app.api.dashboard.get_admin_dashboard` | Return administrator dashboard data | Staff |

### Authentication

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.auth.get_csrf_token` | Return a CSRF token | Guest allowed |
| `backend_custom_app.api.auth.create_user` | Validate and create an enabled user | Guest allowed by decorator; validated in code |

### Education portal

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.education.get_dashboard` | Return role-aware dashboard data | Education scope |
| `backend_custom_app.api.education.get_instructor_students_attendance` | Return instructor student attendance | Education scope |
| `backend_custom_app.api.education.get_students` | Return scoped students | Education scope |
| `backend_custom_app.api.education.get_fees` | Return scoped fee data | Education scope |
| `backend_custom_app.api.education.get_notifications` | Return Education notifications | Education scope |
| `backend_custom_app.api.education.get_attendance` | Return scoped attendance | Education scope |
| `backend_custom_app.api.education.get_courses` | Return scoped courses | Education scope |
| `backend_custom_app.api.education.get_course_schedules` | Return scoped course schedules | Education scope |
| `backend_custom_app.api.education.get_assessments` | Return scoped assessments | Education scope |
| `backend_custom_app.api.education.get_grades` | Return the student's grades | Student portal users |
| `backend_custom_app.api.education.download_result` | Generate an A4 PDF result | Student portal users |
| `backend_custom_app.api.education.download_marks_card` | Backward-compatible result download wrapper | Student portal users |
| `backend_custom_app.api.education.get_instructors` | List instructors | Staff |
| `backend_custom_app.api.education.get_student_groups` | Return scoped student groups | Education scope |
| `backend_custom_app.api.education.get_group_attendance_roster` | Return a group attendance roster | Group access check |
| `backend_custom_app.api.education.mark_attendance` | Mark group attendance | Group access check |

### Holidays, invoices, leave and notifications

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.holidays.get_holidays` | Return the built-in holiday display data | No explicit role check |
| `backend_custom_app.api.invoices.download_invoice` | Download a submitted Sales Invoice | Education scope; instructors rejected |
| `backend_custom_app.api.leave.get_my_groups` | Return the caller's active student groups | Education access |
| `backend_custom_app.api.leave.apply_leave` | Submit a student leave application | Education access |
| `backend_custom_app.api.leave.get_leave_applications` | List scoped leave applications | Education access |
| `backend_custom_app.api.leave.approve_leave` | Approve leave and update attendance | Staff or owning instructor |
| `backend_custom_app.api.leave.reject_leave` | Reject or cancel leave | Staff or owning instructor |
| `backend_custom_app.api.student_notifications.get_student_notifications` | List scoped student notifications | Education scope |
| `backend_custom_app.api.student_notifications.mark_student_notification_read` | Mark one notification read | Notification owner |
| `backend_custom_app.api.student_notifications.mark_all_student_notifications_read` | Mark all notifications read | Notification owner |
| `backend_custom_app.api.students.create_student` | Create a Student record | Staff |

### Payments

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.payments.get_payment_status` | Return the caller's payment status | Linked student |
| `backend_custom_app.api.payments.create_payment_request` | Create a server-priced payment request | Linked student |

### Messages: groups and messages

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.messages.get_my_groups` | List the caller's groups | Logged-in group member context |
| `backend_custom_app.api.messages.get_unread_counts` | Return unread counts | Logged-in group member context |
| `backend_custom_app.api.messages.get_group_messages` | Read group messages | Group member |
| `backend_custom_app.api.messages.get_group_send_rules` | Read group send rules | Group member |
| `backend_custom_app.api.messages.update_group_send_rules` | Update group send rules | Group admin or manager |
| `backend_custom_app.api.messages.set_group_member_send_restriction` | Restrict one member's sending | Group admin or manager |
| `backend_custom_app.api.messages.get_group_admins` | List group admins | Group member |
| `backend_custom_app.api.messages.promote_group_member` | Promote a custom-group member | Custom-group manager |
| `backend_custom_app.api.messages.dismiss_group_member` | Dismiss a custom-group admin | Custom-group manager |
| `backend_custom_app.api.messages.publish_group_typing` | Publish a rate-limited typing event | Group member |
| `backend_custom_app.api.messages.send_group_message` | Send a text or sticker message | Group member with send rights |
| `backend_custom_app.api.messages.upload_group_attachment` | Upload a private message attachment | Group member with send rights |
| `backend_custom_app.api.messages.download_group_file` | Download a private message attachment | Logged-in group member |
| `backend_custom_app.api.messages.create_group_poll` | Create a poll | Group member with send rights |
| `backend_custom_app.api.messages.vote_group_poll` | Vote in a poll | Group member |
| `backend_custom_app.api.messages.close_group_poll` | Close a poll | Poll creator or group manager |
| `backend_custom_app.api.messages.mark_group_read` | Mark group messages read | Group member |
| `backend_custom_app.api.messages.set_group_archived` | Archive or unarchive a group | Group member |
| `backend_custom_app.api.messages.get_group_shared_items` | List shared files and links | Group member |
| `backend_custom_app.api.messages.delete_group_message` | Delete the caller's own message | Message sender |
| `backend_custom_app.api.messages.get_message_socket_config` | Return realtime socket config | Logged-in user |

### Messages: membership and group administration

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.messages.get_removed_group_members` | List removed custom-group members | Custom-group manager |
| `backend_custom_app.api.messages.remove_group_member` | Remove a custom-group member | Custom-group manager |
| `backend_custom_app.api.messages.restore_group_member` | Restore a removed member | Custom-group manager |
| `backend_custom_app.api.messages.bulk_remove_group_members` | Remove several custom-group members | Custom-group manager |
| `backend_custom_app.api.messages.bulk_restore_group_members` | Restore several removed members | Custom-group manager |
| `backend_custom_app.api.messages.create_message_group` | Create a custom group | Logged-in user with Education access |
| `backend_custom_app.api.messages.add_message_group_members` | Add members to a custom group | Custom-group manager |
| `backend_custom_app.api.messages.get_message_group_candidates` | Search eligible members | Logged-in user; group rules apply |
| `backend_custom_app.api.messages.clear_group_chat` | Clear group chat for the caller | Group member |
| `backend_custom_app.api.messages.exit_message_group` | Exit a custom group | Group member |
| `backend_custom_app.api.messages.delete_message_group` | Delete a custom group | Custom-group manager |

### Messages: meetings

| Method | Purpose | Who may call it |
| --- | --- | --- |
| `backend_custom_app.api.messages.set_group_meeting_policy` | Set who may manage meetings | Group admin or staff; students rejected |
| `backend_custom_app.api.messages.start_meeting` | Start an immediate meeting | Member with meeting rights |
| `backend_custom_app.api.messages.schedule_meeting` | Schedule a meeting | Member with meeting rights |
| `backend_custom_app.api.messages.update_meeting` | Update a meeting | Organiser or meeting manager |
| `backend_custom_app.api.messages.cancel_meeting` | Cancel a scheduled meeting | Organiser or meeting manager |
| `backend_custom_app.api.messages.end_meeting` | End a live meeting for everyone | Organiser or meeting manager |
| `backend_custom_app.api.messages.list_meetings` | List group meetings | Group member |
| `backend_custom_app.api.messages.get_meeting_join_info` | Return join details for a meeting | Group member |

## Permissions and roles

| Role or context | Access defined in code |
| --- | --- |
| Administrator and System Manager | Staff access, Dashboards, admissions, all message and meeting management APIs |
| Education Manager and Academics User | Staff access, admin dashboard, attendance filters, admissions and group management |
| Admin-role users | Custom group member and admin management, send rules and meeting policy within managed groups |
| Instructor | Own classes, students, attendance, leave and courses; messages and meetings in member groups |
| Student | Own portal data, fees, grades, attendance, leave, notifications, messages and permitted meeting joins |

Students are restricted from Sales Invoice access and meeting policy changes. Instructors are restricted to linked groups and cannot use APIs that expose all instructors. Custom-group admin management is limited to custom groups.

## Scheduled jobs and hooks

| Hook or job | Schedule or event | Purpose |
| --- | --- | --- |
| `backend_custom_app.api.messages.process_meeting_schedule` | Scheduler `all` | Reminders, missed meeting detection and auto-end |
| `backend_custom_app.api.student_notifications.notify_upcoming_classes` | Scheduler `daily` | Daily upcoming-class notifications |
| `backend_custom_app.api.payment.payment_entry_submitted` | Payment Entry `on_submit` | Payment notification after submission |
| `backend_custom_app.api.student_notifications.payment_entry_cancelled` | Payment Entry `on_cancel` | Payment notification after cancellation |
| `backend_custom_app.api.student_notifications.sales_invoice_submitted` | Sales Invoice `on_submit` | Fee notification after submission |
| `backend_custom_app.api.student_notifications.sales_invoice_cancelled` | Sales Invoice `on_cancel` | Fee notification after cancellation |
| `backend_custom_app.api.student_notifications.attendance_submitted` | Student Attendance `on_submit` | Attendance notification |
| `backend_custom_app.api.student_notifications.attendance_updated` | Student Attendance `on_update_after_submit` | Attendance change notification |
| `backend_custom_app.api.student_notifications.leave_approved` | Student Leave Application `on_submit` | Leave approval notification |
| `backend_custom_app.api.student_notifications.leave_rejected` | Student Leave Application `on_cancel` | Leave rejection notification |
| `backend_custom_app.api.student_notifications.assessment_result_submitted` | Assessment Result `on_submit` | Grade notification |
| `backend_custom_app.api.student_notifications.assessment_plan_submitted` | Assessment Plan `on_submit` | Assessment notification |
| `backend_custom_app.api.messages.student_group_after_insert` | Student Group `after_insert` | Create or update class group |
| `backend_custom_app.api.messages.student_group_on_update` | Student Group `on_update` | Update class group |
| `backend_custom_app.api.messages.student_group_after_rename` | Student Group `after_rename` | Rename class group |
| `backend_custom_app.api.messages.student_group_on_trash` | Student Group `on_trash` | Remove class group |
| `backend_custom_app.api.login_redirect.redirect_student_after_login` | `on_login` | Send Student accounts to the portal |
| `backend_custom_app.api.login_redirect.rewrite_student_login_response` | `after_request` | Rewrite successful login response for students |
| `messages_notifications.js` | Desk include | Message toast, sound and CSRF retry |
| `attendance_list_filters.js` | Desk include | Apply and clear attendance drilldown filters |

`after_install` runs default group setup, Education sidebar setup and Messages page repair patches. `patches.txt` contains the post-model-sync patch list for permissions, default groups, sidebar items and notification repairs.

There is no active `doctype_list_js` hook. Attendance list behaviour is loaded through `app_include_js`.

Fixtures cover `Property Setter` and `List View Settings` for Student Attendance and Attendance.

## Development

Use developer mode in the bench for iterative work:

```bash
bench --site your-site.local set-config developer_mode 1
bench --site your-site.local clear-cache
bench restart
```

After Python-only changes that do not alter DocType metadata, clear cache and restart. After DocType or fixture changes, run migrate first.

Tests exist for notification behaviour:

```bash
bench --site your-site.local run-tests --module backend_custom_app.api.test_student_notifications
bench --site your-site.local run-tests --module backend_custom_app.api.test_assessment_plan_notifications
```

No tests were found for messages, meetings, login redirects or patch workflows.

Inspect application logs with:

```bash
bench --site your-site.local logs
bench logs
```

The repository includes a pre-commit configuration with whitespace, merge-conflict, AST, JSON, TOML, YAML, debug-statement, ruff, prettier and eslint hooks.

## Troubleshooting

- After a frontend build, hard-refresh the browser; the portal references hashed bundle names.
- Camera capture reports a browser requirement for HTTPS or localhost when permission is unavailable.
- Meeting reminders require the Frappe scheduler to be running.
- Message toasts use `messages_notifications.js`; if they do not appear, check that the Desk script asset is current and that browser sound is unlocked.
- Private attachment downloads require session login and group membership.
- The bench file watcher can print `Inotify queue overflowed` in the terminal; use the application logs to distinguish watcher noise from API errors.

## Known limitations and roadmap

- The default Jitsi domain is public. The app gates its own join page by membership, but provider-level access control requires signed tokens and a configured Jitsi deployment.
- Signed Jitsi tokens are optional and depend on the Jitsi site-config keys; without them, a shared room URL is not protected by this app.
- Zoom and Google Meet links are external URLs only. Automatic meeting creation with those providers is not implemented.
- Camera capture requires HTTPS or localhost; microphone capture uses browser media APIs.
- Reminder and auto-end behaviour depends on the Frappe scheduler.
- Realtime message and meeting events are published to group members only, and the sender does not receive an unread badge.
- No roadmap is declared in this repository.

## Contributing and licence

Contribute only to `apps/backend_custom_app` and `apps/frontend_custom_app`. Do not modify Frappe, ERPNext, HRMS or Education core. `apps/custom_login` is read-only. Do not read `hospitality_custom` or `healthcare` code. Preserve existing behaviour covered by the notification tests and browser checks before changing related code.

### Development invariants

- No commits, pushes, stashes, checkouts or resets. No database reset, no dummy data, no persistent test users, no test records, no printed keys/tokens/passwords, no opening `sites/hotel_site_admin_credentials.txt`.
- Desk pages: edit ONLY inner `apps/backend_custom_app/backend_custom_app/backend_custom_app/page`. Never edit stale outer `apps/backend_custom_app/backend_custom_app/page`.
- Generated files are not hand-edited: `frontend_custom_app/public/frontend`, `frontend_custom_app/www/student-portal.html`, `apps/frontend_custom_app/frontend_custom_app/public/frontend`, `apps/frontend_custom_app/frontend_custom_app/www/student-portal.html`, `backend_custom_app/public/frontend`. Rebuild `npm run build`, `bench build`, `clear-cache`, `bench restart`.
- App JavaScript style: `var`, `for`, string concatenation. No template literals, `switch`, `forEach`, `try/catch`, or comments.
- No `!important`, `[class*=]`, `:deep`, `transition: all`, `html[data-theme="dark"] #app`, global override lists, `@deep`, `@global`.
- Use `--qb-*`. Light look unchanged except requested; dark must work. New tokens in BOTH light and dark.
- Smallest change. Do not rewrite working code. Do not touch `frameSrc`, `syncFrame`, `?group=` logic, notification link code, patches, migrations, meeting pages, who can send/create polls/share contacts, or unrequested `set_activity`/`get_activity` changes.
- Keep checklist preserved: `#backend-dashboard-topbar`, `backend-dashboard-topbar`, `backend-dashboard-topbar-style`, `backendDashboardThemeSync`, `desk_dashboard_topbar.js?v=`, `data-embedded-dashboard`, `messagesFrameThemeSync`, `installPortalThemeSync`, `qb-theme-syncing`, `PortalThemeToggle`, `portal-content-fixed`, `set_activity`, `get_activity`, `upload_chat_attachment`, `msg-hit`, `aria-modal`, `isComposing`, `minmax(0, 460px)`, `qa_tools/theme_check.js`.
- `frontend_custom_app` `PortalMenuButton`, `PortalShell`, `Sidebar`, `PortalThemeToggle`, `mobileMenuOpen`, `toggleMobileMenu`, `body.messages-chat-open`, `data-embedded-dashboard`, `portal-content-fixed`, `page-top-safe` changes belong in `apps/frontend_custom_app`.
- `qa_tools/theme_check.js` run `node ~/frappe-v16/qa_tools/theme_check.js` in matching workspace; built output no `[class*=`, `:deep`, `transition: all`, `html[data-theme="dark"] #app`.

Install the repository hooks with `pre-commit install`. Keep changes documentation or code in the custom apps only.

The repository declares `app_license = "mit"` and includes `license.txt` with MIT License text.
