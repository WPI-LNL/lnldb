/* The analytics page's charts, drawn by Chart.js 2.4, which the page loads first.
   One function draws any chart from its answer (analytics/charts.py, Answer.payload): stacked bars, lines,
   horizontal bars or ranges (a bar from the first series to the third, with a mark at the second). The answers arrive in a json_script block, so nothing is escaped by hand. A series names its color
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

    /* A line's points have a shape of their own, so a series is never told from another by its color alone. */
    var SHAPES = ['circle', 'triangle', 'rect', 'rectRot', 'star', 'cross', 'crossRot'];
    /* A line's points, and their size under the pointer. */
    var POINT = 4;
    var POINT_HOVER = 6;
    /* A horizontal bar's name is cut to this many letters: fewer on a canvas narrower than NARROW (a phone). */
    var NARROW = 480;
    var SHORT_LABEL = 14;
    var LONG_LABEL = 24;
    /* How wide the mark at a range's median is. */
    var MARK = 3;

    /* A series in its color. The labels the answer calls muted (a day no term covers) are gray, the token the answer
       names as quiet: gray bars, and for lines the gray points of the series' second dataset (apart). */
    function paint(dataset, series, answer) {
        var color = token(dataset.apart ? answer.quiet : series.color);
        if (answer.shape === 'lines') {
            dataset.borderColor = color;
            dataset.backgroundColor = color;
            dataset.pointBackgroundColor = color;
            dataset.pointBorderColor = color;
            return;
        }
        var gray = token(answer.quiet);
        dataset.backgroundColor = answer.labels.map(function (label, index) {
            return answer.muted.indexOf(index) === -1 ? color : gray;
        });
    }

    /* The datasets of an answer: one for each series. Lines with muted labels get a second one for each series,
       after all the first ones, holding only the muted points and no line. A line would join the last term to a
       column that is no term at all. */
    function datasets(answer) {
        if (answer.shape === 'range') {
            /* This Chart.js has no floating bars, so each bar is stacked on a clear one that reaches its low end. */
            var low = answer.series[0];
            var bar = {label: low.label, borderWidth: 0, data: answer.series[2].data.map(function (high, index) {
                return high - low.data[index];
            })};
            paint(bar, low, answer);
            return [{data: low.data, borderWidth: 0, backgroundColor: 'transparent', clear: true}, bar];
        }
        var lines = answer.shape === 'lines';
        function unplaced(index) { return answer.muted.indexOf(index) !== -1; }
        function one(series, place, apart) {
            var dataset = {label: series.label, borderWidth: lines ? 2 : 0, fill: false, lineTension: 0,
                           spanGaps: false, apart: apart, showLine: !apart,
                           data: !lines || !answer.muted.length ? series.data : series.data.map(function (value, index) {
                               return unplaced(index) === apart ? value : null;
                           })};
            if (lines) {
                dataset.pointStyle = SHAPES[place % SHAPES.length];
                dataset.pointRadius = POINT;
                dataset.pointHoverRadius = POINT_HOVER;
            }
            paint(dataset, series, answer);
            return dataset;
        }
        var first = answer.series.map(function (series, place) { return one(series, place, false); });
        if (!lines || !answer.muted.length) { return first; }
        return first.concat(answer.series.map(function (series, place) { return one(series, place, true); }));
    }

    /* The mark at the median, drawn over each bar once the bars are. It is the page's text color, so it shows on the
       bar in both modes. */
    Chart.plugins.register({
        afterDatasetsDraw: function (chart) {
            var answer = chart.options.range;
            if (!answer) { return; }
            var context = chart.chart.ctx;
            context.save();
            context.fillStyle = token(answer.mark);
            chart.getDatasetMeta(1).data.forEach(function (bar, index) {
                var x = chart.scales['x-axis-0'].getPixelForValue(answer.series[1].data[index]);
                var tall = bar._view.height + 6;
                context.fillRect(x - MARK / 2, bar._view.y - tall / 2, MARK, tall);
            });
            context.restore();
        }
    });

    function draw(canvas, answer) {
        var lines = answer.shape === 'lines';
        var range = answer.shape === 'range';
        var across = answer.shape === 'bars' || range;
        var stacked = answer.shape === 'stacked' || range;
        var tick = answer.unit === 'money' ? money : function (value) { return value; };
        /* A count's axis has no half events on it. */
        var figures = {beginAtZero: true, callback: function (value) {
            return answer.unit === 'money' || value % 1 === 0 ? tick(value) : '';
        }};
        var chart = new Chart(canvas, {
            type: lines ? 'line' : (across ? 'horizontalBar' : 'bar'),
            data: {
                labels: answer.labels,
                datasets: datasets(answer)
            },
            options: {
                range: range ? answer : null,
                maintainAspectRatio: false,
                /* A swatch is its series' own color, also where its first bar is a gray one, and for a line its
                   points' shape. Pressing one hides the series, with its muted points. */
                legend: {display: answer.series.length > 1 && !range, position: 'bottom',
                    onClick: function (event, item) {
                        var chart = this.chart;
                        var hide = chart.isDatasetVisible(item.datasetIndex);
                        chart.data.datasets.forEach(function (dataset, index) {
                            if (index % answer.series.length === item.datasetIndex) {
                                chart.getDatasetMeta(index).hidden = hide;
                            }
                        });
                        chart.update();
                    },
                    labels: {usePointStyle: lines, generateLabels: function (chart) {
                        if (range) { return []; }  // asked for even with no legend, and its series are one bar
                        return answer.series.map(function (series, index) {
                            return {text: series.label, fillStyle: token(series.color), strokeStyle: token(series.color),
                                    lineWidth: lines ? 2 : 0, pointStyle: SHAPES[index % SHAPES.length],
                                    hidden: !chart.isDatasetVisible(index), datasetIndex: index};
                        });
                    }}},
                /* Sideways bars go by the row under the pointer. The nearest bar can be one of another row. */
                tooltips: {mode: across ? 'y' : 'index', intersect: false, displayColors: !range,
                    callbacks: {label: function (item, data) {
                        if (range && data.datasets[item.datasetIndex].clear) { return []; }
                        if (range) {
                            return 'Median ' + tick(answer.series[1].data[item.index]) + ', middle half ' +
                                tick(answer.series[0].data[item.index]) + ' to ' + tick(answer.series[2].data[item.index]);
                        }
                        return data.datasets[item.datasetIndex].label + ': ' + tick(across ? item.xLabel : item.yLabel);
                    }}
                },
                scales: {
                    xAxes: [{stacked: stacked, ticks: across ? figures : {}}],
                    /* A long name would be cut off at the canvas's edge, and on a phone would leave the bars little
                       room. The table under the chart has it whole. */
                    yAxes: [{stacked: stacked, ticks: across ? {callback: function (label) {
                        var most = canvas.clientWidth < NARROW ? SHORT_LABEL : LONG_LABEL;
                        return String(label).length > most ? String(label).slice(0, most - 1) + '\u2026' : label;
                    }} : figures}]
                }
            }
        });
        drawn.push({chart: chart, answer: answer});
    }

    /* Before the charts are made, so their tooltips get the page's font as well. */
    if (window.lnlThemeCharts) { window.lnlThemeCharts(); }
    Array.prototype.forEach.call(document.querySelectorAll('canvas[data-lnl-chart]'), function (canvas) {
        var answer = answers[canvas.getAttribute('data-lnl-chart')];
        if (answer) { draw(canvas, answer); }
    });

    document.addEventListener('lnl:theme', function () {
        drawn.forEach(function (each) {
            each.chart.data.datasets.forEach(function (dataset, index) {
                if (dataset.clear) { return; }
                paint(dataset, each.answer.series[index % each.answer.series.length], each.answer);
            });
            each.chart.update();
        });
    });
}());
