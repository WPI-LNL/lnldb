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
   (data-lnl-calendar-events) opens the page again with another list (?status=), keeping the rest.

   Each entry is drawn as its kind (the feed's kind, DESIGN.md "A calendar"): its icon and words, an event that has parts
   as a band over them, and an event, its parts and its group marked together while one is pointed at or focused. */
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
            eventDisplay: 'block',
            slotEventOverlap: false  // things at the same time side by side, none hidden under another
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

    // Each kind's Bootstrap icon, on the calendar and in its Show chip. An event and a part of one have none.
    var ICONS = {meeting: 'people', hours: 'door-open', academic: 'mortarboard'};

    function node(tag, className, text) {
        var made = document.createElement(tag);
        if (className) { made.className = className; }
        if (text) { made.textContent = text; }
        return made;
    }

    function icon(kind) {
        var made = node('i', 'bi bi-' + ICONS[kind]);
        made.setAttribute('aria-hidden', 'true');
        return made;
    }

    // An event that has parts is a band over them. On Week it moves to the all-day row across the days it runs, so it no
    // longer covers the hours its parts are in; a month draws it across its days anyway, and a list keeps its times. Its
    // times come local with no zone, so its days are their first ten characters.
    function asBand(raw, week) {
        if (raw.kind !== 'event' || !raw.parts) { return raw; }
        var band = Object.assign({}, raw, {className: raw.className + ' cal-band'});
        if (!week || raw.allDay) { return band; }
        var after = new Date(raw.end.slice(0, 10) + 'T00:00:00Z');
        if (raw.end.slice(11) !== '00:00:00') { after.setUTCDate(after.getUTCDate() + 1); }
        return Object.assign(band, {allDay: true, start: raw.start.slice(0, 10), end: after.toISOString().slice(0, 10)});
    }

    // What an entry says: its time where it helps (a month has room for it only on meetings and office hours, whose
    // time is the point; a list has its own column), its kind's icon, and its words; a part says its own name, then its
    // event's.
    var TIMED_IN_A_MONTH = {meeting: true, hours: true};

    function content(arg) {
        var props = arg.event.extendedProps, view = arg.view.type, box = node('div', 'lnl-cal-entry');
        if (arg.timeText && view.indexOf('list') !== 0 && (view.indexOf('dayGrid') !== 0 || TIMED_IN_A_MONTH[props.kind])) {
            box.appendChild(node('span', 'lnl-cal-time', arg.timeText));
        }
        var words = node('span', 'lnl-cal-words');
        if (ICONS[props.kind]) { words.appendChild(icon(props.kind)); }
        if (props.kind === 'part') {
            words.appendChild(node('strong', '', props.partName));
            words.appendChild(document.createTextNode(' · ' + props.eventName));
        } else {
            words.appendChild(document.createTextNode(arg.event.title));
        }
        box.appendChild(words);
        return {domNodes: [box]};
    }

    function feedCalendar(el) {
        var VIEWS = ['timeGridWeek', 'dayGridMonth', 'dayGridYear', 'listMonth'];
        var asked = new URLSearchParams(window.location.search);
        var list = el.getAttribute('data-lnl-calendar-list');
        var chips = document.querySelector('[data-lnl-calendar-show]');

        // The ticked kinds, as ?show= wants them. What is under Events (occurrences, the undecided ones) only shows with
        // them, so the feed is sent it only then; the address keeps the ticks either way, to come back to.
        function shown(forFeed) {
            var events = chips.querySelector('input[value="event"]');
            return Array.prototype.filter.call(chips.querySelectorAll('input[type="checkbox"]'), function (box) {
                return box.checked && !(forFeed && box.hasAttribute('data-lnl-calendar-under') && events && !events.checked);
            }).map(function (box) { return box.value; }).join(',');
        }

        function follow() {
            var events = chips.querySelector('input[value="event"]');
            chips.querySelectorAll('[data-lnl-calendar-under]').forEach(function (box) { box.disabled = !!events && !events.checked; });
        }

        function source() {
            var feed = new URL(el.getAttribute('data-lnl-calendar'), window.location.href);
            if (chips) { feed.searchParams.set('show', shown(true)); }
            return {id: 'feed', url: feed.pathname + feed.search, color: window.lnlCssVar('--lnl-cal-other'),
                    textColor: window.lnlCssVar('--lnl-on-solid')};
        }

        var first = VIEWS.indexOf(asked.get('calview')) !== -1 ? asked.get('calview') :
            (window.innerWidth < 765 ? 'listMonth' : 'dayGridMonth');
        var week = first.indexOf('timeGrid') === 0;  // whether bands are in the all-day row, as asBand draws them
        var calendar = new FullCalendar.Calendar(el, options({
            initialView: first,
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
            eventDataTransform: function (raw) { return asBand(raw, week); },
            // Moving to or from Week draws the bands again, the one view that moves them.
            viewDidMount: function (arg) {
                var now = arg.view.type.indexOf('timeGrid') === 0;
                if (now !== week) { week = now; arg.view.calendar.refetchEvents(); }
            },
            eventContent: content,
            eventDidMount: function (info) {
                var props = info.event.extendedProps, key = props.together;
                if (props.description) {
                    new bootstrap.Tooltip(info.el, {title: props.description, placement: 'top', container: 'body',
                                                    customClass: 'lnl-cal-tip'});
                }
                // Only what has company: an event with parts, a part, or an event in a group.
                if (!key || !(props.parts || props.kind === 'part' || key.indexOf('group-') === 0)) { return; }
                info.el.setAttribute('data-together', key);
                function mark(on) {
                    el.querySelectorAll('[data-together="' + key + '"]').forEach(function (each) {
                        each.classList.toggle('is-together', on);
                    });
                }
                info.el.addEventListener('mouseenter', function () { mark(true); });
                info.el.addEventListener('mouseleave', function () { mark(false); });
                info.el.addEventListener('focusin', function () { mark(true); });
                info.el.addEventListener('focusout', function () { mark(false); });
            }
        }));
        calendar.render();

        if (chips) {
            follow();
            chips.addEventListener('change', function (e) {
                if (e.target.type !== 'checkbox') { return; }  // the Which events box opens the page again (below)
                follow();
                calendar.getEventSourceById('feed').remove();
                calendar.addEventSource(source());
                remember({show: shown(false)});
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
        // A Show chip's sample of its kind: the icon, or a swatch lnl-theme.css draws.
        document.querySelectorAll('.lnl-cal-sample[data-kind]').forEach(function (sample) {
            if (ICONS[sample.getAttribute('data-kind')]) { sample.appendChild(icon(sample.getAttribute('data-kind'))); }
        });
        document.querySelectorAll('[data-lnl-calendar]').forEach(feedCalendar);
    });
})();
