
frappe.pages['education-dashboard'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Dashboard',
        single_column: true
    });

    page.main.css({
        padding: '0',
        margin: '0',
        overflow: 'hidden',
        background: 'transparent'
    });

    var frame = document.createElement('iframe');
    frame.src = '/assets/frontend_custom_app/frontend/index.html?_=' + Date.now() + '#/?embed=1';
    frame.title = 'Education Dashboard';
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

    var dashboardHeight = null;

    function fitFrame() {
        var rect = frame.getBoundingClientRect();
        if (!rect.width && !rect.height) {
            return;
        }
        if (dashboardHeight !== null) {
            frame.style.height = dashboardHeight + 'px';
            return;
        }
        var available = Math.floor(window.innerHeight - rect.top - 8);
        frame.style.height = Math.max(available, 320) + 'px';
    }

    function setDashboardHeight(event) {
        if (event.origin !== window.location.origin || event.source !== frame.contentWindow) {
            return;
        }
        var message = event.data;
        var height = Number(message && message.height);
        if (!message || message.type !== 'education-dashboard-height' || !Number.isFinite(height) || height <= 0) {
            return;
        }
        dashboardHeight = Math.ceil(height);
        frame.style.height = dashboardHeight + 'px';
    }

    function loadDashboard() {
        fetch('/api/method/backend_custom_app.api.context.get_context', {
            credentials: 'same-origin'
        }).then(function (response) {
            if (!response.ok) {
                return Promise.reject(new Error('Failed to load user context'));
            }
            return response.json();
        }).then(function (result) {
            var context = result.message;
            var route = '/';
            if (context && context.is_instructor) {
                route = '/instructor';
            } else if (context && context.is_student) {
                route = '/';
            } else if (context && context.is_staff) {
                route = '/';
            }
            frame.src = '/assets/frontend_custom_app/frontend/index.html?_=' + Date.now() + '#' + route + '?embed=1';
        }, function (error) {
            console.error('Unable to load the correct dashboard:', error);
            frame.src = '/assets/frontend_custom_app/frontend/index.html?_=' + Date.now() + '#/?embed=1';
        });
    }

    $.getScript('/assets/backend_custom_app/js/desk_dashboard_topbar.js?v=5')
        .done(function () {
            backendDashboardTopbarCreate(page, 'Administrator');
            fitFrame();
        })
        .fail(function () {
            frappe.msgprint(__('Unable to load the dashboard toolbar.'));
        });

    window.addEventListener('message', setDashboardHeight);

    loadDashboard();
    fitFrame();
    window.addEventListener('resize', fitFrame);
};
