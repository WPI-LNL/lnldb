/* Site-wide behaviour shared by every page: colour mode, tabs kept across reloads, tooltips. */
(function () {
    'use strict';

    /* ---- Colour mode ----------------------------------------------------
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
        if (document.documentElement.hasAttribute('data-lnl-fixed-theme')) { return; }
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
       text and grid colours, and redraw every chart when the mode changes.
       base.html calls lnlThemeCharts() once Chart.js has loaded. */
    function cssVar(name) {
        return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    }
    window.lnlCssVar = cssVar;

    window.lnlThemeCharts = function () {
        if (!window.Chart) { return; }
        var text = cssVar('--bs-secondary-color');
        var grid = cssVar('--bs-border-color-translucent');
        Chart.defaults.global.defaultFontColor = text;
        if (Chart.defaults.scale && Chart.defaults.scale.gridLines) {
            Chart.defaults.scale.gridLines.color = grid;
        }
        Chart.helpers.each(Chart.instances, function (chart) {
            var opts = chart.options;
            if (opts.legend && opts.legend.labels) { opts.legend.labels.fontColor = text; }
            if (opts.scales) {
                (opts.scales.xAxes || []).concat(opts.scales.yAxes || []).forEach(function (axis) {
                    if (axis.ticks) { axis.ticks.fontColor = text; }
                });
            }
            chart.update();
        });
    };
    document.addEventListener('lnl:theme', function () { window.lnlThemeCharts(); });

    /* ---- Tabs kept across reloads and the back button -------------------- */
    var TABS = '[data-bs-toggle="tab"], [data-bs-toggle="pill"]';

    function tabTarget(el) { return el.getAttribute('data-bs-target') || el.getAttribute('href'); }

    function showTabFromHash() {
        if (!window.location.hash || window.location.hash.length < 2) { return; }
        document.querySelectorAll(TABS).forEach(function (el) {
            if (tabTarget(el) === window.location.hash) { bootstrap.Tab.getOrCreateInstance(el).show(); }
        });
    }

    document.addEventListener('shown.bs.tab', function (e) {
        var target = tabTarget(e.target);
        if (target && target.charAt(0) === '#' && window.location.hash !== target) {
            history.pushState(null, '', target);
        }
    });
    window.addEventListener('popstate', showTabFromHash);

    /* ---- Find in a list ------------------------------------------------------
       <input data-lnl-find="#some-table"> hides the table's body rows that don't
       contain what was typed, and says how many are left in the element named by
       data-lnl-find-count. Without JavaScript the box does nothing and every row
       stays on screen, so nothing is ever out of reach. */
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
    }
    document.addEventListener('input', function (e) {
        if (e.target.matches && e.target.matches('[data-lnl-find]')) { findIn(e.target); }
    });

    /* ---- On load ---------------------------------------------------------- */
    document.addEventListener('DOMContentLoaded', function () {
        showChoice(savedChoice());
        showTabFromHash();
        document.querySelectorAll('[data-lnl-find]').forEach(function (el) { if (el.value) { findIn(el); } });
        document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) {
            bootstrap.Tooltip.getOrCreateInstance(el);
        });
        document.querySelectorAll('[data-bs-toggle="popover"]').forEach(function (el) {
            bootstrap.Popover.getOrCreateInstance(el);
        });
    });
})();
