/* Event analytics' charts. Each sits above the report table it is drawn from, and the table is the record: the chart
   only shows its shape. Chart.js 2.4 is loaded by base.html, and lnl.js gives it the colour mode's text and grid colours.
   The data arrives in a json_script block, so nothing is escaped by hand. */
(function () {
    'use strict';

    /* A printed report has every year's table, so the folded ones open for printing and close again after. */
    var opened = [];
    window.addEventListener('beforeprint', function () {
        opened = Array.prototype.filter.call(document.querySelectorAll('details.lnl-report-fold'), function (d) {
            return !d.open;
        });
        opened.forEach(function (d) { d.open = true; });
    });
    window.addEventListener('afterprint', function () {
        opened.forEach(function (d) { d.open = false; });
        opened = [];
    });

    if (typeof Chart === 'undefined') { return; }
    var payload = document.getElementById('analytics-chart-data');
    if (!payload) { return; }
    var data = JSON.parse(payload.textContent);
    var projectionNode = document.getElementById('analytics-projection');
    var projection = projectionNode ? JSON.parse(projectionNode.textContent) || [] : [];

    function token(name) { return window.lnlCssVar ? window.lnlCssVar(name) : ''; }

    /* The site's chart colours. The fifth is purple, which means Projection and nothing else (DESIGN.md), so a series
       only gets it when it is a projection service. */
    var plain = [1, 2, 3, 4, 6, 7, 8].map(function (n) { return token('--lnl-chart-' + n); });
    var purple = token('--lnl-chart-5');

    function colours(labels) {
        var next = 0;
        return labels.map(function (label) {
            if (projection.indexOf(label) !== -1) { return purple; }
            var colour = plain[next % plain.length];
            next += 1;
            return colour;
        });
    }

    function money(value) {
        var n = Number(value);
        if (!n) { return '$0'; }
        var body = '$' + Math.abs(n).toLocaleString(undefined, {maximumFractionDigits: 0});
        return n < 0 ? '(' + body + ')' : body;
    }

    function bars(id, labels, series, options) {
        var canvas = document.getElementById(id);
        if (!canvas || !series.length) { return; }
        var fills = colours(series.map(function (s) { return s.label; }));
        var stacked = !!options.stacked;
        var tick = options.tick || function (value) { return value; };
        new Chart(canvas, {
            type: options.horizontal ? 'horizontalBar' : 'bar',
            data: {
                labels: labels,
                datasets: series.map(function (s, i) {
                    return {label: s.label, data: s.data, backgroundColor: fills[i], borderWidth: 0};
                })
            },
            options: {
                maintainAspectRatio: false,
                legend: {display: series.length > 1, position: 'bottom'},
                tooltips: {callbacks: {label: function (item, chart) {
                    return chart.datasets[item.datasetIndex].label + ': ' + tick(options.horizontal ? item.xLabel
                                                                                                   : item.yLabel);
                }}},
                scales: {
                    xAxes: [{stacked: stacked, ticks: options.horizontal ? {beginAtZero: true, callback: tick} : {}}],
                    yAxes: [{stacked: stacked, ticks: options.horizontal ? {} : {
                        beginAtZero: true, callback: tick, max: options.max
                    }}]
                }
            }
        });
    }

    bars('chart-client-types', data.years, data.client_types, {stacked: true});
    bars('chart-service-mix', data.years, data.service_mix, {
        stacked: true, max: 100, tick: function (value) { return Math.round(value) + '%'; }
    });
    bars('chart-halves', data.years, data.halves, {});
    bars('chart-rented-in', data.rented_in.labels, [{label: 'Hired in', data: data.rented_in.data}], {
        horizontal: true, tick: money
    });
    if (window.lnlThemeCharts) { window.lnlThemeCharts(); }
}());
