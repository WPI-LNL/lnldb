/* The analytics page's charts, drawn by Chart.js 2.4, which the page loads first.
   One function draws any chart from its answer (analytics/charts.py, Answer.payload): stacked bars, lines,
   horizontal bars, ranges (a bar from the first series to the third, with a mark at the second) or a heatmap (a row
   for each label, a cell for each series). The answers arrive in a json_script block, so nothing is escaped by hand.
   A series names its color as one of the site's tokens, which is read again when the page switches between light and
   dark. */
(function () {
    'use strict';

    /* Back to a page the browser kept whole: its menus go back to what the page shows. */
    window.addEventListener('pageshow', function (event) {
        if (!event.persisted) { return; }
        document.querySelectorAll('form.lnl-chart-menus').forEach(function (form) { form.reset(); });
    });

    if (typeof Chart === 'undefined') { return; }
    var drawn = [];

    var token = window.lnlCssVar;

    /* In whole dollars. */
    function money(value) { return window.lnlMoney(value, {whole: true}); }

    /* A line's points have a shape of their own, so a series is never told from another by its color alone. */
    var SHAPES = ['circle', 'triangle', 'rect', 'rectRot', 'star', 'cross', 'crossRot'];
    /* A line's points, and their size under the pointer. */
    var POINT = 4;
    var POINT_HOVER = 6;
    /* A name down the side of a chart that goes across has a line of at least this many letters: fewer in a card
       narrower than NARROW (a phone). A bar's name is one line, as long as NAMES_SHARE of its card has room for at
       LETTER pixels a letter. A heatmap's is broken between words onto at most NAME_LINES lines, since its rows grow to
       fit. Only what is still left over is cut. */
    var NARROW = 420;
    var SHORT_LABEL = 14;
    var LONG_LABEL = 24;
    var NAME_LINES = 2;
    var NAMES_SHARE = 0.3;
    var LETTER = 6.5;
    /* A chart with more columns than this (analytics/charts.py, MANY_COLUMNS) names only some of them, flat, so ten
       years of months keep their room for the drawing: every STEPS-th, the least that leaves each name NAME_ROOM pixels. */
    var MANY_COLUMNS = 36;
    var STEPS = [1, 2, 3, 4, 6, 12, 24, 48];
    var NAME_ROOM = 72;
    /* A tilted name of a heatmap's column needs this much of the width. */
    var TILTED_ROOM = 16;
    /* How wide the mark at a range's median is. */
    var MARK = 3;
    /* Milestones nearer than this have their numbers one under the other, each this far down. */
    var NEAR = 14;
    /* A heatmap's row, the tallest one is stretched to, its widest column, and the room its axes take below and beside the cells, in pixels. */
    var HEAT_ROW = 26;
    var HEAT_ROW_TWO = 36;
    var HEAT_ROW_MOST = 64;
    var HEAT_EDGE = 48;
    var HEAT_COLUMN = 160;
    var HEAT_SIDE = 80;
    /* The least room the figures take up the side of a chart, in pixels: as much as "$120,000" needs. */
    var FIGURES_SIDE = 70;
    /* The least room between two figures along the bottom of a chart, and from one figure up its side to the next, in pixels. */
    var FIGURES_GAP = 10;
    var FIGURES_STEP = 36;
    /* And the least the names down the side of a chart that goes across take, in a wide card and a narrow one: about what
       a line of LONG_LABEL or SHORT_LABEL letters needs, so the bars start in the same place whichever rows a choice leaves. */
    var NAMES_SIDE = 160;
    var NAMES_SIDE_NARROW = 110;
    /* The least room the columns' names take under a chart with a Per menu: as much as tilted names of terms or months
       need, so the drawing is as tall by fiscal year, whose names lie flat, as by term or month. */
    var COLUMNS_FOOT = 80;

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
        /* A hairline of the page between the parts of a bar, as finance's ring has between its slices. */
        dataset.borderColor = token('--bs-body-bg');
        dataset.backgroundColor = answer.labels.map(function (label, index) {
            return answer.muted.indexOf(index) === -1 ? color : gray;
        });
    }

    /* The most a heatmap's cell has, found once: every cell asks for it each time the chart is drawn. */
    function mostIn(answer) {
        return Math.max.apply(null, answer.series.map(function (series) { return Math.max.apply(null, series.data); }));
    }

    /* How strong a heatmap's cell is, from 0 for nothing (or less, a year of refunds) to 5 for the most there is. */
    function strength(answer, value) {
        if (answer.most === undefined) { answer.most = mostIn(answer); }
        return value > 0 ? Math.ceil(value / answer.most * (answer.shades.length - 1)) : 0;
    }

    function paintCells(dataset, series, answer) {
        var shades = answer.shades.map(token);
        dataset.backgroundColor = series.data.map(function (value) {
            return value === null ? 'transparent' : shades[strength(answer, value)];
        });
        dataset.borderColor = token('--bs-body-bg');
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
        if (answer.shape === 'heat') {
            /* Every cell is as wide as the next, so it is a bar of 1 in a row that is always full. */
            return answer.series.map(function (series) {
                var dataset = {label: series.label, borderWidth: 1, data: series.data.map(function () { return 1; })};
                paintCells(dataset, series, answer);
                return dataset;
            });
        }
        var lines = answer.shape === 'lines';
        function unplaced(index) { return answer.muted.indexOf(index) !== -1; }
        function one(series, place, apart) {
            /* The hairline between a bar's parts would be most of a bar as thin as one of very many. */
            var hairline = answer.shape === 'stacked' && answer.labels.length <= MANY_COLUMNS;
            var dataset = {label: series.label, borderWidth: lines ? 2 : (hairline ? 1 : 0), fill: false, lineTension: 0,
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

    /* The milestones: a dashed line on its day, with the number it has in the words under the chart. A chart of bars has
       a column for each label, and a chart of lines a point, at the middle of its days. The labels don't always reach the
       edges of the drawing, so the line is placed along the axis and not across the whole width. */
    Chart.plugins.register({
        afterDatasetsDraw: function (chart) {
            var answer = chart.options.milestones;
            if (!answer) { return; }
            var context = chart.chart.ctx;
            var area = chart.chartArea;
            var axis = chart.scales['x-axis-0'];
            var many = answer.labels.length;
            var from = axis.left + axis.paddingLeft;
            var wide = axis.width - axis.paddingLeft - axis.paddingRight;
            var before = -NEAR;
            var down = 0;
            context.save();
            context.strokeStyle = context.fillStyle = token(answer.mark);
            context.lineWidth = 1;
            context.setLineDash([4, 3]);
            context.font = Chart.defaults.global.defaultFontSize + 'px ' + Chart.defaults.global.defaultFontFamily;
            context.textBaseline = 'top';
            answer.marks.forEach(function (at, index) {
                var along = answer.shape === 'lines' ? (at - 0.5) / Math.max(many - 1, 1) : at / many;
                var x = from + wide * Math.min(Math.max(along, 0), 1);
                var room = x + 3 + context.measureText(index + 1).width <= chart.chart.width;
                context.beginPath();
                context.moveTo(x, area.top);
                context.lineTo(x, area.bottom);
                context.stroke();
                down = x - before < NEAR ? down + NEAR : 0;
                before = x;
                context.textAlign = room ? 'left' : 'right';
                context.fillText(index + 1, room ? x + 3 : x - 3, area.top + down);
            });
            context.restore();
        }
    });

    /* A heatmap's figures, written on their cells where they fit. */
    Chart.plugins.register({
        afterDatasetsDraw: function (chart) {
            var answer = chart.options.heat;
            if (!answer) { return; }
            var context = chart.chart.ctx;
            var ink = answer.ink.map(token);
            var write = writer(answer);
            context.save();
            context.textAlign = 'center';
            context.textBaseline = 'middle';
            context.font = Chart.defaults.global.defaultFontSize - 1 + 'px ' + Chart.defaults.global.defaultFontFamily;
            answer.series.forEach(function (series, column) {
                chart.getDatasetMeta(column).data.forEach(function (cell, row) {
                    var value = series.data[row];
                    var words = write(value || 0);
                    var from = cell._view.base;
                    if (!value || context.measureText(words).width + 2 > cell._view.x - from || cell._view.height < 12) { return; }
                    context.fillStyle = ink[strength(answer, value) > 3 ? 1 : 0];
                    context.fillText(words, (from + cell._view.x) / 2, cell._view.y);
                });
            });
            context.restore();
        }
    });

    /* Whether an answer's labels go down the side and its figures along the bottom. */
    function isAcross(answer) { return ['bars', 'range', 'heat'].indexOf(answer.shape) !== -1; }

    /* How an answer's figures are written: money, a percentage or a plain count. */
    function writer(answer) {
        if (answer.unit === 'money') { return money; }
        return function (value) { return value.toLocaleString() + (answer.percent ? '%' : ''); };
    }

    /* The axis of figures. */
    function figuresAxis(answer) {
        if (answer.shape === 'heat') { return columnsAxis(answer); }
        /* Figures along the bottom are never tilted: Chart.js leaves some out where they wouldn't fit, or would stand
           nearer than FIGURES_GAP to the next. */
        var axis = {ticks: {beginAtZero: true, maxRotation: 0, autoSkipPadding: FIGURES_GAP, callback: writer(answer)}};
        /* Up the side Chart.js lets them stand two lines of type apart, which reads as crowded beside a short drawing. */
        axis.beforeBuildTicks = function (scale) {
            if (!scale.isHorizontal()) { scale.options.ticks.maxTicksLimit = Math.max(2, Math.ceil(scale.height / FIGURES_STEP)); }
        };
        /* Percents of a bar fill it, and rounding must not add a step past 100. */
        if (answer.whole) { axis.ticks.max = 100; }
        if (answer.unit !== 'money') {
            /* A count's axis has no half events on it, and no line for one. */
            axis.afterBuildTicks = function (scale) {
                scale.ticks = scale.ticks.filter(function (value) { return value % 1 === 0; });
            };
        }
        return axis;
    }

    /* A heatmap's axis along the bottom, where a column's name stands under the middle of its cells. */
    function columnsAxis(answer) {
        return {
            ticks: {min: 0, max: answer.series.length, stepSize: 0.5, autoSkip: false, maxRotation: 60,
                callback: function (value) {
                    /* Of very many columns only some are named (fit). */
                    if (!(value % 1) || Math.floor(value) % (answer.columnStep || 1)) { return ''; }
                    /* A name too long for its cell is on several lines (fit). */
                    return (answer.columnLines || [])[Math.floor(value)] || answer.series[Math.floor(value)].label;
                }},
            /* Chart.js tilts the names by the room between two ticks, which here is half a cell. */
            afterCalculateTickRotation: function (scale) {
                var widest = Math.max.apply(null, answer.series.map(function (series, index) {
                    return Math.max.apply(null, [].concat((answer.columnLines || [])[index] || series.label).map(
                        function (line) { return scale.ctx.measureText(line).width; }));
                }));
                if (widest + 6 <= 2 * (scale.getPixelForTick(1) - scale.getPixelForTick(0))) { scale.labelRotation = 0; }
            }
        };
    }

    /* The every-how-many-th of ``count`` names to write, so each has ``need`` pixels of the ``wide`` they share. */
    function stepFor(need, wide, count) {
        for (var index = 0; index < STEPS.length; index++) {
            if (STEPS[index] * wide / count >= need) { return STEPS[index]; }
        }
        return STEPS[STEPS.length - 1];
    }

    /* A name down the side of a chart that goes across, as the lines it is written on. A long name whole would be cut
       off at the canvas's edge, and on a phone would leave the bars little room. Two names that start alike (two sizes
       of one service) have to stay told apart, so a bar's name gets as long a line as its card can spare, and a
       heatmap's (``wrap``) a second line. The table under the chart has every name whole. */
    function nameLines(canvas, label, wrap) {
        /* By the room its card has, which is known before the chart is sized: a heatmap is sized by its names (fit). */
        var wide = canvas.parentNode.parentNode.clientWidth;
        var most = Math.max(wide < NARROW ? SHORT_LABEL : LONG_LABEL, wrap ? 0 : Math.floor(wide * NAMES_SHARE / LETTER));
        var lines = [];
        String(label).split(' ').forEach(function (word) {
            var last = lines.length - 1;
            if (lines.length && (!wrap || (lines[last] + ' ' + word).length <= most)) { lines[last] += ' ' + word; } else { lines.push(word); }
        });
        if (lines.length > NAME_LINES) {
            lines = lines.slice(0, NAME_LINES - 1).concat(lines.slice(NAME_LINES - 1).join(' '));
        }
        return lines.map(function (line) { return line.length > most ? line.slice(0, most - 1) + '\u2026' : line; });
    }

    function namesAxis(canvas, answer) {
        var axis = {ticks: {callback: function (label) {
            var lines = nameLines(canvas, label, answer.shape === 'heat');
            return lines.length > 1 ? lines : lines[0];
        }}};
        /* A heatmap's rows touch, with no line between them. */
        return answer.shape !== 'heat' ? axis :
            Object.assign(axis, {categoryPercentage: 1, barPercentage: 1, gridLines: {display: false}});
    }

    /* A swatch is its series' own color, also where its first bar is a gray one, and for a line its points' shape.
       Pressing one hides the series: it unticks it in the chart's Show menu, or on a chart with no menu takes it off the
       drawing with its muted points. A range and a heatmap have no legend. Bars up the page and lines have one even for
       a single series, so the drawing is as tall when a choice leaves one series as when it leaves several. */
    function legend(answer) {
        var lines = answer.shape === 'lines';
        var none = answer.shape === 'range' || answer.shape === 'heat';
        return {
            display: !none && (answer.series.length > 1 || (answer.shape !== 'bars' && answer.series.length === 1)),
            position: 'bottom',
            onClick: function (event, item) {
                var chart = this.chart;
                if (untick(chart.chart.canvas, answer.series[item.datasetIndex].label)) { return; }
                var hide = chart.isDatasetVisible(item.datasetIndex);
                chart.data.datasets.forEach(function (dataset, index) {
                    if (index % answer.series.length === item.datasetIndex) {
                        chart.getDatasetMeta(index).hidden = hide;
                    }
                });
                chart.update();
            },
            labels: {usePointStyle: lines, generateLabels: function (chart) {
                if (none) { return []; }  // asked for even with no legend, and its series are one bar
                return answer.series.map(function (series, index) {
                    return {text: series.label, fillStyle: token(series.color), strokeStyle: token(series.color),
                            lineWidth: lines ? 2 : 0, pointStyle: SHAPES[index % SHAPES.length],
                            hidden: !chart.isDatasetVisible(index), datasetIndex: index};
                });
            }}
        };
    }

    /* The words beside the pointer. */
    function tooltip(answer) {
        var range = answer.shape === 'range';
        var heat = answer.shape === 'heat';
        var across = isAcross(answer);
        var figure = writer(answer);
        var count = writer({unit: answer.countedIn});
        /* A percent has what it is made of after it. */
        function written(value, series, index) {
            var of = series && series.counted ? series.counted[index] : null;
            return figure(value) + (of === null ? '' : ' (' + count(of) + ')');
        }
        function words(item, data) {
            var dataset = data.datasets[item.datasetIndex];
            if (heat) {
                var series = answer.series[item.datasetIndex];
                var value = series.data[item.index];
                return dataset.label + ': ' + (value === null ? 'none' : written(value, series, item.index));
            }
            if (range) {
                return dataset.clear ? [] : 'Median ' + written(answer.series[1].data[item.index]) + ', middle half ' +
                    written(answer.series[0].data[item.index]) + ' to ' + written(answer.series[2].data[item.index]);
            }
            /* A figure there isn't, such as a price nobody typed in, is not $0. */
            if (dataset.data[item.index] === null) { return dataset.label + ': none'; }
            return dataset.label + ': ' + written(across ? item.xLabel : item.yLabel,
                answer.series[item.datasetIndex % answer.series.length], item.index);
        }
        return {
            backgroundColor: token('--lnl-inverse'),
            /* Sideways bars go by the row under the pointer. The nearest bar can be one of another row. */
            mode: heat ? 'nearest' : (across ? 'y' : 'index'),
            intersect: heat,
            displayColors: !range && !heat,
            /* A stack's parts are listed as they stand, the top one first. */
            itemSort: answer.shape === 'stacked' ? function (a, b) { return b.datasetIndex - a.datasetIndex; } : undefined,
            callbacks: {
                /* The whole name, where the axis may have cut it. */
                title: function (items) { return items.length ? answer.labels[items[0].index] : ''; },
                label: words
            }
        };
    }

    /* A bar, a point or a cell that has a link opens the events it counted: a year's, a term's, a building's. The table under the chart has the same
       links, for a keyboard. */
    function opens(canvas, answer) {
        function link(elements) { return answer.links && elements && elements.length ? answer.links[elements[0]._index] : null; }
        return {
            onClick: function (event, elements) { if (link(elements)) { window.location.href = link(elements); } },
            /* Chart.js hands the elements over last, whatever comes before them. */
            onHover: function () { canvas.style.cursor = link(arguments[arguments.length - 1]) ? 'pointer' : ''; }
        };
    }

    /* A heatmap's cells are the same size on every chart: its box is as tall as its rows need and no wider than its
       columns do, so a few rows aren't stretched tall nor many squeezed thin. Any other chart keeps the stylesheet's. */
    function fit(canvas, answer) {
        var heat = answer.shape === 'heat';
        var box = canvas.parentNode;
        box.style.maxWidth = box.style.height = box.style.maxHeight = '';
        /* The caption is as wide as its chart: the card for most, and for a heatmap its cells, or a readable line. */
        var caption = box.parentNode.querySelector('.lnl-chart-covers');
        if (caption) { caption.style.maxWidth = ''; }
        /* Any chart grows to fill its card. A heatmap starts at the height its rows need and stops where they would be
           taller than HEAT_ROW_MOST, so a few rows beside a tall chart fill their card and aren't stretched. */
        box.style.flex = heat ? '1 0 auto' : '';
        if (!heat) { return; }
        var context = canvas.getContext('2d');
        context.font = Chart.defaults.global.defaultFontSize + 'px ' + Chart.defaults.global.defaultFontFamily;
        function widestOf(names) {
            return Math.max.apply(null, names.map(function (name) { return context.measureText(name).width; }).concat(0));
        }
        var widest = widestOf(answer.series.map(function (series) { return series.label; }));
        /* The room the rows' names take beside the cells: as long as the longest, and never less than HEAT_SIDE. A
           column is as wide as its name needs where that is more than HEAT_COLUMN, so a few long names lie flat. */
        var names = answer.labels.map(function (label) { return nameLines(canvas, label, true); });
        var side = Math.max(HEAT_SIDE, widestOf([].concat.apply([], names)) + 24);
        /* A row whose name is on two lines needs the room of both. */
        var row = names.some(function (lines) { return lines.length > 1; }) ? HEAT_ROW_TWO : HEAT_ROW;
        box.style.maxWidth = answer.series.length * Math.max(HEAT_COLUMN, widest + 16) + side + 'px';
        if (caption) { caption.style.maxWidth = 'max(' + box.style.maxWidth + ', 60ch)'; }
        /* A column's name too long for its cell goes on several lines, broken between words. Only where one word is
           still too long are the names whole and tilted (columnsAxis), and take their length from the rows' room. */
        var room = (box.clientWidth - side) / answer.series.length - 6;
        var most = 1;
        var lines = answer.series.map(function (series) {
            var made = [];
            String(series.label).split(' ').forEach(function (word) {
                var longer = made.length ? made[made.length - 1] + ' ' + word : word;
                if (made.length && context.measureText(longer).width <= room) { made[made.length - 1] = longer; } else { made.push(word); }
            });
            most = Math.max(most, made.length);
            return made;
        });
        var tilted = widestOf([].concat.apply([], lines)) > room;
        answer.columnLines = tilted ? null : lines;
        answer.columnStep = tilted ? stepFor(TILTED_ROOM, box.clientWidth - side, answer.series.length) : 1;
        var edge = HEAT_EDGE + (tilted ? widest : (most - 1) * Chart.defaults.global.defaultFontSize * 1.2);
        box.style.height = answer.labels.length * row + edge + 'px';
        box.style.maxHeight = answer.labels.length * HEAT_ROW_MOST + edge + 'px';
    }

    /* Whether a menu sets the chart's columns (Per): one in its card, or one at the top of the page for every chart. */
    function hasPer(canvas) {
        var per = 'select[name="per"], select[name$="-per"]';
        var card = canvas.closest('.card');
        return !!(card && card.querySelector(per)) || [].some.call(document.querySelectorAll(per), function (menu) {
            return !menu.closest('.card');
        });
    }

    function draw(canvas, answer) {
        fit(canvas, answer);
        var leads = opens(canvas, answer);
        var across = isAcross(answer);
        var stacked = ['stacked', 'range', 'heat'].indexOf(answer.shape) !== -1;
        var bottom = across ? figuresAxis(answer) : {};
        var side = across ? namesAxis(canvas, answer) : figuresAxis(answer);
        /* The side keeps a least width, so a chart stays put when what it counts or lists changes. A heatmap is sized by
           its own names (fit). */
        var least = !across ? FIGURES_SIDE : (canvas.parentNode.parentNode.clientWidth < NARROW ? NAMES_SIDE_NARROW : NAMES_SIDE);
        if (answer.shape !== 'heat') { side.afterFit = function (scale) { scale.width = Math.max(scale.width, least); }; }
        var many = !across && answer.labels.length > MANY_COLUMNS;
        /* Very many columns are drawn taller with flat names (below), so they keep no room for tilted ones. */
        if (!across && !many && hasPer(canvas)) {
            bottom.afterFit = function (scale) { scale.height = Math.max(scale.height, COLUMNS_FOOT); };
        }
        if (many) {
            bottom.ticks = {autoSkip: false, maxRotation: 0};
            bottom.afterTickToLabelConversion = function (scale) {
                var step = stepFor(NAME_ROOM, scale.width - FIGURES_SIDE, scale.ticks.length);
                scale.ticks = scale.ticks.map(function (label, index) { return index % step ? '' : label; });
            };
        }
        var chart = new Chart(canvas, {
            type: answer.shape === 'lines' ? 'line' : (across ? 'horizontalBar' : 'bar'),
            data: {labels: answer.labels, datasets: datasets(answer)},
            options: {
                /* What the three plugins above draw from, for the charts that have it. */
                range: answer.shape === 'range' ? answer : null,
                heat: answer.shape === 'heat' ? answer : null,
                milestones: answer.marks.length ? answer : null,
                maintainAspectRatio: false,
                /* Drawn at once. Bars that grow for a second make every choice feel slow. */
                animation: {duration: 0},
                onClick: leads.onClick,
                hover: {onHover: leads.onHover},
                legend: legend(answer),
                tooltips: tooltip(answer),
                scales: {
                    /* Lines only across the figures, never between the names, and no edge around the drawing. */
                    xAxes: [Object.assign({stacked: stacked, gridLines: {display: across && answer.shape !== 'heat',
                                                                         drawBorder: false}}, bottom)],
                    yAxes: [Object.assign({stacked: stacked, gridLines: {display: !across, drawBorder: false}}, side)]
                }
            }
        });
        drawn.push({chart: chart, answer: answer});
    }

    /* Every chart on the page, from the answers in ``payload`` (the json_script block, this page's or a fetched one's).
       The charts drawn before are let go first. */
    function drawAll(payload) {
        var answers = payload ? JSON.parse(payload.textContent) : {};
        drawn.forEach(function (each) { each.chart.destroy(); });
        drawn = [];
        Array.prototype.forEach.call(document.querySelectorAll('canvas[data-lnl-chart]'), function (canvas) {
            var answer = answers[canvas.getAttribute('data-lnl-chart')];
            if (answer) { draw(canvas, answer); }
        });
    }

    /* Before the charts are made, so their tooltips get the page's font as well. */
    window.lnlThemeCharts();
    drawAll(document.getElementById('analytics-charts'));

    /* ---- The page drawn again in place -----------------------------------
       A menu, a switch and a tab fetch the page they lead to and put its content where this page's is. The
       page never goes blank and stays where the reader had scrolled to, and the scripts and styles are not read again.
       The address changes as it would have, so Back, a bookmark and a reload work as before. Anything that goes wrong
       follows the link the usual way. */
    var CONTENT = '.container-fluid.content';
    /* The bar under the tabs, with what narrows every tab. It is outside the content, and drawn again with it. */
    var BAR = '#analytics-bar';
    var DETAILS = BAR + ' details, ' + CONTENT + ' details';
    var TABS = '.lnl-tabs-wrap a[href]';
    var LINKS = TABS + ', .lnl-partition a[href], [data-lnl-switch] a[href]';
    /* A page fetched when the pointer rested on its link is used if it is asked for within this long. */
    var FRESH = 10000;
    var REST = 80;
    /* A page that has not come after this long is let go, and its link followed the usual way. */
    var PATIENCE = 20000;
    var ahead = {};
    var turn = 0;
    var resting;
    /* The address that is on its way, or null. */
    var coming = null;
    /* The address of the page that is drawn, without the part after #. */
    function here() { return window.location.pathname + window.location.search; }
    var shownAt = here();
    /* Where a screen reader is told that another tab is open or the charts changed. Nothing else would say so, as no page
       loaded. */
    var said = document.createElement('div');
    said.className = 'visually-hidden';
    said.setAttribute('role', 'status');
    document.body.appendChild(said);

    /* The tabs this page draws in place, by their addresses. */
    function chartTabs() {
        var named = document.querySelector('[data-lnl-chart-tabs]');
        return named ? named.getAttribute('data-lnl-chart-tabs').split(' ') : [];
    }

    /* The browser fetches a link in the header as the pointer reaches it (the speculation rules in base.html), for a
       press that loads the page. A tab of charts is fetched and drawn here instead, so the browser's copy was a second
       request for the same page that nothing used. Those rules leave a link with a target alone, and _self is where a
       link opens anyway. */
    Array.prototype.forEach.call(document.querySelectorAll(TABS), function (link) {
        if (chartTabs().indexOf(link.pathname) !== -1) { link.target = '_self'; }
    });

    function page(url) {
        if (ahead.url !== url || Date.now() - ahead.at > FRESH) {
            /* On a slow line a page nobody is waiting for any more would share it with the one asked for now. */
            if (ahead.stop) { ahead.stop.abort(); }
            var stop = window.AbortController ? new AbortController() : null;
            if (stop) { setTimeout(function () { stop.abort(); }, PATIENCE); }
            ahead = {url: url, at: Date.now(), stop: stop, text: fetch(url, {
                credentials: 'same-origin', signal: stop ? stop.signal : undefined
            }).then(function (response) {
                /* Signed out since: the sign-in page is not this page's content. */
                if (!response.ok || response.redirected) { throw new Error('not the page'); }
                return response.text();
            })};
            /* A page fetched ahead and never asked for has nobody to tell that it failed. */
            ahead.text.catch(function () {});
        }
        return ahead.text;
    }

    /* The tabs keep the choices in their addresses, so each takes the new page's address and whether it is open. */
    function retab(next) {
        var old = document.querySelectorAll(TABS);
        var now = next.querySelectorAll(TABS);
        if (old.length !== now.length) { throw new Error('other tabs'); }
        Array.prototype.forEach.call(old, function (link, index) {
            link.setAttribute('href', now[index].getAttribute('href'));
            link.className = now[index].className;
            if (now[index].hasAttribute('aria-current')) { link.setAttribute('aria-current', 'page'); }
            else { link.removeAttribute('aria-current'); }
        });
    }

    /* What the reader had opened (Figures, More filters), by where it is on the page. */
    function opened() {
        return Array.prototype.map.call(document.querySelectorAll(DETAILS), function (each) { return each.open; });
    }

    function go(url, how) {
        var mine = ++turn;
        var content = document.querySelector(CONTENT);
        content.setAttribute('aria-busy', 'true');
        coming = url;
        page(url).then(function (text) {
            if (mine !== turn) { return; }
            coming = null;
            var next = new DOMParser().parseFromString(text, 'text/html');
            var fresh = next.querySelector(CONTENT);
            if (!fresh) { throw new Error('no content'); }
            var same = next.title === document.title;
            var open = opened();
            retab(next);
            ahead = {};
            content.replaceWith(fresh);
            var bar = document.querySelector(BAR);
            if (bar && next.querySelector(BAR)) { bar.replaceWith(next.querySelector(BAR)); }
            document.title = next.title;
            if (how.push) { window.history.pushState(null, '', url); }
            shownAt = here();
            /* The same tab has the same cards in the same places, so what was open stays open. */
            if (same) {
                Array.prototype.forEach.call(document.querySelectorAll(DETAILS), function (each, index) {
                    if (open[index]) { each.open = true; }
                });
            }
            drawAll(next.getElementById('analytics-charts'));
            /* The client picker is part of what was drawn again: django-ajax-selects sets it up, and the site's own
               script dresses the name in it when it hears one was added (lnl.js, "Pickers"). */
            if (window.jQuery) {
                window.jQuery(window).trigger('init-autocomplete');
                window.jQuery(BAR + ' .lnl-picker .results_on_deck').trigger('added');
            }
            /* At once: the site scrolls smoothly, which here would be the old place sliding away under a new page. */
            if (how.top) { window.scrollTo({top: 0, behavior: 'instant'}); }
            var used = how.focus && how.focus();
            if (used) { used.focus({preventScroll: true}); }
            /* Emptied first, so the same words are read again after the next choice. */
            said.textContent = '';
            setTimeout(function () { said.textContent = same ? 'Charts updated.' : next.title; }, 100);
        }).catch(function () {
            if (mine === turn) { window.location.href = url; }
        });
    }

    /* On a slow line a second choice can be made before the first is drawn, from a form or a switch that still says
       what the page shows. The names the second changes are put on top of the first, so neither is lost. */
    function onto(url, names) {
        var to = new URL(url, window.location.href);
        var first = coming && new URL(coming, window.location.href);
        if (!first || first.pathname !== to.pathname || to.pathname !== window.location.pathname) { return to.href; }
        names.forEach(function (name) {
            first.searchParams.delete(name);
            if (to.searchParams.has(name)) { first.searchParams.set(name, to.searchParams.get(name)); }
        });
        return first.href;
    }

    /* A menu's own onchange would send its form. This is heard first, on the way down, and stops it there. */
    document.addEventListener('change', function (event) {
        var menu = event.target;
        if (!menu.form || !menu.matches('form.lnl-chart-menus select')) { return; }
        event.stopPropagation();
        /* The site's note of which menu to give the focus back to after a reload (lnl.js): there is no reload. */
        try { sessionStorage.removeItem('lnl-picked'); } catch (e) { /* no storage, so no note */ }
        var asked = new URLSearchParams(new FormData(menu.form)).toString();
        go(onto(window.location.pathname + (asked ? '?' + asked : ''), [menu.name]), {push: true, focus: function () {
            return document.getElementById(menu.id);
        }});
    }, true);

    /* The client picker under More filters says so through jQuery, which a listener like the one above never hears: a
       client picked changes its hidden box, and one taken out is "killed". Either draws the page again. */
    if (window.jQuery) {
        var pickedClient = function () {
            var form = this.closest('form');
            var asked = new URLSearchParams(new FormData(form));
            asked.delete('client_text');  /* what was typed to find it */
            go(onto(window.location.pathname + '?' + asked.toString(), ['client']), {push: true});
        };
        window.jQuery(document).on('change', 'form.lnl-chart-menus input[data-ajax-select]', pickedClient);
        window.jQuery(document).on('killed', 'form.lnl-chart-menus .results_on_deck', pickedClient);
    }

    /* A menu of boxes to tick (analytics/_select.html): what is ticked goes in its hidden box, joined by commas, and the
       page is drawn again with the menu still open, so several can be ticked one after another. Heard on the way down,
       as the menus above are, before the box's own onchange sends the form. */
    var PICK = '[data-lnl-pick]';
    document.addEventListener('change', function (event) {
        var box = event.target;
        var menu = box.type === 'checkbox' && box.closest('form.lnl-chart-menus ' + PICK);
        if (!menu) { return; }
        event.stopPropagation();
        var name = menu.getAttribute('data-lnl-pick');
        var sent = menu.querySelector('input[type="hidden"]');
        sent.value = boxes(menu).filter(function (each) { return each.checked; })
            .map(function (each) { return each.value; }).join(',');
        var asked = new URLSearchParams(new FormData(sent.form));
        asked.delete('client_text');
        go(onto(window.location.pathname + '?' + asked.toString(), [name]), {push: true, focus: function () {
            var next = document.querySelector('[data-lnl-pick="' + name + '"]');
            if (!next) { return null; }
            bootstrap.Dropdown.getOrCreateInstance(next.querySelector('[data-bs-toggle]')).show();
            return boxes(next).filter(function (each) { return each.value === box.value; })[0];
        }});
    }, true);

    /* ---- A chart's Show menu -----------------------------------------------
       What is ticked goes in the address as the names taken off (hide-<chart>), or as the ones left on (only-<chart>)
       when those are fewer, joined by |. The names are analytics/charts.py's. The menu is part of what is drawn again,
       so it is opened again where it was. */
    var MENU = '[data-lnl-show]';

    function boxes(menu) { return Array.prototype.slice.call(menu.querySelectorAll('input[type="checkbox"]')); }

    /* The new page's menu, opened at the place the old one was scrolled to, with what was typed in its find box. */
    function reopen(key, was) {
        var menu = document.querySelector('[data-lnl-show="' + key + '"]');
        if (!menu) { return null; }
        if (was.open) {
            var find = menu.querySelector('input[type="search"]');
            if (find && was.find) { find.value = was.find; findIn(menu, was.find); }
            bootstrap.Dropdown.getOrCreateInstance(menu.querySelector('.dropdown-toggle')).show();
            menu.querySelector('.lnl-show-list').scrollTop = was.scrolled;
        }
        if (was.tick) {
            var button = menu.querySelector('[data-lnl-tick="' + was.tick + '"]');
            return button.disabled ? menu.querySelector('[data-lnl-tick]:not(:disabled)') : button;
        }
        return was.value === null ? null : boxes(menu).filter(function (box) { return box.value === was.value; })[0];
    }

    function show(menu, used) {
        var key = menu.getAttribute('data-lnl-show');
        var on = boxes(menu).filter(function (box) { return box.checked; });
        var off = boxes(menu).filter(function (box) { return !box.checked; });
        var to = new URL(window.location.href);
        var names = ['hide-' + key, 'only-' + key];
        function joined(some) { return some.map(function (box) { return box.value; }).join('|'); }
        to.hash = '';
        names.forEach(function (name) { to.searchParams.delete(name); });
        if (!on.length) { to.searchParams.set(names[1], 'none'); }
        else if (on.length < off.length) { to.searchParams.set(names[1], joined(on)); }
        else if (off.length) { to.searchParams.set(names[0], joined(off)); }
        go(onto(to.href, names), {push: true, focus: function () {
            /* As the menu is when the page has come, not when it was asked for: it may have been closed since. */
            return reopen(key, {
                open: menu.querySelector('.dropdown-menu').classList.contains('show'), value: used.value, tick: used.tick,
                scrolled: menu.lnlScrolled || 0, find: menu.lnlFind || ''
            });
        }});
    }

    /* Untick a series in its chart's menu. False when the chart has no menu, or none with that name. */
    function untick(canvas, name) {
        var menu = canvas.closest('.card').querySelector(MENU);
        var box = menu && boxes(menu).filter(function (each) { return each.value === name; })[0];
        if (!box) { return false; }
        box.checked = false;
        show(menu, {value: null});
        return true;
    }

    function findIn(menu, words) {
        words = words.trim().toLowerCase();
        boxes(menu).forEach(function (box) {
            box.parentElement.hidden = box.value.toLowerCase().indexOf(words) === -1;
        });
    }

    document.addEventListener('change', function (event) {
        var menu = event.target.type === 'checkbox' && event.target.closest(MENU);
        if (menu) { show(menu, {value: event.target.value}); }
    });
    document.addEventListener('click', function (event) {
        var button = event.target.closest ? event.target.closest('[data-lnl-tick]') : null;
        if (!button) { return; }
        var tick = button.getAttribute('data-lnl-tick');
        var menu = button.closest(MENU);
        /* With something in the find box, only the names it found. */
        boxes(menu).forEach(function (box) { if (!box.parentElement.hidden) { box.checked = tick === 'all'; } });
        show(menu, {value: null, tick: tick});
    });
    document.addEventListener('input', function (event) {
        var menu = event.target.type === 'search' && event.target.closest(MENU);
        if (menu) { menu.lnlFind = event.target.value; findIn(menu, menu.lnlFind); }
    });
    /* Kept as it scrolls: once the page is replaced the old list is at the top again. */
    document.addEventListener('scroll', function (event) {
        var list = event.target;
        if (list.matches && list.matches('.lnl-show-list')) { list.closest(MENU).lnlScrolled = list.scrollTop; }
    }, true);
    /* Enter in the find box would send the form it is in. */
    document.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && event.target.matches('.lnl-show-menu input')) { event.preventDefault(); }
    });

    /* The link an event is on, if its page can be drawn here: a switch, and a tab of charts. Another tab
       (Reports) has a stylesheet this page never read, so the browser opens it. */
    function linked(event) {
        var link = event.target.closest ? event.target.closest(LINKS) : null;
        return link && (!link.matches(TABS) || chartTabs().indexOf(link.pathname) !== -1) ? link : null;
    }

    document.addEventListener('click', function (event) {
        var link = linked(event);
        /* A new tab or window, or a download, is the browser's to open. */
        if (!link || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey ||
                event.altKey || (link.target && link.target !== '_self') || link.origin !== window.location.origin) { return; }
        event.preventDefault();
        /* A switch is drawn again with the page, so the link in its place takes the focus this one had. */
        var place = Array.prototype.indexOf.call(document.querySelectorAll(LINKS), link);
        var tab = link.matches(TABS);
        var own = link.closest('[data-lnl-switch]');
        go(tab ? link.href : onto(link.href, own ? own.getAttribute('data-lnl-switch').split(' ') : ['projection']), {
            push: true, top: tab, focus: document.activeElement === link && function () {
                return document.querySelectorAll(LINKS)[place];
            }
        });
    });

    /* The page is on its way by the time a link the pointer rests on is pressed. Not where the reader asked their
       browser to save data, and not while a page that was asked for is still coming: the line is that page's. */
    document.addEventListener('mouseover', function (event) {
        var link = linked(event);
        clearTimeout(resting);
        if (!link || link.href === window.location.href || (navigator.connection && navigator.connection.saveData)) { return; }
        resting = setTimeout(function () { if (!coming) { page(link.href); } }, REST);
    });

    /* Back and Forward between the pages drawn in place. A link to a place on this page (the one that skips to the
       page) is heard here too, and changes only the part after #: drawing the page again would take the focus from
       where that link had just put it. With a page on its way, the address is drawn whatever it is. */
    window.addEventListener('popstate', function () {
        if (coming || here() !== shownAt) { go(window.location.href, {}); }
    });

    document.addEventListener('lnl:theme', function () {
        drawn.forEach(function (each) {
            each.chart.data.datasets.forEach(function (dataset, index) {
                if (dataset.clear) { return; }
                if (each.answer.shape === 'heat') { paintCells(dataset, each.answer.series[index], each.answer); return; }
                paint(dataset, each.answer.series[index % each.answer.series.length], each.answer);
            });
            each.chart.options.tooltips.backgroundColor = token('--lnl-inverse');
            each.chart.update();
        });
    });
}());
