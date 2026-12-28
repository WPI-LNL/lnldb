/* Site-wide behavior shared by every page. Each part has a heading below: color mode, chart colors, the helpers page scripts share, printing, tabs kept
   across reloads, the find box, search's drop-down, the Columns menu, menus of tick boxes, Markdown boxes, Cancel
   beside Save, phone numbers, pickers, dates and times, the confirmation dialog, a form sent once, forms in parts, a
   form sent back, an email's preview, a row of tabs that scrolls sideways, a document just made, a tag's note and names
   for a screen reader. "On load" starts them, with tooltips and popovers. After it, a menu that loads the page again
   as soon as it is picked from. */
(function () {
    'use strict';

    /* ---- Color mode ----------------------------------------------------
       The choice is 'light', 'dark' or 'auto' (follow the device), kept in
       localStorage. The <head> sets data-bs-theme before paint; this keeps the
       switch in the navbar in step and follows the device while on 'auto'. */
    var STORE = 'lnl-theme';
    var media = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

    function savedChoice() {
        var v = null;
        try { v = localStorage.getItem(STORE); } catch (e) {}
        return v === 'light' || v === 'dark' ? v : 'auto';
    }

    function applied(choice) {
        if (choice === 'auto') { return media && media.matches ? 'dark' : 'light'; }
        return choice;
    }

    function showChoice(choice) {
        document.documentElement.setAttribute('data-bs-theme', applied(choice));
        document.querySelectorAll('[data-lnl-theme]').forEach(function (el) {
            var on = el.getAttribute('data-lnl-theme') === choice;
            el.classList.toggle('active', on);
            el.setAttribute('aria-pressed', on ? 'true' : 'false');
        });
        document.querySelectorAll('[data-lnl-theme-icon]').forEach(function (el) {
            el.className = 'bi ' + ({light: 'bi-sun', dark: 'bi-moon-stars', auto: 'bi-circle-half'})[choice];
        });
        document.dispatchEvent(new CustomEvent('lnl:theme', {detail: {theme: applied(choice)}}));
    }

    window.lnlTheme = function () { return document.documentElement.getAttribute('data-bs-theme'); };

    document.addEventListener('click', function (e) {
        var el = e.target.closest('[data-lnl-theme]');
        if (!el) { return; }
        e.preventDefault();
        var choice = el.getAttribute('data-lnl-theme');
        try {
            if (choice === 'auto') { localStorage.removeItem(STORE); } else { localStorage.setItem(STORE, choice); }
        } catch (err) {}
        showChoice(choice);
    });
    if (media && media.addEventListener) {
        media.addEventListener('change', function () { if (savedChoice() === 'auto') { showChoice('auto'); } });
    }

    /* ---- Charts ------------------------------------------------------------
       Chart.js draws on a canvas, so it can't follow CSS: give it the mode's
       text and grid colors, and redraw every chart when the mode changes.
       Only the pages with charts load Chart.js. */
    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }
    window.lnlCssVar = cssVar;

    /* ---- Helpers the page scripts share ------------------------------------
       Set as soon as this file runs, so a deferred page script after it can use them at once. A script that runs
       before it (a form's media, drawn without defer) reads them only once the page is loaded. */

    /* A figure as the site writes it: $0 for nothing, and parentheses below zero. cents: the amount is in cents.
       whole: no cents shown. locale: toLocaleString's, the browser's when left out. */
    window.lnlMoney = function (amount, options) {
        var opts = options || {};
        var n = Number(amount) / (opts.cents ? 100 : 1);
        if (!n) { return '$0'; }
        var body = '$' + Math.abs(n).toLocaleString(opts.locale, opts.whole ? {maximumFractionDigits: 0}
            : {minimumFractionDigits: 2, maximumFractionDigits: 2});
        return n < 0 ? '(' + body + ')' : body;
    };

    /* What is typed in an amount box, in whole cents and without its sign, or 0 when it isn't a number. Integer
       cents, so 0.1 + 0.2 adds up. */
    window.lnlCents = function (value) {
        var n = parseFloat(value);
        return isNaN(n) ? 0 : Math.abs(Math.round(n * 100));
    };

    /* The time of day, as "3:05 PM". */
    window.lnlClockTime = function (when) {
        return new Date(when).toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit'});
    };

    /* The page's form token, for a request sent from a script. */
    window.lnlCsrf = csrfToken;

    /* A shift-click on a tick box in a list ticks or clears every box from the one clicked before to this one, as a
       spreadsheet does. Gives back the box to remember as the one clicked before. */
    window.lnlShiftRange = function (boxes, last, box, shift) {
        if (shift && last && last !== box) {
            var list = Array.prototype.slice.call(boxes);
            var start = list.indexOf(last);
            var end = list.indexOf(box);
            list.slice(Math.min(start, end), Math.max(start, end) + 1).forEach(function (each) {
                each.checked = box.checked;
            });
        }
        return box;
    };

    window.lnlThemeCharts = function () {
        if (!window.Chart) { return; }
        Chart.defaults.global.animation.duration = 0;  // drawn at once: bars that grow for a second make a page feel slow
        var text = cssVar('--bs-secondary-color');
        var grid = cssVar('--bs-border-color-translucent');
        var zero = cssVar('--lnl-border-strong');
        Chart.defaults.global.defaultFontColor = text;
        Chart.defaults.global.defaultFontFamily = getComputedStyle(document.body).fontFamily;
        if (Chart.defaults.scale && Chart.defaults.scale.gridLines) {
            Chart.defaults.scale.gridLines.color = grid;
            Chart.defaults.scale.gridLines.zeroLineColor = zero;
        }
        Chart.helpers.each(Chart.instances, function (chart) {
            var opts = chart.options;
            if (opts.legend && opts.legend.labels) { opts.legend.labels.fontColor = text; }
            if (opts.scales) {
                (opts.scales.xAxes || []).concat(opts.scales.yAxes || []).forEach(function (axis) {
                    if (axis.ticks) { axis.ticks.fontColor = text; }
                    /* Or the lines drawn for a dark page stay white on a light one. */
                    if (axis.gridLines) { axis.gridLines.color = grid; axis.gridLines.zeroLineColor = zero; }
                });
            }
            chart.update();
        });
    };
    document.addEventListener('lnl:theme', function () { window.lnlThemeCharts(); });

    /* ---- Printing ------------------------------------------------------------
       Pages print in their colors (local_styles.css), so a page open in dark mode
       is switched to light for the print and back afterwards: paper is white.
       Charts are redrawn at once, as the print is taken before an animation runs. */
    var printedDark = false;
    function setPrintTheme(theme) {
        document.documentElement.setAttribute('data-bs-theme', theme);
        document.dispatchEvent(new CustomEvent('lnl:theme', {detail: {theme: theme}}));
        if (window.Chart) { Chart.helpers.each(Chart.instances, function (chart) { chart.update(0); }); }
    }
    window.addEventListener('beforeprint', function () {
        if (window.lnlTheme() !== 'dark') { return; }
        printedDark = true;
        setPrintTheme('light');
    });
    window.addEventListener('afterprint', function () {
        if (printedDark) { printedDark = false; setPrintTheme('dark'); }
    });

    /* ---- Tabs kept across reloads and the back button -------------------- */
    var TABS = '[data-bs-toggle="tab"]';

    function tabTarget(el) { return el.getAttribute('data-bs-target') || el.getAttribute('href'); }

    function showTabFromHash() {
        if (!window.location.hash || window.location.hash.length < 2) { return; }
        document.querySelectorAll(TABS).forEach(function (el) {
            if (tabTarget(el) === window.location.hash) { bootstrap.Tab.getOrCreateInstance(el).show(); }
        });
    }

    var firstTabs = [];  // open when the page came, before its address said otherwise

    document.addEventListener('shown.bs.tab', function (e) {
        var target = tabTarget(e.target);
        if (!window.location.hash && firstTabs.indexOf(e.target) !== -1) { return; }  // Back opened it
        if (target && target.charAt(0) === '#' && window.location.hash !== target) {
            history.pushState(null, '', target);
        }
    });
    window.addEventListener('popstate', function () {
        if (window.location.hash) { showTabFromHash(); return; }
        firstTabs.forEach(function (el) { bootstrap.Tab.getOrCreateInstance(el).show(); });
    });

    /* ---- Find in a list ------------------------------------------------------
       <input data-lnl-find="#some-table"> hides the table's body rows that don't
       contain what was typed, says how many are left in the element named by
       data-lnl-find-count, and shows the one named by data-lnl-find-none while
       none is. Without JavaScript the box does nothing and every row stays on
       screen, so nothing is ever out of reach. */
    function findIn(input) {
        var table = document.querySelector(input.getAttribute('data-lnl-find'));
        if (!table) { return; }
        var words = input.value.toLowerCase().split(/\s+/).filter(Boolean);
        var rows = table.querySelectorAll('tbody tr'), shown = 0;
        rows.forEach(function (row) {
            var text = row.textContent.toLowerCase();
            var hit = words.every(function (w) { return text.indexOf(w) !== -1; });
            row.hidden = !hit;
            if (hit) { shown += 1; }
        });
        var count = document.querySelector(input.getAttribute('data-lnl-find-count'));
        if (count) {
            count.textContent = words.length ? shown + ' of ' + rows.length : rows.length;
        }
        var none = document.querySelector(input.getAttribute('data-lnl-find-none'));
        if (none) { none.hidden = shown !== 0; }
        return shown + ' of ' + rows.length;
    }
    // Read aloud, as the rows that go are only seen to go. One place for every box, made the first time it is needed.
    var findSaid = null;
    document.addEventListener('input', function (e) {
        if (!e.target.matches || !e.target.matches('[data-lnl-find]')) { return; }
        var left = findIn(e.target);
        if (!findSaid) {
            findSaid = document.createElement('div');
            findSaid.className = 'visually-hidden';
            findSaid.setAttribute('role', 'status');
            document.body.appendChild(findSaid);
        }
        findSaid.textContent = left || '';
    });

    /* ---- Search box in the top bar ----------------------------------------------
       While you type, a drop-down offers pages to go to and the best records of
       every kind (data.views.search_quick). Up and down move through it, Enter
       opens the highlighted one (or, with none highlighted, the full results),
       Escape closes it. "/" or Ctrl+K puts you in the box from anywhere. Without
       JavaScript the box is a plain form that opens the results page. */
    /* A record's icon comes with it, from its kind in data/search.py. */
    var PAGE_ICON = 'arrow-return-right';

    function quickSearch(form) {
        var input = form.querySelector('input[name=q]');
        var list = form.querySelector('.lnl-quick');
        var endpoint = form.getAttribute('data-lnl-quick');
        if (!input || !list || !endpoint) { return; }
        var timer = null, slow = null, pending = null, lastQuery = null, active = -1;

        function items() { return list.querySelectorAll('.lnl-quick-item'); }

        function setActive(i) {
            var all = items();
            if (!all.length) { return; }
            active = (i + all.length) % all.length;
            all.forEach(function (el, n) {
                el.classList.toggle('is-active', n === active);
                el.setAttribute('aria-selected', n === active ? 'true' : 'false');
            });
            input.setAttribute('aria-activedescendant', all[active].id);
            all[active].scrollIntoView({block: 'nearest'});
        }

        function open(show) {
            // The list hangs from the always-dark top bar but belongs to the page:
            // draw it in the page's color mode.
            list.setAttribute('data-bs-theme', document.documentElement.getAttribute('data-bs-theme') || 'light');
            list.hidden = !show;
            input.setAttribute('aria-expanded', show ? 'true' : 'false');
            if (!show) { active = -1; input.removeAttribute('aria-activedescendant'); }
        }

        // Closed on purpose: an answer still on its way must not open it again.
        function shut() {
            clearTimeout(timer);
            clearTimeout(slow);
            if (pending) { pending.abort(); pending = null; }
            open(false);
        }

        function el(tag, cls, text) {
            var e = document.createElement(tag);
            if (cls) { e.className = cls; }
            if (text) { e.textContent = text; }
            return e;
        }

        function item(n, url, icon, label, meta) {
            var a = el('a', 'lnl-quick-item');
            a.href = url;
            a.id = 'lnl-quick-' + n;
            a.setAttribute('role', 'option');
            a.setAttribute('aria-selected', 'false');
            var i = el('i', 'bi bi-' + icon);
            i.setAttribute('aria-hidden', 'true');
            a.appendChild(i);
            a.appendChild(el('span', 'lnl-quick-label', label));
            if (meta) { a.appendChild(el('span', 'lnl-quick-meta', meta)); }
            return a;
        }

        /* A listbox may hold only options, so a heading is for the eye: each option's own words say where it leads. */
        function head(text) {
            var h = el('div', 'lnl-quick-head', text);
            h.setAttribute('role', 'presentation');
            h.setAttribute('aria-hidden', 'true');
            return h;
        }

        // A line that says something and leads nowhere.
        function told(text) {
            var none = el('div', 'lnl-quick-none', text);
            none.setAttribute('role', 'option');
            none.setAttribute('aria-disabled', 'true');
            return none;
        }

        function allResults(n, q, url) {
            var all = item(n, url, 'search', 'See all results for “' + q + '”', '');
            all.classList.add('lnl-quick-all');
            return all;
        }

        function draw(data) {
            list.textContent = '';
            active = -1;
            var n = 0;
            if (data.pages.length) {
                list.appendChild(head('Go to'));
                data.pages.forEach(function (p) {
                    list.appendChild(item(n++, p.url, PAGE_ICON, p.label, p.where));
                });
            }
            if (data.records.length) {
                list.appendChild(head('Found'));
                data.records.forEach(function (r) {
                    var meta = (r.close ? 'close match · ' : '') + r.meta;
                    list.appendChild(item(n++, r.url, r.icon || 'dot', r.label, meta));
                });
            }
            if (!n) { list.appendChild(told('Nothing matches yet.')); }
            list.appendChild(allResults(n, data.q, data.all_url));
            open(true);
        }

        function fetchNow() {
            var q = input.value.trim();
            clearTimeout(slow);
            if (pending) { pending.abort(); pending = null; }
            if (q.length < 2) { open(false); lastQuery = null; return; }
            if (q === lastQuery) { open(true); return; }
            // On slow wifi, say it is looking. What the last letters found stays until this answers.
            slow = setTimeout(function () {
                if (!list.hidden) { return; }
                list.textContent = '';
                list.appendChild(told('Searching…'));
                lastQuery = null;
                open(true);
            }, 300);
            pending = window.AbortController ? new AbortController() : null;
            fetch(endpoint + '?q=' + encodeURIComponent(q), {
                credentials: 'same-origin', headers: {'Accept': 'application/json'},
                signal: pending ? pending.signal : undefined
            }).then(function (r) {
                if (!r.ok) { throw new Error('No answer (' + r.status + ')'); }
                return r.json();
            }).then(function (data) {
                if (input.value.trim() !== data.q) { return; }
                clearTimeout(slow);
                lastQuery = data.q;
                draw(data);
            }).catch(function (error) {
                if (error.name === 'AbortError' || input.value.trim() !== q) { return; }  // a later letter asked again
                clearTimeout(slow);
                list.textContent = '';
                list.appendChild(allResults(0, q, form.action + '?q=' + encodeURIComponent(q)));
                lastQuery = null;
                open(true);
            });
        }

        input.addEventListener('input', function () {
            clearTimeout(timer);
            timer = setTimeout(fetchNow, 150);
        });
        input.addEventListener('focus', function () { if (input.value.trim().length >= 2) { fetchNow(); } });
        input.addEventListener('keydown', function (e) {
            if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
                if (list.hidden) { fetchNow(); return; }
                e.preventDefault();
                // Up from the box itself, where nothing is marked yet (-1), goes to the last line.
                setActive(e.key === 'ArrowDown' ? active + 1 : Math.max(active, 0) - 1);
            } else if (e.key === 'Enter' && !list.hidden && active >= 0) {
                e.preventDefault();
                window.location.href = items()[active].href;
            } else if (e.key === 'Escape') {
                // The first Escape closes the list and keeps what you typed (a search
                // box would otherwise clear itself); the next one leaves the box.
                if (!list.hidden) { e.preventDefault(); } else { input.blur(); }
                shut();
            }
        });
        document.addEventListener('click', function (e) { if (!form.contains(e.target)) { shut(); } });
    }

    function typing(target) {
        return target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
    }
    document.addEventListener('keydown', function (e) {
        var box = document.querySelector('.lnl-search input[name=q]') || document.getElementById('search-q');
        // A browser filling in a form sends a keydown with no key.
        if (!box || !e.key) { return; }
        if ((e.key === '/' && !typing(e.target) && !e.ctrlKey && !e.metaKey && !e.altKey) ||
                (e.key.toLowerCase() === 'k' && (e.ctrlKey || e.metaKey))) {
            e.preventDefault();
            // On a narrow screen the box sits inside the folded menu: open it first.
            var menu = box.closest('.navbar-collapse');
            if (menu && !menu.classList.contains('show') && box.offsetParent === null && window.bootstrap) {
                bootstrap.Collapse.getOrCreateInstance(menu).show();
                setTimeout(function () { box.focus(); box.select(); }, 220);  // once it has unfolded (.collapsing)
            } else {
                box.focus();
                box.select();
            }
        }
    });

    /* ---- Columns menu -------------------------------------------------------------
       <div data-lnl-columns="#table" data-lnl-columns-key="..." data-lnl-columns-hidden="a,b">
       lists the table's columns (th[data-col]) as checkboxes. What you untick is
       hidden by a style rule and remembered in this browser under the key, so each
       list keeps its own choice; columns named in data-lnl-columns-hidden start
       hidden until you choose otherwise. Without JavaScript every column shows.
       A heading that holds more than its name (a sort arrow) gives the name in
       data-col-name, and each line of the menu carries its column in
       data-lnl-column, so a page can leave one out. partials/_columns_early.html,
       put after the menu, hides the columns before the table is drawn and leaves
       its style on the box for this to go on with. */
    function columnsMenu(box) {
        var table = document.querySelector(box.getAttribute('data-lnl-columns'));
        var menu = box.querySelector('.lnl-columns-menu');
        if (!table || !menu || !table.id) { return; }
        var key = 'lnl-cols:' + box.getAttribute('data-lnl-columns-key');
        var heads = Array.prototype.slice.call(table.querySelectorAll('thead th[data-col]'));
        if (heads.length < 2) {
            if (box.lnlColumnsStyle) { box.lnlColumnsStyle.textContent = ''; }  // no menu to bring a column back with
            return;
        }
        var usual = (box.getAttribute('data-lnl-columns-hidden') || '').split(',').filter(Boolean);
        var hidden;
        try { hidden = JSON.parse(localStorage.getItem(key)); } catch (e) { hidden = null; }
        if (!Array.isArray(hidden)) { hidden = usual; }
        var style = box.lnlColumnsStyle || document.head.appendChild(document.createElement('style'));

        function apply() {
            var rules = hidden.map(function (c) {
                return '#' + table.id + ' [data-col="' + c.replace(/["\\]/g, '') + '"] { display: none; }';
            }).join('\n');
            if (style.textContent !== rules) { style.textContent = rules; }  // the same again would lay the table out again
        }

        heads.forEach(function (th) {
            var col = th.getAttribute('data-col');
            var label = document.createElement('label');
            label.className = 'dropdown-item lnl-columns-item';
            label.setAttribute('data-lnl-column', col);
            var check = document.createElement('input');
            check.type = 'checkbox';
            check.className = 'form-check-input me-2';
            check.checked = hidden.indexOf(col) === -1;
            // The event name is what each row is; it cannot be hidden.
            check.disabled = col === 'event_name';
            check.addEventListener('change', function () {
                hidden = hidden.filter(function (c) { return c !== col; });
                if (!check.checked) { hidden.push(col); }
                try { localStorage.setItem(key, JSON.stringify(hidden)); } catch (e) {}
                apply();
            });
            label.appendChild(check);
            label.appendChild(document.createTextNode(
                th.getAttribute('data-col-name') || th.textContent.replace(/\s+/g, ' ').trim()));
            menu.appendChild(label);
        });
        var reset = document.createElement('button');
        reset.type = 'button';
        reset.className = 'dropdown-item lnl-columns-reset';
        reset.textContent = 'Show the usual columns';
        reset.addEventListener('click', function () {
            try { localStorage.removeItem(key); } catch (e) {}
            hidden = usual;
            menu.querySelectorAll('input').forEach(function (c, n) {
                c.checked = hidden.indexOf(heads[n].getAttribute('data-col')) === -1;
            });
            apply();
        });
        var hr = document.createElement('hr');
        hr.className = 'dropdown-divider';
        menu.appendChild(hr);
        menu.appendChild(reset);
        apply();
        box.hidden = false;
    }

    /* ---- Menus of tick boxes ------------------------------------------------------
       The up and down arrows move through the site's other menus, but Bootstrap
       can't put the focus on a line that is a label. So in a menu that holds tick
       boxes (Columns, a table cell's choices, a calendar's Show) they go from box
       to box here, before Bootstrap hears of them. */
    document.addEventListener('keydown', function (e) {
        if ((e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || !e.target.closest) { return; }
        var around = e.target.closest('.dropdown');
        var menu = around && around.querySelector('.dropdown-menu.show');
        if (!menu || !menu.querySelector('input[type="checkbox"]')) { return; }
        var stops = Array.prototype.filter.call(menu.querySelectorAll('input, button, a[href]'), function (el) {
            return !el.disabled && el.getClientRects().length;
        });
        var at = stops.indexOf(document.activeElement);
        var next = e.key === 'ArrowDown' ? at + 1 : (at < 0 ? stops.length : at) - 1;
        e.preventDefault();
        e.stopImmediatePropagation();
        if (stops.length) { stops[(next + stops.length) % stops.length].focus(); }
    }, true);

    /* ---- Markdown boxes (EasyMDE) -----------------------------------------------
       #1034. An editor drawn inside a hidden tab measures itself at nothing and
       shows blank until clicked: redraw the editors of a tab when it is shown.
       And a formset row added on the page arrives with a plain textarea, because
       easymde.init.js only looks once, on load: build its editor. */
    function refreshEditors(root) {
        if (!root || !root.querySelectorAll) { return; }
        root.querySelectorAll('.CodeMirror').forEach(function (el) {
            if (el.CodeMirror) { el.CodeMirror.refresh(); }
        });
    }
    document.addEventListener('shown.bs.tab', function (e) {
        refreshEditors(document.querySelector(tabTarget(e.target)));
    });
    document.addEventListener('shown.bs.collapse', function (e) { refreshEditors(e.target); });

    /* The editor's own Tab key types a tab, so someone on a keyboard could get in and never out to Save: here Tab goes
       to the next box, as everywhere else. The editor also takes the name, help and error of the box it stands for,
       and a phone's spelling corrections and capitals. */
    function openEditor(area) {
        if (!area.EasyMDE) { return; }
        var cm = area.EasyMDE.codemirror, label = area.labels && area.labels[0];
        cm.setOption('extraKeys', Object.assign({}, cm.getOption('extraKeys'), {Tab: false, 'Shift-Tab': false}));
        cm.setOption('screenReaderLabel', label ? label.textContent.replace('*', '').trim() : area.getAttribute('aria-label') || 'Text');
        // CodeMirror turns a phone keyboard's corrections and capitals off, as for code; these boxes are sentences.
        cm.getInputField().setAttribute('autocorrect', 'on');
        cm.getInputField().setAttribute('autocapitalize', 'sentences');
        ['aria-describedby', 'aria-invalid'].forEach(function (name) {
            if (area.hasAttribute(name)) { cm.getInputField().setAttribute(name, area.getAttribute(name)); }
        });
        // Why a picture wasn't uploaded, said under the box like any other error. EasyMDE would open the browser's popup.
        area.EasyMDE.options.errorCallback = function (words) {
            var box = cm.getWrapperElement().closest('.EasyMDEContainer'), said = box.querySelector('.invalid-feedback');
            if (!said) {
                said = document.createElement('div');
                said.className = 'invalid-feedback d-block';
                said.setAttribute('role', 'alert');
                box.appendChild(said);
            }
            said.textContent = words;
        };
        cm.on('change', function () {  // what they do next answers it
            var said = cm.getWrapperElement().closest('.EasyMDEContainer').querySelector('.invalid-feedback');
            if (said) { said.remove(); }
        });
    }
    /* For LNL members (base.html marks the page), the picture button, dragging and pasting upload a picture
       (data.views.picture_upload) before easymde.init.js reads the options. A formset row added later has none. */
    var pictureUpload = document.body.dataset.pictureUpload;
    if (pictureUpload) {
        document.querySelectorAll('textarea.easymde-box').forEach(function (area) {
            var options;
            try { options = JSON.parse(area.getAttribute('data-easymde-options') || '{}'); } catch (err) { return; }
            Object.assign(options, {
                uploadImage: true, imageUploadEndpoint: pictureUpload, imagePathAbsolute: true,
                imageMaxSize: 10 * 1024 * 1024, imageAccept: 'image/png, image/jpeg, image/webp, image/gif',
                imageCSRFToken: csrfToken(),
                // The picture button asks for an address; this one uploads a file instead
                hideIcons: (options.hideIcons || []).concat('image'),
                showIcons: (options.showIcons || []).concat('upload-image')
            });
            area.setAttribute('data-easymde-options', JSON.stringify(options));
        });
    }

    // easymde.init.js builds the page's editors when jQuery says the page is ready, so this gets in line behind it.
    document.addEventListener('DOMContentLoaded', function () {
        window.jQuery(function () { document.querySelectorAll('textarea.easymde-box').forEach(openEditor); });
    });

    // Rows are added by formset_rows.js, which says so with formset:row-added.
    document.addEventListener('formset:row-added', function (e) {
        if (typeof window.EasyMDE === 'undefined') { return; }
        e.detail.row.querySelectorAll('textarea.easymde-box').forEach(function (area) {
            var options;
            try { options = JSON.parse(area.getAttribute('data-easymde-options') || '{}'); } catch (err) { options = {}; }
            options.element = area;
            area.EasyMDE = new window.EasyMDE(options);
            openEditor(area);
        });
    });

    /* An editor hides its textarea and copies the text into it only once the form
       is submitted, after the browser has checked the form. A required box would
       look empty to that check, and the browser can't point at a hidden box, so
       Save would do nothing at all. Leave the check to the server, which says
       what is missing on the page it sends back. */
    document.addEventListener('click', function (e) {
        var button = e.target.closest && e.target.closest('[type="submit"]');
        var form = button && button.form;
        if (!form) { return; }
        form.querySelectorAll('textarea.easymde-box[required]').forEach(function (area) {
            area.removeAttribute('required');
        });
    }, true);

    /* ---- Cancel beside Save -----------------------------------------------------
       A form page's Cancel link (partials/_form_cancel.html) is drawn after the
       form; put it next to the form's last submit button, where people look for
       a way out. Left where it is if there is no such button. */
    function placeCancel(link) {
        var form = link.closest('form');
        if (!form) {
            var prev = link.previousElementSibling;
            while (prev && prev.tagName !== 'FORM') {
                var inner = prev.querySelector && prev.querySelector('form');
                if (inner) { prev = inner; break; }
                prev = prev.previousElementSibling;
            }
            form = prev;
        }
        if (!form) { return; }
        // Beside the last way to save: a red Delete or Remove, or one that posts elsewhere, stays after Cancel. A form
        // that only declines or deletes has nothing but the red one, so Cancel goes beside that.
        var all = Array.from(form.querySelectorAll('button[type=submit], input[type=submit]'));
        var buttons = all.filter(function (b) {
            return !b.hasAttribute('formaction') && !b.matches('.text-danger, .btn-danger, .btn-outline-danger');
        });
        var last = buttons[buttons.length - 1] || all[all.length - 1];
        if (last && last !== link.previousElementSibling) {
            last.insertAdjacentElement('afterend', link);
        }
    }

    /* ---- Phone numbers ----------------------------------------------------------
       A US number typed into a [data-lnl-phone] box is tidied to "(508) 555-0100"
       when the person leaves the box. Anything else (an extension, a number from
       abroad, "n/a") stays as typed, and opening a form never changes what it holds.
       The server does the same when it saves (data/phones.py). */
    function tidyPhone(text) {
        var plain = /^\s*(\+\s*1)?[\d\s().-]+$/.test(text);
        var us = /^\s*(?:\+\s*1|1(?=\D))?\D*([2-9]\d\d)\D*([2-9]\d\d)\D*(\d{4})\D*$/.exec(text);
        return plain && us ? '(' + us[1] + ') ' + us[2] + '-' + us[3] : text;
    }

    document.addEventListener('change', function (e) {
        if (e.target.matches && e.target.matches('[data-lnl-phone]')) { e.target.value = tidyPhone(e.target.value); }
    });

    /* ---- Pickers ----------------------------------------------------------------
       django-ajax-selects' boxes (site_tmpl/ajax_select/): a one-value picker
       shows its chosen name in the box, a several-value one each name as a chip
       above it. ajax_select.js gives each name a jQuery UI trash can, a span no
       keyboard reaches; this makes it an × a keyboard can press and a screen
       reader names. The library adds names at load, on a pick, on a form's reset
       and from finance's suggestions, so every list of names is watched rather
       than each of those. */
    function dressPicker(deck) {
        var picker = deck.closest('.lnl-picker');
        if (!picker) { return; }
        deck.querySelectorAll('.ui-icon-trash').forEach(function (remove) {
            var item = remove.parentElement;
            // The name in a box of its own, without the space the lookups put before it, so it lines up with typing.
            var name = document.createElement('span');
            name.className = 'lnl-picker-name';
            Array.from(item.childNodes).forEach(function (node) { if (node !== remove) { name.appendChild(node); } });
            var walk = document.createTreeWalker(name, NodeFilter.SHOW_TEXT), text;
            while ((text = walk.nextNode())) {
                text.nodeValue = text.nodeValue.replace(/^\s+/, '');
                if (text.nodeValue) { break; }
            }
            item.appendChild(name);
            remove.className = 'lnl-picker-remove bi bi-x-lg';
            remove.textContent = '';
            remove.setAttribute('role', 'button');
            remove.setAttribute('tabindex', '0');
            remove.setAttribute('aria-label', 'Remove ' + item.textContent.replace(/\s+/g, ' ').trim());
            remove.title = 'Remove';
            item.appendChild(remove);  // the × after the name
        });
        var box = picker.querySelector('input[type=text]');
        if (box && picker.classList.contains('lnl-picker-many') && /^(Type to add one or more|Add another)$/.test(box.placeholder)) {
            box.placeholder = deck.children.length ? 'Add another' : 'Type to add one or more';
        }
    }

    var pickerWatch = new MutationObserver(function (changes) {
        changes.forEach(function (change) {
            var deck = change.target.closest && change.target.closest('.results_on_deck');
            if (deck) { dressPicker(deck); }
        });
    });

    document.addEventListener('keydown', function (e) {
        if ((e.key === 'Enter' || e.key === ' ') && e.target.matches && e.target.matches('.lnl-picker-remove')) {
            e.preventDefault();
            e.target.click();
        }
    });
    // A removed name takes its × with it, so its box takes the focus, shown again on a one-value picker.
    document.addEventListener('click', function (e) {
        var remove = e.target.closest && e.target.closest('.lnl-picker-remove');
        var picker = remove && remove.closest('.lnl-picker');
        var box = picker && picker.querySelector('input[type=text]');
        if (box) { setTimeout(function () { box.focus(); }, 0); }
    }, true);
    // A one-value box hides once a name is picked in it, so the focus goes to the name's ×.
    if (window.jQuery) {
        window.jQuery(document).on('added', '.lnl-picker-one .results_on_deck', function () {
            var box = this.parentElement.querySelector('input[type=text]');
            dressPicker(this);
            var remove = this.querySelector('.lnl-picker-remove');
            if (remove && document.activeElement === box) { remove.focus(); }
        });
        // Picking a name that is already there leaves what was typed in the box, which would refuse the form.
        window.jQuery(document).on('autocompleteselect', '.lnl-picker-many input[type=text]', function () { this.value = ''; });
        // A name sent back unpicked: its list opens again when its box is pressed.
        window.jQuery(document).on('focus', '.lnl-picker input[type=text][aria-invalid=true]', function () {
            if (this.value) { window.jQuery(this).autocomplete('search'); }
        });
    }

    /* ---- Dates and times ----------------------------------------------------------
       Every date and time box opens flatpickr's calendar or clock, in the site's
       look (lnl-theme.css), in place of the browser's own, which no stylesheet
       reaches. The page still sends <input type="date"> and "time", so without
       JavaScript nothing changes, and a phone keeps its own picker, which suits a
       thumb better. flatpickr hides the real box and shows its own after it,
       written the site's way ("Thu, Aug 13, 2026", "1:00 PM"). The real box keeps
       the value the form sends, and hears "change" when it changes; a script that
       sets its value sends "change" after, and the shown box follows. Typing still
       works, in most of the ways people write a date or a time. */
    var WHEN = {
        date: {dateFormat: 'Y-m-d', altFormat: 'D, M j, Y'},
        time: {dateFormat: 'H:i', altFormat: 'h:i K', enableTime: true, noCalendar: true}
    };
    // The calendar's header is a plain title between the site's own chevrons, as on the Calendar tab. (Its weekday
    // names are the shown box's too: "Thu, Aug 13, 2026" needs the three letters.)
    var CALENDAR = {
        monthSelectorType: 'static',
        locale: {firstDayOfWeek: 1},  // Monday, as on the calendars
        prevArrow: '<i class="bi bi-chevron-left" aria-hidden="true"></i>',
        nextArrow: '<i class="bi bi-chevron-right" aria-hidden="true"></i>'
    };
    var thumb = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;

    function calendarDay(year, month, date) {
        var day = new Date(year, month - 1, date);
        return day.getMonth() === month - 1 && day.getDate() === date ? day : undefined;  // no February 31st
    }

    // What was typed, or what the page holds, as a Date; undefined if it isn't one. Dates are American: 8/13/2026.
    function readWhen(text, kind) {
        var t = String(text || '').trim(), m;
        if (kind === 'time') {
            m = /^(\d{1,2})(?::?(\d{2}))?(?::\d{2}(?:\.\d+)?)?\s*(?:([ap])\.?\s*m?\.?)?$/i.exec(t);
            if (!m) { return undefined; }
            var hour = +m[1], minute = +(m[2] || 0);
            if (m[3]) {
                if (hour < 1 || hour > 12) { return undefined; }
                hour = hour % 12 + (m[3].toLowerCase() === 'p' ? 12 : 0);
            }
            if (hour > 23 || minute > 59) { return undefined; }
            return new Date(2000, 0, 1, hour, minute);  // a day the clocks don't change, when every time exists
        }
        if ((m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t))) { return calendarDay(+m[1], +m[2], +m[3]); }
        if ((m = /^(\d{1,2})[\/.-](\d{1,2})(?:[\/.-](\d{4}|\d{2}))?$/.exec(t))) {
            var year = !m[3] ? new Date().getFullYear() : m[3].length === 2 ? 2000 + +m[3] : +m[3];
            return calendarDay(year, +m[1], +m[2]);
        }
        // "Thu, Aug 13, 2026", "August 13", "13 Aug 27". Not Date.parse, which reads nearly anything as some date.
        var month = /(?:^|[^a-z])(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i.exec(t), numbers = t.match(/\d+/g);
        if (!month || !numbers || numbers.length > 2) { return undefined; }
        if (numbers[0].length === 4) { numbers.reverse(); }
        var y = !numbers[1] ? new Date().getFullYear() : numbers[1].length === 2 ? 2000 + +numbers[1] : +numbers[1];
        var place = 'janfebmaraprmayjunjulaugsepoctnovdec'.indexOf(month[1].toLowerCase()) / 3;
        return calendarDay(y, place + 1, +numbers[0]);
    }

    // A date and a time side by side share one heading ("Starts"), so each says which of the two it is, and share one
    // error, which Django ties to neither.
    function nameWhen(box) {
        var cell = box.closest('td[data-label]'), field = box.closest('[id^="div_id_"]');
        var wrong = field ? field.querySelector('.invalid-feedback[id]')
            : document.getElementById(box.id.replace(/_[01]$/, '') + '_error');
        if (wrong) {
            var described = (box.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
            if (described.indexOf(wrong.id) === -1) { described.push(wrong.id); }
            box.setAttribute('aria-describedby', described.join(' '));
            box.setAttribute('aria-invalid', 'true');
        }
        if (box.labels.length || box.hasAttribute('aria-label')) { return; }
        var label = field && field.querySelector('label, legend');
        var heading = cell ? cell.dataset.label : label ? label.textContent.replace('*', '').trim() : '';
        box.setAttribute('aria-label', (heading + ' ' + box.type).trim());
    }

    function pickWhen(box) {
        var kind = box.type;  // read before flatpickr hides the box
        nameWhen(box);
        if (!window.flatpickr || thumb || !WHEN[kind] || box._flatpickr || box.disabled || box.readOnly) { return; }
        var picker;
        var options = Object.assign({
            altInput: true,
            altInputClass: box.className + ' lnl-when lnl-when-' + kind,
            allowInput: true,
            // Typing something that isn't a date keeps the one there was, rather than emptying the box.
            parseDate: function (text) { return readWhen(text, kind) || (picker && picker.selectedDates[0]); },
            onReady: function (dates, text, self) {
                if (kind !== 'date') { return; }
                var foot = document.createElement('div');
                foot.className = 'lnl-when-foot';
                foot.innerHTML = '<button type="button" class="btn btn-sm btn-link" data-when="clear">Clear</button>' +
                    '<button type="button" class="btn btn-sm btn-outline-secondary" data-when="today">Today</button>';
                foot.addEventListener('click', function (e) {
                    var button = e.target.closest('button');
                    if (!button) { return; }
                    if (button.getAttribute('data-when') === 'clear') { self.clear(); } else { self.setDate(new Date(), true); }
                    self.close();
                });
                self.calendarContainer.appendChild(foot);
            }
        }, CALENDAR, WHEN[kind]);
        if (box.min) { options.minDate = box.min; }
        if (box.max) { options.maxDate = box.max; }
        picker = window.flatpickr(box, options);
        var shown = picker.altInput;
        if (!shown) { return; }
        // The label, the help and anything a script does to the real box reach the one people see.
        var labels = box.id ? document.querySelectorAll('label[for="' + box.id + '"]') : [];
        if (box.id) {
            shown.id = box.id + '_shown';
            labels.forEach(function (label) { label.htmlFor = shown.id; });
        }
        ['aria-describedby', 'aria-invalid', 'aria-label', 'title'].forEach(function (name) {
            if (box.hasAttribute(name)) { shown.setAttribute(name, box.getAttribute(name)); }
        });
        // It opens on the focus, over the boxes under it, so there has to be a way to put it away.
        shown.addEventListener('keydown', function (e) { if (e.key === 'Escape') { picker.close(); } });
        var mirror = function () {
            shown.hidden = box.hidden;
            shown.required = box.required;
            shown.disabled = box.disabled;
        };
        mirror();
        new MutationObserver(mirror).observe(box, {attributes: true, attributeFilter: ['hidden', 'required', 'disabled']});
        box.addEventListener('change', function () {
            var now = picker.selectedDates[0];
            if (!now || picker.formatDate(now, picker.config.dateFormat) !== box.value) { picker.setDate(box.value || null, false); }
        });
    }

    document.addEventListener('formset:row-added', function (e) {
        e.detail.row.querySelectorAll('input[type=date], input[type=time]').forEach(pickWhen);
    });

    // A box needed only for some choices: data-shown-for="<name>:<value>" shows its field while that radio choice is
    // picked or that dropdown holds it ("<name>:<value>,<value>" for any of several values), "<name>" while that tick
    // box is ticked, and several, space-separated, while all of them hold. The server ignores or refuses it otherwise
    // on its own.
    function shownFor(box) {
        var rules = box.getAttribute('data-shown-for').split(' ').map(function (rule) { return rule.split(':'); });
        var field = box.closest('[id^="div_id_"]') || box.parentElement;
        var inputs = function (rule) {
            return document.querySelectorAll('input[name="' + rule[0] + '"], select[name="' + rule[0] + '"]');
        };
        var holds = function (rule) {
            var values = rule.length < 2 ? null : rule[1].split(',');
            return Array.prototype.some.call(inputs(rule), function (input) {
                return (input.checked || input.tagName === 'SELECT') && (!values || values.indexOf(input.value) !== -1);
            });
        };
        var follow = function () { field.hidden = !rules.every(holds); };
        rules.forEach(function (rule) {
            inputs(rule).forEach(function (input) { input.addEventListener('change', follow); });
        });
        follow();
        box.dataset.settled = '';  // until now lnl-theme.css kept it off the page, so nothing jumps when it goes
    }

    // A last date that can't come before a first one, and whose calendar opens on the first one's month while it is
    // empty: data-not-before="<the first box's id>" on the last box.
    function notBefore(box) {
        var first = document.getElementById(box.getAttribute('data-not-before'));
        if (!first) { return; }
        var follow = function () {
            box.min = first.value;
            var picker = box._flatpickr;
            if (!picker) { return; }
            picker.set('minDate', first.value || null);
            if (!box.value && first.value) { picker.jumpToDate(first.value); }
        };
        first.addEventListener('change', follow);
        follow();
    }

    // A button that fills two date boxes: data-fill-dates="<first box id> <last box id> <first date> <last date>".
    // One box named twice, with one date twice, fills that box alone (access/access_add.html).
    function fillDates(button) {
        var parts = button.getAttribute('data-fill-dates').split(' ');
        button.addEventListener('click', function () {
            [0, 1].forEach(function (i) {
                var box = document.getElementById(parts[i]);
                if (!box) { return; }
                if (box._flatpickr) {
                    box._flatpickr.setDate(parts[i + 2], true);
                } else {
                    box.value = parts[i + 2];
                    box.dispatchEvent(new Event('change', {bubbles: true}));
                }
            });
        });
    }

    /* ---- One confirmation dialog -------------------------------------------------
       A button, a link or a form with data-confirm="The question?" asks first, in
       a dialog in the site's look, in place of the browser's confirm(). Its button
       names the action (data-confirm-button, else the words on what was pressed)
       and is red for a removal (data-confirm-danger); Cancel has the focus, so
       Enter never does it by accident. A link with data-confirm-post sends a POST
       to its address once confirmed, skipping the page that asks again; without
       JavaScript, or without the form's token, the link opens that page. */
    var pending = null;

    function confirmBox() {
        var box = document.getElementById('lnl-confirm');
        if (box) { return box; }
        box = document.createElement('div');
        box.className = 'modal fade';
        box.id = 'lnl-confirm';
        box.tabIndex = -1;
        box.setAttribute('aria-labelledby', 'lnl-confirm-text');
        box.setAttribute('aria-hidden', 'true');
        box.innerHTML = '<div class="modal-dialog modal-dialog-centered"><div class="modal-content">' +
            '<div class="modal-body"><p class="lnl-confirm-text" id="lnl-confirm-text"></p></div>' +
            '<div class="modal-footer">' +
            '<button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">Cancel</button>' +
            '<button type="button" class="btn lnl-confirm-go"></button></div></div></div>';
        document.body.appendChild(box);
        box.addEventListener('shown.bs.modal', function () { box.querySelector('[data-bs-dismiss]').focus(); });
        box.addEventListener('hidden.bs.modal', function () {
            if (pending) { pending.back.focus(); }  // canceled: back where they were
            pending = null;
        });
        box.querySelector('.lnl-confirm-go').addEventListener('click', function () {
            var then = pending && pending.then;
            pending = null;
            bootstrap.Modal.getInstance(box).hide();
            if (then) { then(); }
        });
        return box;
    }

    // back is what was pressed, where the focus returns when it isn't the source itself: a form can't take the focus.
    function ask(source, words, then, back) {
        var box = confirmBox();
        // The press is kept from Bootstrap, so a menu it was made in is closed here.
        var menu = source.closest('.dropdown-menu');
        var opener = menu && menu.parentElement.querySelector('[data-bs-toggle="dropdown"]');
        if (opener) { bootstrap.Dropdown.getOrCreateInstance(opener).hide(); }
        var go = box.querySelector('.lnl-confirm-go');
        box.querySelector('.lnl-confirm-text').textContent = source.getAttribute('data-confirm');
        var said = (words || '').replace(/\s+/g, ' ').trim();
        if (said === '×') { said = 'Remove'; }  // a row's X says nothing on a button of its own
        go.textContent = source.getAttribute('data-confirm-button') || said || 'Continue';
        go.className = 'btn lnl-confirm-go ' + (source.hasAttribute('data-confirm-danger') ? 'btn-danger' : 'btn-primary');
        pending = {then: then, back: opener || back || source};
        bootstrap.Modal.getOrCreateInstance(box).show();
    }

    function csrfToken() {
        var field = document.querySelector('input[name="csrfmiddlewaretoken"]');
        var cookie = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
        return field ? field.value : cookie ? decodeURIComponent(cookie[1]) : '';
    }

    function postTo(link) {
        var token = csrfToken();
        if (!token) { window.location.href = link.href; return; }
        var form = document.createElement('form');
        form.method = 'post';
        form.action = link.href;
        form.innerHTML = '<input type="hidden" name="csrfmiddlewaretoken">';
        form.firstChild.value = token;
        document.body.appendChild(form);
        form.submit();
    }

    // A button or a link: ask, then do what it was going to do.
    document.addEventListener('click', function (e) {
        var source = e.target.closest && e.target.closest('[data-confirm]:not(form)');
        if (!source || source.hasAttribute('data-confirmed')) { return; }
        e.preventDefault();
        e.stopImmediatePropagation();
        ask(source, source.textContent, function () {
            if (source.hasAttribute('data-confirm-post')) { postTo(source); return; }
            source.setAttribute('data-confirmed', '');
            source.click();
            source.removeAttribute('data-confirmed');
        });
    }, true);
    // A form: ask before it is sent, naming the button that sent it.
    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (!form.matches || !form.matches('form[data-confirm]') || form.hasAttribute('data-confirmed')) { return; }
        e.preventDefault();
        var by = e.submitter;
        ask(form, by && (by.tagName === 'INPUT' ? by.value : by.textContent), function () {
            form.setAttribute('data-confirmed', '');
            if (form.requestSubmit) { form.requestSubmit(by || undefined); } else { form.submit(); }
            form.removeAttribute('data-confirmed');
        }, by);
    }, true);

    /* ---- Sent once ----------------------------------------------------------------
       On slow wifi a page can take seconds to answer, and a second press on Save
       would do it twice. A form that has been sent ignores another press for a few
       seconds, or until the page is shown again (the back button). It listens on
       the window, after every other script has had its say, so a form a script
       kept back isn't counted as sent. */
    var SENT_FOR = 6000;  // a form that answers with a file leaves the page where it is, so it can be sent again

    window.addEventListener('submit', function (e) {
        var form = e.target;
        if (e.defaultPrevented || form.method !== 'post') { return; }
        if (form.hasAttribute('data-sent')) { e.preventDefault(); return; }
        form.setAttribute('data-sent', '');
        setTimeout(function () { form.removeAttribute('data-sent'); }, SENT_FOR);
    });
    window.addEventListener('pageshow', function () {
        document.querySelectorAll('form[data-sent]').forEach(function (form) { form.removeAttribute('data-sent'); });
    });

    /* ---- Forms in parts ---------------------------------------------------------
       The list of a form's sections at its left (partials/_form_nav.html) marks
       the first one on screen as the form scrolls. */
    function markSections(nav) {
        var links = Array.prototype.slice.call(nav.querySelectorAll('a[data-section]'));
        if (!links.length || !('IntersectionObserver' in window)) { return; }
        var showing = {};
        var watcher = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) { showing[entry.target.id] = entry.isIntersecting; });
            var current = links.filter(function (link) { return showing[link.getAttribute('data-section')]; })[0];
            if (!current) { return; }
            links.forEach(function (link) {
                if (link === current) { link.setAttribute('aria-current', 'true'); } else { link.removeAttribute('aria-current'); }
            });
        }, {rootMargin: '-15% 0px -55% 0px'});
        links.forEach(function (link) {
            var section = document.getElementById(link.getAttribute('data-section'));
            if (section) { watcher.observe(section); }
        });
    }

    /* ---- A form sent back ---------------------------------------------------------
       A refused form opens at the top of its page, and on a phone what is wrong
       can be far below. With no error and no red notice on screen, scroll to the
       first one. The focus stays put: in a picker's box it would open the list.
       One in a closed tab or fold is passed over. */
    function showFirstError() {
        if (window.location.hash) { return; }
        var wrong = '[aria-invalid=true], .is-invalid, .invalid-feedback, .errorlist, .lnl-row-errors, .fin-override, .alert-danger';
        function seen(el) { return el.checkVisibility ? el.checkVisibility() : el.getClientRects().length > 0; }
        function onScreen(el) {
            var r = el.getBoundingClientRect();
            return r.top >= 0 && r.bottom <= window.innerHeight - 64;  // a box's words are under it, and Save may stick there
        }
        var errors = Array.from(document.querySelectorAll('form[method=post] :is(' + wrong + ')')).filter(seen);
        var notices = Array.from(document.querySelectorAll('.alert-danger')).filter(seen);
        if (errors.length && !errors.concat(notices).some(onScreen)) {
            errors[0].scrollIntoView({block: 'center', behavior: 'instant'});
        }
    }

    /* ---- An email's preview ------------------------------------------------------
       Its frame (emails/preview.html, letter_edit.html) grows to the email's height each time it loads, so
       the page scrolls once rather than a box inside it. The preview is this site's own page, so it can be measured. */
    function fitFrame(frame) {
        function fit() {
            try {
                // offsetHeight is the email's own; scrollHeight is never less than the frame is now, so it couldn't shrink
                frame.style.height = frame.contentDocument.documentElement.offsetHeight + 2 + 'px';
            } catch (e) { /* not ours to measure: it keeps its CSS height */ }
        }
        frame.addEventListener('load', fit);
        if (frame.contentDocument && frame.contentDocument.readyState === 'complete') { fit(); }
    }

    /* ---- A row of tabs that scrolls sideways ----------------------------------
       On a narrow screen the shell's tab and view rows scroll (lnl-theme.css), as do
       a record's tabs, search's scopes and finance's billing stages, and the open
       one may start out of sight. Scroll the row, not the page, to it. */
    function showOpenTab(row) {
        var open = row.querySelector('.active');
        if (!open || row.scrollWidth <= row.clientWidth) { return; }
        var r = row.getBoundingClientRect(), o = open.getBoundingClientRect();
        // On a touch screen the row's last 1.5rem fades out (lnl-theme.css), so a tab under the fade is half hidden.
        var fade = 1.5 * parseFloat(getComputedStyle(document.documentElement).fontSize);
        if (o.left < r.left || o.right > r.right - fade) {
            row.scrollLeft += o.left - r.left - (r.width - o.width) / 2;
        }
    }

    /* ---- A document just made ------------------------------------------
       Making a quote or an estimate comes back to the event with ?download=
       and a hidden [data-auto-download] link (partials/_documents.html). The
       file is a download, so following it leaves the page where it is; the
       address loses ?download= so a reload doesn't fetch it again. */
    function autoDownload(link) {
        var url = new URL(window.location.href);
        url.searchParams.delete('download');
        window.history.replaceState(null, '', url.toString());
        window.location.href = link.href;
    }

    /* ---- A tag's note -------------------------------------------------------------
       What a tag's title says opens as a tooltip under the pointer, on a tap and on the keyboard's focus. The body
       listens for every tag, so one a script adds later, or a page drawn again in place, works too. A tag that is a
       link or a button, or sits in one, already does something when pressed and keeps its plain title. */
    var NOTES = [':is(.lnl-tag, .lnl-status, .fin-cross-badge)', ':not([data-bs-toggle], a, button, label, summary, ',
                 ':is(a, button, label, summary) *)', ':is([title]:not([title=""]), [data-bs-original-title])'].join('');

    // A table's notes share one Tab stop, and so do the page's others, so a long list doesn't take a press for each; the
    // arrow keys go from note to note. Set as Tab goes down, before the focus moves, for whatever is on the page by then.
    document.addEventListener('keydown', function (e) {
        var step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[e.key];
        var from = step && e.target.matches && e.target.matches(NOTES) && e.target;
        if (e.key !== 'Tab' && !from) { return; }
        var notes = Array.prototype.filter.call(document.querySelectorAll(NOTES), function (note) {
            return note.getClientRects().length;
        });
        var stops = new Set();
        notes.forEach(function (note) {
            var table = note.closest('table');
            note.tabIndex = stops.has(table) ? -1 : 0;
            stops.add(table);
        });
        if (from) {
            var near = notes.filter(function (note) { return note.closest('table') === from.closest('table'); });
            var next = near[near.indexOf(from) + step];
            e.preventDefault();
            if (next) { next.focus(); }
        }
    });
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') { return; }
        document.querySelectorAll('[aria-describedby^="tooltip"]').forEach(function (el) {
            var note = bootstrap.Tooltip.getInstance(el);
            if (note) { note.hide(); }
        });
    });

    /* ---- Names for a screen reader --------------------------------------------
       What the libraries' markup leaves out. A record's tabs say which panel each
       opens, and each panel is named by its tab. A group of radio or tick boxes
       with an error says what the error is, as every other box does. */
    function nameTab(tab, n) {
        var panel = document.querySelector(tabTarget(tab));
        if (!panel) { return; }
        tab.id = tab.id || 'lnl-tab-' + n;
        tab.setAttribute('aria-controls', panel.id);
        panel.setAttribute('aria-labelledby', tab.id);
    }

    function describeTick(box) {
        var field = box.closest('[id^="div_id_"]'), wrong = field && field.querySelector('.invalid-feedback[id]');
        if (wrong && !box.hasAttribute('aria-describedby')) { box.setAttribute('aria-describedby', wrong.id); }
    }

    /* ---- On load ---------------------------------------------------------- */
    document.addEventListener('DOMContentLoaded', function () {
        showChoice(savedChoice());
        firstTabs = Array.prototype.filter.call(document.querySelectorAll(TABS), function (el) {
            return el.classList.contains('active');
        });
        showTabFromHash();
        document.querySelectorAll(TABS).forEach(nameTab);
        document.querySelectorAll('[aria-invalid=true]:is([type=radio], [type=checkbox])').forEach(describeTick);
        document.querySelectorAll('[data-lnl-find]').forEach(function (el) { if (el.value) { findIn(el); } });
        document.querySelectorAll('form[data-lnl-quick]').forEach(quickSearch);
        document.querySelectorAll('.lnl-form-cancel').forEach(placeCancel);
        document.querySelectorAll('[data-lnl-columns]').forEach(columnsMenu);
        document.querySelectorAll('[data-auto-download]').forEach(autoDownload);
        document.querySelectorAll('.lnl-picker .results_on_deck').forEach(dressPicker);
        pickerWatch.observe(document.body, {childList: true, subtree: true});
        document.querySelectorAll('input[type=date], input[type=time]').forEach(pickWhen);
        document.querySelectorAll('[data-not-before]').forEach(notBefore);
        document.querySelectorAll('[data-fill-dates]').forEach(fillDates);
        document.querySelectorAll('[data-shown-for]').forEach(shownFor);
        document.querySelectorAll('.lnl-form-nav').forEach(markSections);
        document.querySelectorAll('.lnl-tabs-wrap, .lnl-views-wrap, .fin-subnav, .lnl-scopes, .lnl-scroll-tabs')
            .forEach(showOpenTab);
        document.querySelectorAll('.lnl-email-frame').forEach(fitFrame);
        document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) {
            bootstrap.Tooltip.getOrCreateInstance(el);
        });
        // Above or below, never beside: a note at the side covers the row it is about.
        new bootstrap.Tooltip(document.body, {selector: NOTES, container: 'body', trigger: 'hover focus',
                                              fallbackPlacements: ['bottom']});
        document.querySelectorAll('[data-bs-toggle="popover"]').forEach(function (el) {
            bootstrap.Popover.getOrCreateInstance(el);
        });
        showFirstError();  // last, once the parts above have moved what they move
    });
})();

/* A menu that loads the page again as soon as it is picked from (analytics, the clients list, the Secretary's terms).
   The menu that was used gets the focus back, so someone on a keyboard goes on from it and not from the top of the
   page. */
(function () {
    'use strict';

    var PICKED = 'lnl-picked';
    try {
        var picked = document.getElementById(sessionStorage.getItem(PICKED) || '');
        sessionStorage.removeItem(PICKED);
        /* Once the page has loaded: going to a place in the address takes the focus away. */
        if (picked) { window.addEventListener('load', function () { picked.focus({preventScroll: true}); }); }
        /* As it is on its way down: the menu's own onchange sends the form at once. */
        document.addEventListener('change', function (event) {
            if (event.target.matches('.lnl-filters select[id][onchange]')) { sessionStorage.setItem(PICKED, event.target.id); }
        }, true);
    } catch (e) { /* no storage: the page starts at its top, as any other does */ }
}());
