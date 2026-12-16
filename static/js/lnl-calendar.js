/* The site's calendars, drawn with FullCalendar (static/vendor). Two things live here:

   - lnlCalendar.options(more): what every calendar on the site shares, so they all read alike: the week from Monday,
     the button words in sentence case, and the site's way of writing a time. The Schedule tab (event-schedule.js) builds
     on it.
   - The feed calendar: each box marked data-lnl-calendar (partials/_calendar.html), drawn from the JSON at that address
     (events/cal.py). The Calendar page and the public list use it.

   A feed calendar keeps its place: it writes the date and view it shows into the address as you move (?date= and
   ?calview=), and opens at them, so a reload, the back button or a filter link brings you back where you were.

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
        var week = first.indexOf('timeGrid') === 0;  // whether bands are in the all-day row, as asBand draws them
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

        if (chips) {
            follow();
            chips.addEventListener('change', function (e) {
                if (e.target.type !== 'checkbox') { return; }  // the Which events box has its own (below)
                follow();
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
