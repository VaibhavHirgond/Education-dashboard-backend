
frappe.pages['instructor-dashboard'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Instructor Dashboard',
        single_column: true
    });

    page.main.css({
        padding: '0',
        margin: '0',
        overflow: 'hidden',
        background: 'transparent'
    });

    var frame = document.createElement('iframe');
    frame.src = '/assets/frontend_custom_app/frontend/index.html?_=' + Date.now() + '#/instructor?embed=1';
    frame.title = 'Instructor Dashboard';
    frame.style.width = '100%';
    frame.style.height = '700px';
    frame.style.border = '0';
    frame.style.display = 'block';
    frame.style.verticalAlign = 'top';
    frame.style.backgroundColor = 'transparent';
    page.main[0].appendChild(frame);
    frame.addEventListener('load', function () {
        if (window.backendDashboardThemeSync) {
            window.backendDashboardThemeSync.apply();
        }
    });

    function fitFrame() {
        var rect = frame.getBoundingClientRect();
        if (!rect.width && !rect.height) {
            return;
        }
        var available = Math.floor(window.innerHeight - rect.top - 8);
        frame.style.height = Math.max(available, 320) + 'px';
    }

    $.getScript('/assets/backend_custom_app/js/desk_dashboard_topbar.js?v=7')
        .done(function () {
            backendDashboardTopbarCreate(page, 'Instructor');
            fitFrame();
        })
        .fail(function () {
            frappe.msgprint(__('Unable to load the dashboard toolbar.'));
        });

    fitFrame();
    window.addEventListener('resize', fitFrame);
};
