/* Event analytics' charts. Each sits above the report table it is drawn from, and the table is the record: the chart
   only shows its shape. Chart.js 2.4 is loaded by base.html, and lnl.js gives it the colour mode's text and grid colours.
   The data arrives in a json_script block, one chart for each section that names one (analytics.metrics.chart_data),
   so nothing is escaped by hand. */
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
    var charts = JSON.parse(payload.textContent);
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

    function percent(value) { return Math.round(value) + '%'; }

    /* Milestones (analytics.Milestone): a dashed line through the column a day falls in, as far through it as the day
       is, with its label at the top. The line under the chart says the same in words. */
    Chart.plugins.register({
        afterDatasetsDraw: function (chart) {
            var marks = chart.options.lnlMarks || [];
            if (!marks.length) { return; }
            var metas = chart.data.datasets.map(function (d, i) { return chart.getDatasetMeta(i); })
                .filter(function (meta) { return !meta.hidden && meta.data.length; });
            if (!metas.length) { return; }
            function centre(index) {
                var xs = metas.map(function (meta) { return meta.data[index] ? meta.data[index]._model.x : null; })
                    .filter(function (x) { return x !== null; });
                return xs.reduce(function (a, b) { return a + b; }, 0) / xs.length;
            }
            var count = metas[0].data.length;
            var area = chart.chartArea;
            var step = count > 1 ? centre(1) - centre(0) : area.right - area.left;
            var ctx = chart.chart.ctx;
            ctx.save();
            ctx.strokeStyle = token('--lnl-muted');
            ctx.fillStyle = token('--lnl-muted');
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 3]);
            ctx.font = '11px ' + Chart.defaults.global.defaultFontFamily;
            ctx.textBaseline = 'top';
            marks.forEach(function (mark) {
                var x = centre(mark.index) + (mark.fraction - 0.5) * step;
                x = Math.max(area.left, Math.min(area.right, x));
                ctx.beginPath();
                ctx.moveTo(x, area.top);
                ctx.lineTo(x, area.bottom);
                ctx.stroke();
                ctx.fillText(mark.label, x + 3, area.top + 2);
            });
            ctx.restore();
        }
    });

    function draw(name, spec) {
        var canvas = document.getElementById('chart-' + name);
        if (!canvas || !spec.series.length) { return; }
        var fills = colours(spec.series.map(function (s) { return s.label; }));
        var tick = spec.money ? money : spec.percent ? percent : function (value) { return value; };
        var line = spec.type === 'line';
        var horizontal = !!spec.horizontal;
        /* A bar chart can carry a series as a line on an axis of its own at the right, such as people beside
           crew-hours, when the two are counted in different units. */
        var right = spec.series.some(function (s) { return s.axis === 'right'; });
        var yAxes = [{id: 'left', stacked: !!spec.stacked, ticks: horizontal ? {} : {
            beginAtZero: true, callback: tick, max: spec.percent && spec.stacked ? 100 : undefined
        }}];
        if (right) {
            yAxes.push({id: 'right', position: 'right', gridLines: {drawOnChartArea: false},
                        ticks: {beginAtZero: true}});
        }
        new Chart(canvas, {
            type: line ? 'line' : horizontal ? 'horizontalBar' : 'bar',
            data: {
                labels: spec.labels,
                datasets: spec.series.map(function (s, i) {
                    var axis = horizontal ? {} : {yAxisID: s.axis === 'right' ? 'right' : 'left'};
                    if (line || s.type === 'line') {
                        return Object.assign({label: s.label, data: s.data, borderColor: fills[i],
                                              backgroundColor: fills[i], fill: false, lineTension: 0, borderWidth: 2,
                                              pointRadius: 3, type: 'line'}, axis);
                    }
                    return Object.assign({label: s.label, data: s.data, backgroundColor: fills[i], borderWidth: 0},
                                         axis);
                })
            },
            options: {
                maintainAspectRatio: false,
                lnlMarks: spec.marks || [],
                legend: {display: spec.series.length > 1, position: 'bottom'},
                tooltips: {callbacks: {label: function (item, chart) {
                    return chart.datasets[item.datasetIndex].label + ': ' + tick(horizontal ? item.xLabel
                                                                                           : item.yLabel);
                }}},
                scales: {
                    xAxes: [{stacked: !!spec.stacked, ticks: horizontal ? {beginAtZero: true, callback: tick} : {}}],
                    yAxes: yAxes
                }
            }
        });
    }

    Object.keys(charts).forEach(function (name) { draw(name, charts[name]); });
    if (window.lnlThemeCharts) { window.lnlThemeCharts(); }
}());
