/* An event's Schedule tab, hour by hour (FullCalendar), from what events.views.flow.schedule_by_day puts in the page:
   each part a block, the event's own run shaded behind them. It opens on the event's own days, as many as it runs (a
   week at most, then arrows), with only the hours that have something in them, and can show the whole week or the
   month around them instead. A phone and a printout get the parts day by day in the page instead (lnl-theme.css). */
(function () {
    'use strict';
    var calendar = null;

    // The site's way of writing a time: 10:00 AM, and 6 AM for an hour on its own. The times come with no zone and
    // FullCalendar keeps them as they are, so their hours are read as UTC.
    function clock(hour, minute, short) {
        var text = (hour % 12 || 12) + (short && !minute ? '' : ':' + (minute < 10 ? '0' : '') + minute);
        return text + (hour < 12 ? ' AM' : ' PM');
    }

    function clockOf(date) { return clock(date.getUTCHours(), date.getUTCMinutes()); }

    function build(box) {
        var grid = JSON.parse(document.getElementById(box.getAttribute('data-lnl-schedule')).textContent);
        var line = function (className, text) {
            var div = document.createElement('div');
            div.className = className;
            div.textContent = text;
            return div;
        };
        return new FullCalendar.Calendar(box, {
            timeZone: 'UTC',  // the times are local, with no zone: kept as they are
            initialDate: grid.first,
            initialView: 'itsDays',
            views: {
                itsDays: {type: 'timeGrid', duration: {days: grid.days},
                          buttonText: grid.days === 1 ? 'Its day' : 'Its days'},
                timeGridWeek: {buttonText: 'Week'},
                dayGridMonth: {buttonText: 'Month'},
                timeGrid: {dayHeaderFormat: {weekday: 'short', month: 'short', day: 'numeric'}}
            },
            headerToolbar: {left: 'prev,next', center: 'title', right: 'itsDays,timeGridWeek,dayGridMonth'},
            firstDay: 1,  // as the Calendar tab
            height: 'auto',
            allDaySlot: false,
            slotMinTime: grid.from,
            slotMaxTime: grid.to,
            slotLabelFormat: function (arg) { return clock(arg.date.hour, arg.date.minute, true); },
            eventTimeFormat: function (arg) { return clock(arg.date.hour, arg.date.minute); },
            eventDisplay: 'block',
            slotEventOverlap: false,  // parts at the same time side by side, none hidden under another
            events: grid.blocks,
            // A block says its times, its name, and where it is when that isn't the event's place, in words (a part
            // left off the calendars says so too, not only by its grey).
            eventContent: function (arg) {
                if (arg.event.display === 'background') { return {domNodes: []}; }  // the line under the grid says what it is
                if (arg.view.type === 'dayGridMonth') { return true; }
                var when = clockOf(arg.event.start) + (arg.event.end ? ' – ' + clockOf(arg.event.end) : '');
                var nodes = [line('fc-event-time', when), line('fc-event-title', arg.event.title)];
                if (arg.event.extendedProps.place) { nodes.push(line('lnl-part-note', 'in ' + arg.event.extendedProps.place)); }
                if (arg.event.extendedProps.off) { nodes.push(line('lnl-part-note', 'Not on calendars')); }
                return {domNodes: nodes};
            }
        });
    }

    // Drawn the first time it can be seen: a hidden tab, or a phone's narrow screen, has no size to draw into.
    function draw() {
        var box = document.querySelector('[data-lnl-schedule]');
        if (!box || !window.FullCalendar || !box.getClientRects().length) { return; }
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
