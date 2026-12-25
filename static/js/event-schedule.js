/* An event's Schedule tab, hour by hour (FullCalendar), from what events.views.flow.schedule_by_day puts in the page:
   each part a block, the event's own run shaded behind them. It opens on the event's own days, as many as it runs (a
   week at most, then arrows), with only the hours that have something in them, and can show the whole week or the
   month around them instead. A phone and a printout get the parts day by day in the page instead (lnl-theme.css).
   FullCalendar and lnl-calendar.js are fetched the first time the grid can be seen (their addresses are on the box, in
   data-lnl-scripts), so a page that never shows it never downloads them. Until they come the day-by-day list shows.
   It shares every calendar's words, week and clock (lnlCalendar.options, lnl-calendar.js). */
(function () {
    'use strict';
    var calendar = null, fetching = false;

    // In the order given: lnl-calendar.js builds on FullCalendar.
    function fetchScripts(box) {
        if (fetching) { return; }
        fetching = true;
        var addresses = box.getAttribute('data-lnl-scripts').split(' '), left = addresses.length;
        addresses.forEach(function (address) {
            var script = document.createElement('script');
            script.src = address;
            script.async = false;
            script.onload = function () { left -= 1; if (!left) { draw(); } };
            document.head.appendChild(script);
        });
    }

    // The times come with no zone and FullCalendar keeps them as they are, in a Date whose UTC hours are the local ones.
    function clockOf(date) { return window.lnlCalendar.clock(date.getUTCHours(), date.getUTCMinutes()); }

    function build(box) {
        var grid = JSON.parse(document.getElementById(box.getAttribute('data-lnl-schedule')).textContent);
        var line = function (className, text) {
            var div = document.createElement('div');
            div.className = className;
            div.textContent = text;
            return div;
        };
        // The line under the grid shows only while some of the event's own run does: its hours can be off the grid's.
        var key = document.querySelector('.lnl-schedule-key'), shaded = 0;
        var shade = function (change) {
            shaded += change;
            if (key) { key.hidden = !shaded; }
        };
        shade(0);
        return new FullCalendar.Calendar(box, window.lnlCalendar.options({
            timeZone: 'America/New_York',  // which day is today; the times are local, with no zone, and kept as they are
            initialDate: grid.first,
            initialView: 'itsDays',
            views: {
                itsDays: {type: 'timeGrid', duration: {days: grid.days}},
                timeGrid: {dayHeaderFormat: {weekday: 'short', month: 'short', day: 'numeric'}}
            },
            buttonText: {itsDays: grid.days === 1 ? 'Its day' : 'Its days'},
            headerToolbar: {left: 'prev,next', center: 'title', right: 'itsDays,timeGridWeek,dayGridMonth'},
            height: 'auto',
            allDaySlot: false,
            slotMinTime: grid.from,
            slotMaxTime: grid.to,
            events: grid.blocks,
            eventDidMount: function (arg) { if (arg.event.display === 'background') { shade(1); } },
            eventWillUnmount: function (arg) { if (arg.event.display === 'background') { shade(-1); } },
            // A block says its times, its name, and where it is when that isn't the event's place, in words (a part
            // left off the calendars says so too, not only by its gray). Those notes follow the name on its line: an
            // hour's block has room for two lines, so a third was cut off. After the name, never before it, so in a
            // week's narrow columns it is the note that wraps out of the block and not the name.
            eventContent: function (arg) {
                if (arg.event.display === 'background') { return {domNodes: []}; }  // the line under the grid says what it is
                if (arg.view.type === 'dayGridMonth') { return true; }
                var when = clockOf(arg.event.start) + (arg.event.end ? ' – ' + clockOf(arg.event.end) : '');
                var name = document.createElement('span'), second = document.createElement('div');
                name.className = 'fc-event-title';
                name.textContent = arg.event.title;
                second.appendChild(name);
                [arg.event.extendedProps.place && 'in ' + arg.event.extendedProps.place,
                    arg.event.extendedProps.off && 'Not on calendars'].forEach(function (note) {
                    if (!note) { return; }
                    var span = document.createElement('span');
                    span.className = 'lnl-part-note';
                    span.textContent = ' · ' + note;
                    second.appendChild(span);
                });
                return {domNodes: [line('fc-event-time', when), second]};
            }
        }));
    }

    // Drawn the first time it can be seen: a hidden tab, or a phone's narrow screen, has no size to draw into.
    function draw() {
        var box = document.querySelector('[data-lnl-schedule]');
        if (!box || !box.getClientRects().length) { return; }
        if (!window.FullCalendar || !window.lnlCalendar) { fetchScripts(box); return; }
        if (!calendar) {
            calendar = build(box);
            calendar.render();
        } else {
            calendar.updateSize();
        }
    }

    document.addEventListener('shown.bs.tab', function (e) {
        if (e.target.getAttribute('href') === '#schedule') { draw(); }
    });
    window.addEventListener('resize', function () { if (!calendar) { draw(); } });
    document.addEventListener('DOMContentLoaded', draw);
})();
