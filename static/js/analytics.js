/* The analytics page's charts, drawn by Chart.js 2.4, which the page loads first.
   One function draws any chart from its answer (analytics/charts.py, Answer.payload): stacked bars, lines or
   horizontal bars. The answers arrive in a json_script block, so nothing is escaped by hand. A series names its color
   as one of the site's tokens, which is read again when the page switches between light and dark. */
(function () {
    'use strict';

    if (typeof Chart === 'undefined') { return; }
    var payload = document.getElementById('analytics-charts');
    if (!payload) { return; }
    var answers = JSON.parse(payload.textContent);
    var drawn = [];

    function token(name) { return window.lnlCssVar ? window.lnlCssVar(name) : ''; }

    /* As the site writes a figure: $0 for nothing, and parentheses below zero. */
    function money(value) {
        var n = Number(value);
        if (!n) { return '$0'; }
        var body = '$' + Math.abs(n).toLocaleString(undefined, {maximumFractionDigits: 0});
        return n < 0 ? '(' + body + ')' : body;
    }

    /* A series in its color. In bars, the labels the answer calls muted (a day no term covers) are gray. */
    function paint(dataset, series, answer) {
        var color = token(series.color);
        if (answer.shape === 'lines') {
            dataset.borderColor = color;
            dataset.backgroundColor = color;
            dataset.pointBackgroundColor = color;
            return;
        }
        var gray = token('--lnl-muted');
        dataset.backgroundColor = answer.labels.map(function (label, index) {
            return answer.muted.indexOf(index) === -1 ? color : gray;
        });
    }

    function draw(canvas, answer) {
        var lines = answer.shape === 'lines';
        var across = answer.shape === 'bars';
        var stacked = answer.shape === 'stacked';
        var tick = answer.unit === 'money' ? money : function (value) { return value; };
        /* A count's axis has no half events on it. */
        var figures = {beginAtZero: true, callback: function (value) {
            return answer.unit === 'money' || value % 1 === 0 ? tick(value) : '';
        }};
        var chart = new Chart(canvas, {
            type: lines ? 'line' : (across ? 'horizontalBar' : 'bar'),
            data: {
                labels: answer.labels,
                datasets: answer.series.map(function (series) {
                    var dataset = {label: series.label, data: series.data, borderWidth: lines ? 2 : 0,
                                   fill: false, lineTension: 0, spanGaps: false};
                    paint(dataset, series, answer);
                    return dataset;
                })
            },
            options: {
                maintainAspectRatio: false,
                legend: {display: answer.series.length > 1, position: 'bottom'},
                tooltips: {mode: lines || stacked ? 'index' : 'nearest', intersect: false, callbacks: {
                    label: function (item, data) {
                        return data.datasets[item.datasetIndex].label + ': ' + tick(across ? item.xLabel : item.yLabel);
                    }
                }},
                scales: {
                    xAxes: [{stacked: stacked, ticks: across ? figures : {}}],
                    yAxes: [{stacked: stacked, ticks: across ? {} : figures}]
                }
            }
        });
        drawn.push({chart: chart, answer: answer});
    }

    Array.prototype.forEach.call(document.querySelectorAll('canvas[data-lnl-chart]'), function (canvas) {
        var answer = answers[canvas.getAttribute('data-lnl-chart')];
        if (answer) { draw(canvas, answer); }
    });
    if (window.lnlThemeCharts) { window.lnlThemeCharts(); }

    document.addEventListener('lnl:theme', function () {
        drawn.forEach(function (each) {
            each.chart.data.datasets.forEach(function (dataset, index) {
                paint(dataset, each.answer.series[index], each.answer);
            });
            each.chart.update();
        });
    });
}());
