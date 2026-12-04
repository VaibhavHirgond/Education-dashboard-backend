frappe.pages['messages'].on_page_load = function (wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: 'Messages',
        single_column: true
    });

    page.page_head.hide();
    page.main.css({
        padding: '0',
        margin: '0',
        overflow: 'hidden'
    });
    page.container.css({
        padding: '0',
        margin: '0',
        height: '100vh',
        overflow: 'hidden'
    });

    var frame = document.createElement('iframe');
    frame.title = 'Messages';
    frame.setAttribute('allow', 'camera; microphone; display-capture; autoplay; fullscreen');
    frame.style.width = '100%';
    frame.style.height = '100vh';
    frame.style.border = '0';
    frame.style.display = 'block';
    page.main[0].appendChild(frame);

    function resolveDeskTheme() {
        var parentRoot = document.documentElement;
        var theme = String(parentRoot.getAttribute('data-theme') || '').toLowerCase();
        var themeMode = String(parentRoot.getAttribute('data-theme-mode') || '').toLowerCase();
        var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
        if (themeMode === 'automatic' || themeMode === 'auto') {
            return prefersDark ? 'dark' : 'light';
        }
        if (themeMode === 'dark' || themeMode === 'light') {
            return themeMode;
        }
        if (theme === 'dark' || theme === 'light') {
            return theme;
        }
        return prefersDark ? 'dark' : 'light';
    }

    function syncFrameTheme() {
        var currentTheme = resolveDeskTheme();
        var activeFrame = window.messagesFrameThemeSync && window.messagesFrameThemeSync.frame ? window.messagesFrameThemeSync.frame : frame;
        var frameRoot = activeFrame.contentDocument && activeFrame.contentDocument.documentElement;
        if (frameRoot) {
            frameRoot.setAttribute('data-theme', currentTheme);
            frameRoot.setAttribute('data-theme-mode', currentTheme);
            frameRoot.style.colorScheme = currentTheme;
            frameRoot.classList.add('qb-theme-syncing');
            window.setTimeout(function () {
                frameRoot.classList.remove('qb-theme-syncing');
            }, 220);
        }
        if (activeFrame.contentWindow) {
            activeFrame.contentWindow.postMessage({
                type: 'backend-dashboard-theme',
                theme: currentTheme
            }, window.location.origin);
        }
    }

    if (!window.messagesFrameThemeSync) {
        window.messagesFrameThemeSync = {
            observer: new MutationObserver(syncFrameTheme),
            media: window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null,
            frame: frame
        };
        window.messagesFrameThemeSync.observer.observe(document.documentElement, {
            attributes: true,
            attributeFilter: ['data-theme', 'data-theme-mode']
        });
        if (window.messagesFrameThemeSync.media) {
            window.messagesFrameThemeSync.media.addEventListener('change', syncFrameTheme);
        }
        document.addEventListener('visibilitychange', function () {
            if (document.visibilityState === 'hidden') {
                window.messagesFrameThemeSync.observer.disconnect();
            } else {
                window.messagesFrameThemeSync.observer.observe(document.documentElement, {
                    attributes: true,
                    attributeFilter: ['data-theme', 'data-theme-mode']
                });
                syncFrameTheme();
            }
        });
        window.addEventListener('pagehide', function () {
            window.messagesFrameThemeSync.observer.disconnect();
        });
        window.addEventListener('pageshow', function () {
            window.messagesFrameThemeSync.observer.observe(document.documentElement, {
                attributes: true,
                attributeFilter: ['data-theme', 'data-theme-mode']
            });
            syncFrameTheme();
        });
    } else {
        window.messagesFrameThemeSync.frame = frame;
    }

    frame.addEventListener('load', syncFrameTheme);

    var previousDeskRoute = '/desk';

    function validDeskPath(path) {
        var clean = String(path || '').split('?')[0].split('#')[0];
        return clean === '/desk' || clean.indexOf('/desk/') === 0;
    }

    function routePathFromHistory(route) {
        var parts = [];
        for (var i = 0; i < route.length; i = i + 1) {
            var part = route[i];
            if (part === null || part === undefined || typeof part === 'object') {
                continue;
            }
            var text = String(part);
            if (text) {
                parts.push(encodeURIComponent(text));
            }
        }
        if (!parts.length) {
            return '';
        }
        return '/desk/' + parts.join('/');
    }

    function previousDeskRoutePath() {
        var history = frappe.route_history || [];
        var i = history.length - 1;
        while (i >= 0) {
            var route = history[i];
            if (route && route.length && route[0] !== 'messages') {
                var path = routePathFromHistory(route);
                if (validDeskPath(path)) {
                    return path;
                }
            }
            i = i - 1;
        }
        return '/desk';
    }

    function publishPreviousDeskRoute() {
        previousDeskRoute = previousDeskRoutePath();
        var activeFrame = window.messagesFrameThemeSync && window.messagesFrameThemeSync.frame ? window.messagesFrameThemeSync.frame : frame;
        if (activeFrame && activeFrame.contentWindow) {
            activeFrame.contentWindow.backendMessagesPreviousRoute = previousDeskRoute;
        }
    }

    window.messagesPreviousDeskRouteSync = publishPreviousDeskRoute;
    frame.addEventListener('load', publishPreviousDeskRoute);

    var messagesRouteKey = 'backend_custom_app.messages.base_route';
    var cleanBaseRoute = window.location.pathname.split('?')[0].split('#')[0];
    if (cleanBaseRoute.indexOf('/desk/') === 0) {
        window.localStorage.setItem(messagesRouteKey, cleanBaseRoute);
    }

    var frameVersion = Date.now();
    var lastFrameSrc = '';
    function frameSrc() {
        var query = new URLSearchParams(window.location.search);
        var group = query.get('group');
        if (!group && frappe.route_options && frappe.route_options.group) {
            group = frappe.route_options.group;
            delete frappe.route_options.group;
        }
        var hashQuery = 'embed=1';
        if (group) {
            hashQuery = hashQuery + '&group=' + encodeURIComponent(group);
        }
        return '/assets/frontend_custom_app/frontend/index.html?_=' + frameVersion + '#/messages?' + hashQuery;
    }
    function syncFrame() {
        var nextSrc = frameSrc();
        if (nextSrc === lastFrameSrc) {
            return;
        }
        lastFrameSrc = nextSrc;
        var activeFrame = window.messagesFrameThemeSync && window.messagesFrameThemeSync.frame ? window.messagesFrameThemeSync.frame : frame;
        activeFrame.src = nextSrc;
        if (window.location.search.indexOf('group=') >= 0) {
            window.history.replaceState({}, '', window.location.pathname);
        }
    }
    syncFrame();
    publishPreviousDeskRoute();
    if (!window.messages_frame_sync_bound) {
        window.messages_frame_sync_bound = true;
        frappe.router.on('change', function(router) {
            if (router.current_route && router.current_route[0] === 'messages') {
                syncFrame();
                publishPreviousDeskRoute();
            }
        });
    }

    function fitFrame() {
        var rect = frame.getBoundingClientRect();
        if (!rect.width && !rect.height) {
            return;
        }
        var available = Math.floor(window.innerHeight - rect.top);
        frame.style.height = Math.max(available, 240) + 'px';
    }

    fitFrame();
    $(window).off('resize.messagesFrame').on('resize.messagesFrame', fitFrame);
};

frappe.pages['messages'].on_page_show = function () {
    if (window.messagesPreviousDeskRouteSync) {
        window.messagesPreviousDeskRouteSync();
    }
};