/* The site's calendars, drawn with FullCalendar (static/vendor). Two things live here:

   - lnlCalendar.options(more): what every calendar on the site shares, so they all read alike: the week from Monday,
     the button words in sentence case, and the site's way of writing a time. The Schedule tab (event-schedule.js) builds
     on it.
   - The feed calendar: each box marked data-lnl-calendar (partials/_calendar.html), drawn from the JSON at that address
     (events/cal.py). The Calendar page, each event list's Calendar view and the public list use it.

   A feed calendar keeps its place: it writes the date and view it shows into the address as you move (?date= and
   ?calview=; not ?view=, which the event list uses for List or Calendar), and opens at them, so a reload, the back
   button or a filter link brings you back where you were. Its Show filter (partials/_calendar_show.html) picks the
   kinds the feed sends (?show=) in place, without reloading, and the address keeps that too. The links in the page's
   .lnl-filters bar (the Partition switch) are kept up to date with all three. The Calendar page's Events box
   (data-lnl-calendar-events) opens the page again with another list (?status=), keeping the rest. */
(function () {
    'use strict';

    // The site's way of writing a time: 10:00 AM, and 6 AM for an hour on its own.
    function clock(hour, minute, short) {
        var text = (hour % 12 || 12) + (short && !minute ? '' : ':' + (minute < 10 ? '0' : '') + minute);
        return text + (hour < 12 ? ' AM' : ' PM');
    }

    // A view's own words go in more.buttonText under its name (itsDays: 'Its days'): FullCalendar lets these words
    // outrank a view's own buttonText.
    function options(more) {
        more = more || {};
        return Object.assign({
            firstDay: 1,
            slotLabelFormat: function (arg) { return clock(arg.date.hour, arg.date.minute, true); },
            eventTimeFormat: function (arg) { return clock(arg.date.hour, arg.date.minute); },
            eventDisplay: 'block'
        }, more, {buttonText: Object.assign({today: 'Today', year: 'Year', month: 'Month', week: 'Week'}, more.buttonText)});
    }

    // The address with some of its query changed (a value of null takes it out).
    function withQuery(href, changes) {
        var url = new URL(href, window.location.href);
        Object.keys(changes).forEach(function (name) {
            if (changes[name] === null) { url.searchParams.delete(name); } else { url.searchParams.set(name, changes[name]); }
        });
        return url;
    }

    // Writes changes into the address and into the filter bar's links, so a reload or a filter keeps them.
    function remember(changes) {
        window.history.replaceState(window.history.state, '', withQuery(window.location.href, changes));
        document.querySelectorAll('.lnl-filters a[href^="?"]').forEach(function (link) {
            link.setAttribute('href', withQuery(link.getAttribute('href'), changes).search);
        });
    }

    function feedCalendar(el) {
        var VIEWS = ['timeGridWeek', 'dayGridMonth', 'dayGridYear', 'listMonth'];
        var asked = new URLSearchParams(window.location.search);
        var list = el.getAttribute('data-lnl-calendar-list');
        var chips = document.querySelector('[data-lnl-calendar-show]');

        // The ticked kinds, as the feed's ?show= wants them.
        function shown() {
            return Array.prototype.filter.call(chips.querySelectorAll('input'), function (box) { return box.checked; })
                .map(function (box) { return box.value; }).join(',');
        }

        function source() {
            var feed = new URL(el.getAttribute('data-lnl-calendar'), window.location.href);
            if (chips) { feed.searchParams.set('show', shown()); }
            return {id: 'feed', url: feed.pathname + feed.search, color: window.lnlCssVar('--lnl-cal-other'),
                    textColor: window.lnlCssVar('--lnl-on-solid')};
        }

        var calendar = new FullCalendar.Calendar(el, options({
            initialView: VIEWS.indexOf(asked.get('calview')) !== -1 ? asked.get('calview') :
                (window.innerWidth < 765 ? 'listMonth' : 'dayGridMonth'),
            // ?date=2027-03-14 opens at that month, as after saving a calendar note or changing a filter.
            initialDate: asked.get('date') || undefined,
            eventSources: [source()],
            // A calendar note opens its edit page with ?next= this calendar, at this month, to come back to.
            eventClick: function (info) {
                if (!info.event.url || info.event.classNames.indexOf('cal-note') === -1) { return; }
                info.jsEvent.preventDefault();
                window.location.href = withQuery(info.event.url, {next: window.location.pathname + window.location.search});
            },
            datesSet: function (info) {
                remember({date: info.view.calendar.formatIso(info.view.currentStart, true), calview: info.view.type});
            },
            aspectRatio: 3,
            customButtons: {
                listButton: {text: 'List', click: function () { window.location.href = list; }},
                subscribeButton: {text: 'Subscribe', click: function () {
                    bootstrap.Modal.getOrCreateInstance(document.getElementById('calInfoModal')).show();
                }}
            },
            headerToolbar: {
                left: 'prev,next today',
                center: 'title',
                right: 'timeGridWeek,dayGridMonth,dayGridYear ' + (list ? 'listButton,' : '') + 'subscribeButton'
            },
            timeZone: 'America/New_York',
            businessHours: {daysOfWeek: [1, 2, 3, 4, 5], startTime: '00:00', endTime: '24:00'},
            views: {dayGrid: {displayEventTime: false}},
            eventDidMount: function (info) {
                var text = info.event.extendedProps.description;
                if (text) {
                    new bootstrap.Tooltip(info.el, {title: text, placement: 'top', container: 'body',
                                                    customClass: 'lnl-cal-tip'});
                }
            }
        }));
        calendar.render();

        if (chips) {
            chips.addEventListener('change', function () {
                calendar.getEventSourceById('feed').remove();
                calendar.addEventSource(source());
                remember({show: shown()});
            });
        }
        var events = document.querySelector('[data-lnl-calendar-events]');
        if (events) {
            events.addEventListener('change', function () {
                window.location.href = withQuery(window.location.href, {status: events.value || null});
            });
        }
    }

    window.lnlCalendar = {options: options, clock: clock};
    document.addEventListener('DOMContentLoaded', function () {
        document.querySelectorAll('[data-lnl-calendar]').forEach(feedCalendar);
    });
})();
