if (!window.attendance_list_filters_patched) {
  window.attendance_list_filters_patched = true
  var attendanceFilterTries = 0
  var attendanceFilterTimer = setInterval(function() {
    attendanceFilterTries = attendanceFilterTries + 1
    if (window.frappe && window.frappe.views && window.frappe.views.ListView && window.frappe.views.ListView.prototype) {
      clearInterval(attendanceFilterTimer)
      var originalAfterRender = window.frappe.views.ListView.prototype.after_render
      window.frappe.views.ListView.prototype.after_render = function() {
        if (originalAfterRender) {
          originalAfterRender.apply(this, arguments)
        }
        var doctype = this.doctype
        if (doctype !== 'Student Attendance' && doctype !== 'Attendance') {
          return
        }
        var params = new URLSearchParams(window.location.search)
        if (params.get('from_admin_dashboard') !== '1') {
          return
        }
        params.delete('from_admin_dashboard')
        var cleanPath = window.location.pathname
        if (params.toString()) {
          cleanPath = cleanPath + '?' + params.toString()
        }
        window.history.replaceState(null, '', cleanPath)
        window.frappe.call({
          method: 'backend_custom_app.api.attendance_links.clear_attendance_list_filters',
          args: { doctype: doctype },
          silent: true
        })
      }
    } else if (attendanceFilterTries > 200) {
      clearInterval(attendanceFilterTimer)
    }
  }, 50)
}
