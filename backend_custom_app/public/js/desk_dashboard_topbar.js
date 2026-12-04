if (!window.backendDashboardThemeSync) {
	window.backendDashboardThemeSync = (function () {
		var state = {
			observer: null,
			media: null,
			frame: null,
			bar: null,
			button: null,
			mediaBound: false,
			visibilityBound: false
		};

		function resolveTheme() {
			var root = document.documentElement;
			var mode = String(root.getAttribute('data-theme-mode') || '').toLowerCase();
			var explicit = String(root.getAttribute('data-theme') || '').toLowerCase();
			var prefersDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
			if (mode === 'automatic' || mode === 'auto') {
				return prefersDark ? 'dark' : 'light';
			}
			if (mode === 'dark' || mode === 'light') {
				return mode;
			}
			if (explicit === 'dark' || explicit === 'light') {
				return explicit;
			}
			return prefersDark ? 'dark' : 'light';
		}

		function fadeRoot(root) {
			if (!root) {
				return;
			}
			root.classList.add('qb-theme-syncing');
			window.setTimeout(function () {
				root.classList.remove('qb-theme-syncing');
			}, 220);
		}

		function apply() {
			var themeName = resolveTheme();
			var root = document.documentElement;
			root.classList.add('qb-theme-syncing');
			if (state.bar) {
				state.bar.classList.toggle('is-dark', themeName === 'dark');
			}
			if (state.button) {
				state.button.setAttribute('aria-pressed', themeName === 'dark' ? 'true' : 'false');
			}
			var frame = state.frame;
			if (frame) {
				var frameRoot = frame.contentDocument && frame.contentDocument.documentElement;
				if (frameRoot) {
					frameRoot.setAttribute('data-theme', themeName);
					frameRoot.setAttribute('data-theme-mode', themeName);
					frameRoot.style.colorScheme = themeName;
					fadeRoot(frameRoot);
				}
				if (frame.contentWindow) {
					frame.contentWindow.postMessage({
						type: 'backend-dashboard-theme',
						theme: themeName
					}, window.location.origin);
				}
			}
			fadeRoot(root);
		}

		function observe() {
			if (!state.observer) {
				state.observer = new MutationObserver(apply);
			}
			state.observer.observe(document.documentElement, {
				attributes: true,
				attributeFilter: ['data-theme', 'data-theme-mode']
			});
			if (!state.mediaBound && window.matchMedia) {
				state.media = window.matchMedia('(prefers-color-scheme: dark)');
				state.media.addEventListener('change', apply);
				state.mediaBound = true;
			}
		}

		function disconnect() {
			if (state.observer) {
				state.observer.disconnect();
			}
		}

		if (!state.visibilityBound) {
			document.addEventListener('visibilitychange', function () {
				if (document.visibilityState === 'hidden') {
					disconnect();
				} else {
					observe();
					apply();
				}
			});
			window.addEventListener('pagehide', disconnect);
			window.addEventListener('pageshow', function () {
				observe();
				apply();
			});
			state.visibilityBound = true;
		}

		observe();

		return {
			attach: function (frame, bar, button) {
				state.frame = frame;
				state.bar = bar;
				state.button = button;
				observe();
				apply();
			},
			apply: apply,
			resolve: resolveTheme
		};
	})();
}

window.backendDashboardTopbarCreate = function (page, role) {
	var wrapper = page.wrapper && page.wrapper[0];
	var pageHead = page.page_head && page.page_head[0];
	var main = page.main && page.main[0];

	if (!wrapper || !pageHead || !main || wrapper.querySelector('.backend-dashboard-topbar')) {
		return;
	}

	var style = document.getElementById('backend-dashboard-topbar-style');
	if (!style) {
		style = document.createElement('link');
		style.id = 'backend-dashboard-topbar-style';
		style.rel = 'stylesheet';
		style.href = '/assets/backend_custom_app/css/desk_dashboard_topbar.css';
		document.head.appendChild(style);
	}

	pageHead.classList.add('backend-dashboard-page-head');
	pageHead.style.display = 'none';
	main.classList.add('backend-dashboard-main');
	wrapper.classList.add('backend-dashboard-wrapper');

	var bar = document.createElement('div');
	bar.className = 'backend-dashboard-topbar';

	var leading = document.createElement('div');
	leading.className = 'backend-dashboard-leading';

	var breadcrumb = pageHead.querySelector('.navbar-breadcrumbs');
	var homeLink = breadcrumb && breadcrumb.querySelector('a');
	if (homeLink) {
		homeLink.classList.add('backend-dashboard-home');
		homeLink.setAttribute('aria-label', 'Home');
		leading.appendChild(homeLink);
	}

	var hamburger = pageHead.querySelector('.sidebar-toggle-btn');
	if (hamburger) {
		hamburger.classList.add('backend-dashboard-hamburger');
		hamburger.setAttribute('aria-label', 'Toggle navigation');
		leading.appendChild(hamburger);
	}

	var search = document.createElement('button');
	search.type = 'button';
	search.className = 'backend-dashboard-search';
	search.setAttribute('aria-label', 'Search or type a command (Ctrl+K)');
	search.innerHTML = '<span class="backend-dashboard-search-icon">' + frappe.utils.icon('search', 'sm') + '</span><span class="backend-dashboard-search-label">Search or type a command (Ctrl+K)</span>';

	var actions = document.createElement('div');
	actions.className = 'backend-dashboard-actions';

	var theme = document.createElement('button');
	theme.type = 'button';
	theme.className = 'backend-dashboard-theme';
	theme.setAttribute('aria-label', 'Toggle theme');
	theme.innerHTML = '<span class="backend-dashboard-theme-icon">' + frappe.utils.icon('sun', 'xs') + '</span><span class="backend-dashboard-theme-knob"></span><span class="backend-dashboard-theme-icon">' + frappe.utils.icon('moon', 'xs') + '</span>';

	var avatarButton = document.createElement('button');
	avatarButton.type = 'button';
	avatarButton.className = 'backend-dashboard-avatar';
	avatarButton.setAttribute('aria-label', 'Open account menu');
	avatarButton.setAttribute('aria-haspopup', 'menu');
	avatarButton.setAttribute('aria-expanded', 'false');
	avatarButton.setAttribute('aria-controls', 'backend-dashboard-account-menu');

	var currentUserInfo = frappe.user_info ? frappe.user_info(frappe.session.user) : {};
	var fullName = currentUserInfo.fullname || frappe.session.user;
	var avatar = currentUserInfo.image;
	if (avatar) {
		avatarButton.innerHTML = '<img src="' + frappe.utils.escape_html(avatar) + '" alt="">';
	} else {
		var initials = fullName.split(/\s+/);
		var initialsText = initials.length > 1 ? initials[0].charAt(0) + initials[initials.length - 1].charAt(0) : fullName.substring(0, 2);
		avatarButton.textContent = initialsText.toUpperCase();
	}

	var menu = document.createElement('div');
	menu.id = 'backend-dashboard-account-menu';
	menu.className = 'backend-dashboard-menu';
	menu.setAttribute('role', 'menu');
	menu.setAttribute('aria-label', 'Account menu');

	var userInfo = document.createElement('div');
	userInfo.className = 'backend-dashboard-user-info';
	var userName = fullName;
	var userEmail = frappe.session.user_email || frappe.session.user;
	var nameEl = document.createElement('strong');
	nameEl.className = 'backend-dashboard-user-name';
	nameEl.textContent = frappe.utils.escape_html(userName);
	var emailEl = document.createElement('span');
	emailEl.className = 'backend-dashboard-user-email';
	emailEl.textContent = frappe.utils.escape_html(userEmail);
	var roleEl = document.createElement('span');
	roleEl.className = 'backend-dashboard-user-role';
	roleEl.textContent = frappe.utils.escape_html(role);
	userInfo.appendChild(nameEl);
	userInfo.appendChild(emailEl);
	userInfo.appendChild(roleEl);
	menu.appendChild(userInfo);

	function closeMenu() {
		menu.classList.remove('is-open');
		avatarButton.setAttribute('aria-expanded', 'false');
		document.removeEventListener('pointerdown', onDocumentPointerDown, true);
		document.removeEventListener('keydown', onDocumentKeyDown, true);
		window.removeEventListener('blur', closeMenu);
		if (iframeWindow) {
			iframeWindow.removeEventListener('mousedown', closeMenu, true);
		}
		if (iframe) {
			iframe.removeEventListener('load', bindIframe);
		}
		if (frappe.router && frappe.router.jq) {
			frappe.router.jq.off('change.backendDashboardTopbar', onRouterChange);
		}
	}

	function onRouterChange() {
		closeMenu();
	}

	function onDocumentPointerDown(event) {
		if (!menu.contains(event.target) && !avatarButton.contains(event.target)) {
			closeMenu();
		}
	}

	function onDocumentKeyDown(event) {
		if (event.key === 'Escape') {
			closeMenu();
			avatarButton.focus();
		} else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
			closeMenu();
		} else if ((event.key === 'ArrowDown' || event.key === 'ArrowUp') && menu.classList.contains('is-open')) {
			var items = menu.querySelectorAll('[role="menuitem"]');
			var currentIndex = -1;
			for (var i = 0; i < items.length; i++) {
				if (items[i] === document.activeElement) {
					currentIndex = i;
					break;
				}
			}
			if (items.length) {
				event.preventDefault();
				var nextIndex = event.key === 'ArrowDown' ? currentIndex + 1 : currentIndex - 1;
				if (nextIndex < 0) {
					nextIndex = items.length - 1;
				} else if (nextIndex >= items.length) {
					nextIndex = 0;
				}
				items[nextIndex].focus();
			}
		}
	}

	function bindIframe() {
		if (iframeWindow) {
			iframeWindow.removeEventListener('mousedown', closeMenu, true);
		}
		iframeWindow = iframe.contentWindow;
		if (iframeWindow) {
			iframeWindow.addEventListener('mousedown', closeMenu, true);
		}
	}

	var iframe = main.querySelector('iframe');
	var iframeWindow = null;

	function addMenuItem(label, action) {
		var item = document.createElement('button');
		item.type = 'button';
		item.className = 'backend-dashboard-menu-item';
		item.setAttribute('role', 'menuitem');
		item.textContent = label;
		item.addEventListener('click', function () {
			closeMenu();
			action();
		});
		menu.appendChild(item);
	}

	function toggleTheme() {
		if (!frappe.ui || !frappe.ui.ThemeSwitcher) {
			return;
		}
		var currentTheme = window.backendDashboardThemeSync
			? window.backendDashboardThemeSync.resolve()
			: document.documentElement.getAttribute('data-theme') || 'light';
		var nextTheme = currentTheme === 'dark' ? 'light' : 'dark';
		if (!frappe.theme_switcher) {
			frappe.theme_switcher = new frappe.ui.ThemeSwitcher();
		}
		frappe.theme_switcher.toggle_theme(nextTheme);
	}

	addMenuItem('Edit Profile', function () {
		if (frappe.ui && frappe.ui.toolbar && frappe.ui.toolbar.route_to_user) {
			frappe.ui.toolbar.route_to_user();
		}
	});
	addMenuItem('Toggle Theme', function () {
		toggleTheme();
	});
	addMenuItem('About', function () {
		if (frappe.ui && frappe.ui.toolbar && frappe.ui.toolbar.show_about) {
			frappe.ui.toolbar.show_about();
		}
	});
	addMenuItem('Frappe Support', function () {
		window.open('https://support.frappe.io/help', '_blank');
	});
	addMenuItem('Reset Desktop Layout', function () {
		frappe.xcall('frappe.desk.doctype.desktop_layout.desktop_layout.delete_layout').then(function () {
			if (frappe.ui && frappe.ui.toolbar && frappe.ui.toolbar.clear_cache) {
				frappe.ui.toolbar.clear_cache();
			}
		}, function () {
			frappe.msgprint(__('Unable to reset the desktop layout.'));
		});
	});
	addMenuItem('Logout', function () {
		frappe.app.logout();
	});

	theme.addEventListener('click', function () {
		toggleTheme();
	});

	avatarButton.addEventListener('click', function () {
		if (menu.classList.contains('is-open')) {
			closeMenu();
			return;
		}
		menu.classList.add('is-open');
		avatarButton.setAttribute('aria-expanded', 'true');
		document.addEventListener('pointerdown', onDocumentPointerDown, true);
		document.addEventListener('keydown', onDocumentKeyDown, true);
		window.addEventListener('blur', closeMenu);
		if (iframe) {
			iframe.addEventListener('load', bindIframe);
			bindIframe();
		}
		if (frappe.router && frappe.router.init) {
			if (!frappe.router.jq) {
				frappe.router.init();
			}
			if (frappe.router.jq) {
				frappe.router.jq.on('change.backendDashboardTopbar', onRouterChange);
			}
		}
	});

	search.addEventListener('click', function () {
		closeMenu();
		if (frappe.search && frappe.search.open_awesomebar_from_global_search_shortcut) {
			frappe.search.open_awesomebar_from_global_search_shortcut();
		} else {
			var searchButton = document.querySelector('#navbar-modal-search');
			if (searchButton) {
				searchButton.click();
			}
		}
	});

	actions.appendChild(theme);
	actions.appendChild(avatarButton);
	bar.appendChild(leading);
	bar.appendChild(search);
	bar.appendChild(actions);
	bar.appendChild(menu);
	main.insertBefore(bar, main.firstChild);

	window.backendDashboardThemeSync.attach(iframe, bar, theme);
};
