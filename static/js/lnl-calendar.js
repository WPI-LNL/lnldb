/* The site's calendars, drawn with FullCalendar (static/vendor). Two things live here:

   - lnlCalendar.options(more): what every calendar on the site shares, so they all read alike: the week from Monday,
     the button words in sentence case, and the site's way of writing a time. The Schedule tab (event-schedule.js) builds
     on it.
   - The feed calendar: each box marked data-lnl-calendar (partials/_calendar.html), drawn from the JSON at that address
     (events/cal.py). The Calendar page and the public list use it.

   A feed calendar keeps your place. Another view opens on the day you are looking at (today if it is in sight, or else
   the first week in sight), Week at the hour you last had there, and Previous and Next keep the hour too. A change to
   what it shows keeps the week at the top where it was, though rows above it grow or shrink. The address keeps the day
   and the view as you move and scroll (?date= and ?calview=), and it opens at them, so a reload, the back button or a
   filter link brings you back where you were.

   Every change is drawn at once. The feed is asked for a month at a time, with every kind the reader may see, and kept;
   the months either side are asked for ahead. So its Show filter (partials/_calendar_show.html), the partition switch in
   the Events menu and moving between views only draw again what is here, by the kind, side (projection) and undecided
   marks the feed puts on each entry. Choosing another list in the Events menu (data-lnl-calendar-events) asks for that
   list's events in place. The address keeps each choice (?show=, ?projection=, ?status=), the links in the page's
   .lnl-filters bar keep the address's, and the side is remembered for the event lists as opening a page with it is.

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
            slotEventOverlap: false,  // things at the same time side by side, none hidden under another
            scrollTimeReset: false  // Previous and Next keep the hour in sight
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

    // Writes changes into the address and, unless addressOnly (a link's own choice), into the filter bar's links, so a
    // reload or a filter keeps them.
    function remember(changes, addressOnly) {
        window.history.replaceState(window.history.state, '', withQuery(window.location.href, changes));
        if (addressOnly) { return; }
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

    // An event that has parts is a band over them, in the all-day row across the days it runs, so on Week it doesn't cover
    // the hours its parts are in (a month or a year draws it across its days either way, above its parts). A list keeps
    // its times. Its times come local with no zone, so its days are their first ten characters.
    function asBand(raw, inList) {
        if (raw.kind !== 'event' || !raw.parts) { return raw; }
        var band = Object.assign({}, raw, {className: raw.className + ' cal-band'});
        if (inList || raw.allDay) { return band; }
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

    var ZONE = 'America/New_York';  // where LNL is: the calendars' time zone

    // Today where LNL is, as 2026-12-16.
    function today() {
        var parts = {};
        new Intl.DateTimeFormat('en-US', {timeZone: ZONE, year: 'numeric', month: '2-digit', day: '2-digit'})
            .formatToParts(new Date()).forEach(function (part) { parts[part.type] = part.value; });
        return parts.year + '-' + parts.month + '-' + parts.day;
    }

    // A day as 2026-12-16, moved by some days.
    function addDays(day, by) {
        var date = new Date(day + 'T00:00:00Z');
        date.setUTCDate(date.getUTCDate() + by);
        return date.toISOString().slice(0, 10);
    }

    // A month as 2026-12, moved by some months.
    function step(month, by) {
        var date = new Date(month + '-01T00:00:00Z');
        date.setUTCMonth(date.getUTCMonth() + by);
        return date.toISOString().slice(0, 7);
    }

    // The months a view's dates touch, from its startStr and endStr, the moment after it ends, in the calendar's own time.
    function monthsOf(start, end) {
        var found = [start.slice(0, 7)], last = end.slice(0, 7);
        if (/^\d{4}-\d\d-01(T00:00:00)?([+-]|Z|$)/.test(end)) { last = step(last, -1); }  // ends as a month begins
        while (found[found.length - 1] < last) { found.push(step(found[found.length - 1], 1)); }
        return found;
    }

    function feedCalendar(el) {
        var VIEWS = ['timeGridWeek', 'dayGridMonth', 'dayGridYear', 'listMonth'];
        var asked = new URLSearchParams(window.location.search);
        var list = el.getAttribute('data-lnl-calendar-list');
        var feed = new URL(el.getAttribute('data-lnl-calendar'), window.location.href);
        var chips = document.querySelector('[data-lnl-calendar-show]');
        var boxes = chips ? Array.prototype.slice.call(chips.querySelectorAll('input[type="checkbox"]')) : [];
        var which = document.querySelector('[data-lnl-calendar-events]');
        var partition = chips && chips.querySelector('.lnl-partition');
        var note = chips && chips.querySelector('.lnl-cal-note');
        var side = asked.get('projection');
        var caches = {};  // for each feed (the members' calendar, a list): a month (2026-12) and the promise of its entries
        function months() { return caches[feed.href] || (caches[feed.href] = {}); }

        // Asks the feed for every kind from the first month to the end of the last. One that fails is asked again.
        function ask(first, last) {
            var url = new URL(feed.href);
            url.searchParams.set('start', first + '-01');
            url.searchParams.set('end', step(last, 1) + '-01');
            if (boxes.length) { url.searchParams.set('show', boxes.map(function (box) { return box.value; }).join(',')); }
            var asking = fetch(url, {credentials: 'same-origin'}).then(function (response) {
                if (!response.ok) { throw new Error('The calendar could not be loaded (' + response.status + ').'); }
                return response.json();
            });
            var here = months();
            asking.catch(function () {
                Object.keys(here).forEach(function (month) { if (here[month] === asking) { delete here[month]; } });
            });
            return asking;
        }

        // The entries of some months, asking once for the ones not here yet.
        function fetchMonths(wanted) {
            var here = months(), missing = wanted.filter(function (month) { return !here[month]; });
            if (missing.length) {
                var asking = ask(missing[0], missing[missing.length - 1]);
                missing.forEach(function (month) { here[month] = asking; });
            }
            return Promise.all(wanted.map(function (month) { return here[month]; }));
        }

        function ticked(kind) {
            var box = chips && chips.querySelector('input[value="' + kind + '"]');
            return !box || box.checked;
        }

        // Whether the Show filter and the side keep an entry. Occurrences and the undecided ones only show with Events; a
        // list keeps all its own events. The two sides are the partition switch's (events.models.projection_filter).
        function kept(raw) {
            if (!ticked(raw.kind)) { return false; }
            if (raw.kind !== 'event' && raw.kind !== 'part') { return true; }
            if (raw.kind === 'part' && !ticked('event')) { return false; }
            if (raw.undecided && !feed.searchParams.get('status') && !ticked('undecided')) { return false; }
            return side === 'only' ? !!raw.projection : side !== 'hide' || raw.projection !== 'only';
        }

        // Day cells and a list's day headings: the rows of every view but Week.
        var DAYS = '.fc-daygrid-day[data-date], .fc-list-day[data-date]';

        // The first day whose top is in sight in the calendar's scroller (on a grid, the Monday of the first week in
        // sight), and how far down it is.
        function topDay() {
            var cells = el.querySelectorAll(DAYS), scroller = cells.length && cells[0].closest('.fc-scroller');
            if (!scroller) { return null; }
            var top = scroller.getBoundingClientRect().top;
            for (var i = 0; i < cells.length; i++) {
                var at = cells[i].getBoundingClientRect().top - top;
                if (at >= -1) { return {date: cells[i].getAttribute('data-date'), at: at}; }
            }
            return null;
        }

        // A change to what shows holds the week at the top, and puts it back where it was once the entries are drawn
        // again: rows above it may have grown or shrunk.
        var held = null;
        function hold() { held = topDay(); }
        function restore() {
            if (!held) { return; }
            var cells = el.querySelectorAll(DAYS), cell = null;
            for (var i = 0; i < cells.length && !cell; i++) {
                if (cells[i].getAttribute('data-date') >= held.date) { cell = cells[i]; }
            }
            var scroller = cell && cell.closest('.fc-scroller');
            if (scroller) { scroller.scrollTop += cell.getBoundingClientRect().top - scroller.getBoundingClientRect().top - held.at; }
        }

        // The event source: the months the view touches, each entry once, then the months either side, ready.
        function load(info, ok, fail) {
            var shown = monthsOf(info.startStr, info.endStr);
            fetchMonths(shown).then(function (found) {
                var seen = {};
                ok([].concat.apply([], found).filter(function (raw) {
                    if (seen[raw.id]) { return false; }
                    seen[raw.id] = true;
                    return kept(raw);
                }));
                restore();
                window.requestAnimationFrame(function () { restore(); held = null; });
                [step(shown[0], -1), step(shown[shown.length - 1], 1)].forEach(function (month) {
                    fetchMonths([month]).catch(function () {});
                });
            }, fail);
        }

        // The ticks, as the address keeps them, those under an unticked Events too.
        function shown() {
            return boxes.filter(function (box) { return box.checked; }).map(function (box) { return box.value; }).join(',');
        }

        function follow() {
            var events = chips.querySelector('input[value="event"]');
            chips.querySelectorAll('[data-lnl-calendar-under]').forEach(function (box) { box.disabled = !!events && !events.checked; });
        }

        // What the Events menu narrows them to, said on the chip (events.views.list.calendar says it the same way).
        function say() {
            var words = [];
            if (which && which.value) { words.push(which.options[which.selectedIndex].text); }
            var on = partition && partition.querySelector('a.active');
            if (on && (side === 'hide' || side === 'only')) { words.push(on.textContent.trim()); }
            if (note) { note.textContent = words.join(' · '); }
        }

        var first = VIEWS.indexOf(asked.get('calview')) !== -1 ? asked.get('calview') :
            (window.innerWidth < 765 ? 'listMonth' : 'dayGridMonth');
        var inList = first.indexOf('list') === 0;  // whether bands keep their times, as asBand draws them
        var calendar = new FullCalendar.Calendar(el, options({
            initialView: first,
            // ?date=2027-03-14 opens at that month, as after saving a calendar note or changing a filter.
            initialDate: asked.get('date') || undefined,
            eventSources: [{id: 'feed', events: load, color: window.lnlCssVar('--lnl-cal-other'),
                            textColor: window.lnlCssVar('--lnl-on-solid')}],
            // A calendar note opens its edit page with ?next= this calendar, at this month, to come back to.
            eventClick: function (info) {
                if (!info.event.url || info.event.classNames.indexOf('cal-note') === -1) { return; }
                info.jsEvent.preventDefault();
                window.location.href = withQuery(info.event.url, {next: window.location.pathname + window.location.search});
            },
            datesSet: function (info) {
                // A new view or range is scrolled to its day before its entries are laid out, and they would push it away,
                // so it is held and put back once they are, whether they are here already or still to come: a year at the
                // day, a month or a list from its start.
                var day = info.view.calendar.formatIso(info.view.calendar.getDate(), true);
                held = {date: info.view.type === 'dayGridYear' ? day : day.slice(0, 8) + '01', at: 0};
                window.requestAnimationFrame(restore);
                remember({date: place(), calview: info.view.type});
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
            timeZone: ZONE,
            businessHours: {daysOfWeek: [1, 2, 3, 4, 5], startTime: '00:00', endTime: '24:00'},
            eventDataTransform: function (raw) { return asBand(raw, inList); },
            // Moving to or from a list draws the bands again, the one view that keeps their times.
            viewDidMount: function (arg) {
                var now = arg.view.type.indexOf('list') === 0;
                if (now !== inList) { inList = now; arg.view.calendar.refetchEvents(); }
            },
            eventContent: content,
            eventDidMount: function (info) {
                var props = info.event.extendedProps, key = props.together;
                // The tooltip is made the first time the entry is pointed at or focused, so drawing a month stays quick.
                function tip() {
                    if (bootstrap.Tooltip.getInstance(info.el)) { return; }
                    new bootstrap.Tooltip(info.el, {title: props.description, placement: 'top', container: 'body',
                                                    customClass: 'lnl-cal-tip'}).show();
                }
                if (props.description) {
                    info.el.addEventListener('mouseenter', tip);
                    info.el.addEventListener('focusin', tip);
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
            },
            // An entry drawn again is a new one, so the old one's tooltip goes with it.
            eventWillUnmount: function (info) {
                var tip = bootstrap.Tooltip.getInstance(info.el);
                if (tip) { tip.dispose(); }
            }
        }));
        calendar.render();

        function inSight(cell) {
            var box = cell.closest('.fc-scroller').getBoundingClientRect(), at = cell.getBoundingClientRect();
            return at.bottom > box.top + 1 && at.top < box.bottom - 1;
        }

        // The day you are looking at, which another view opens on and the address keeps: today if it is in sight, or else
        // the first week in sight (its Thursday, so a week across two months counts in the one it mostly falls in), within
        // the view's dates. On Week it is today if the week holds it, or else its Thursday.
        function place() {
            var view = calendar.view, now = today();
            var first = calendar.formatIso(view.currentStart, true), after = calendar.formatIso(view.currentEnd, true);
            var within = now >= first && now < after;
            if (view.type.indexOf('timeGrid') === 0) { return within ? now : addDays(first, 3); }
            var cell = within && el.querySelector('.fc-daygrid-day[data-date="' + now + '"], .fc-list-day[data-date="' + now + '"]');
            if (cell && inSight(cell)) { return now; }
            var top = topDay(), day = !top ? first : view.type.indexOf('dayGrid') === 0 ? addDays(top.date, 3) : top.date;
            return day < first ? first : day >= after ? addDays(after, -1) : day;
        }

        // The hour at the top of Week, which it opens at next time.
        function hourInSight() {
            var slots = el.querySelectorAll('.fc-timegrid-slot-label[data-time]');
            var scroller = slots.length && slots[0].closest('.fc-scroller');
            for (var i = 0; scroller && i < slots.length; i++) {
                if (slots[i].getBoundingClientRect().top >= scroller.getBoundingClientRect().top - 1) {
                    return slots[i].getAttribute('data-time');
                }
            }
            return null;
        }

        // A view button opens its view on the day you are looking at, not on where the calendar last moved to.
        el.addEventListener('click', function (e) {
            var button = e.target.closest('.fc-button'), view = button && VIEWS.filter(function (name) {
                return button.classList.contains('fc-' + name + '-button');
            })[0];
            if (!view || view === calendar.view.type) { return; }
            e.stopPropagation();  // FullCalendar's own would open it on the day it last moved to
            var hour = calendar.view.type.indexOf('timeGrid') === 0 && hourInSight();
            if (hour) { calendar.setOption('scrollTime', hour); }
            calendar.changeView(view, place());
        }, true);

        // The address keeps the day in sight as you scroll, so a reload comes back to it.
        var settling;
        el.addEventListener('scroll', function () {
            window.clearTimeout(settling);
            settling = window.setTimeout(function () { remember({date: place()}); }, 250);
        }, true);

        if (chips) {
            follow();
            chips.addEventListener('change', function (e) {
                if (e.target.type !== 'checkbox') { return; }  // the Which events box has its own (below)
                follow();
                hold();
                calendar.refetchEvents();
                remember({show: shown()});
            });
        }
        if (partition) {
            partition.addEventListener('click', function (e) {
                var link = e.target.closest('a[href]');
                if (!link) { return; }
                e.preventDefault();
                side = new URL(link.href).searchParams.get('projection');
                partition.querySelectorAll('a').forEach(function (each) {
                    var on = each === link, value = new URL(each.href).searchParams.get('projection');
                    each.classList.toggle('active', on);
                    each.classList.toggle('is-event', on && value === 'hide');
                    each.classList.toggle('is-projection', on && value === 'only');
                    if (on) { each.setAttribute('aria-current', 'true'); } else { each.removeAttribute('aria-current'); }
                });
                // The event lists keep to it, as when a page is opened with ?projection= (events.views.list)
                document.cookie = 'projection=' + side + '; path=/; SameSite=Lax';
                say();
                hold();
                calendar.refetchEvents();
                remember({projection: side}, true);
            });
        }
        if (which) {
            which.addEventListener('change', function () {
                if (which.value) { feed.searchParams.set('status', which.value); } else { feed.searchParams.delete('status'); }
                var undecided = chips.querySelector('input[value="undecided"]');
                if (undecided) { undecided.closest('label').hidden = !!which.value; }  // a list has its own events
                say();
                hold();
                calendar.refetchEvents();
                remember({status: which.value || null});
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
