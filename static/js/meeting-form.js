// The meeting form's small helps (site_tmpl/meeting_form.html), all optional: without them the form still works.
// Its data are the page's two JSON blocks, meeting-defaults and meeting-ticked.
// - Picking a type fills its usual start, room and length, unless you already set
//   them: from its weekly meeting in the term of the date (set on the Secretary's
//   Terms and meetings) or, between terms, in the next term, else from its last
//   meeting. With a term's weekly meeting, an untouched date moves to its next
//   weekday (between terms, the next term's first meeting day), and Until offers
//   the term's last day of classes.
// - Moving the start moves the end with it, keeping the meeting's length.
// - Repeat lists the dates it will make; untick any to skip them. A date stays
//   unticked when the list is drawn again, and after a save the form sent back
//   with an error (meeting-ticked: the dates that were ticked then).
//   The most dates it lists is the form's data-repeat-most (meetings.forms.REPEAT_LIMIT, less the first).
// - On Edit, the tick box about emailing the types' lists shows only while the type is another one.
// It waits for the whole page, as it did when it was written in the page.
document.addEventListener('DOMContentLoaded', function () {
    'use strict';
    var form = document.querySelector('.lnl-meeting-form');
    if (!form) { return; }
    var defaults = JSON.parse(document.getElementById('meeting-defaults').textContent || '{}');
    var ticked = JSON.parse(document.getElementById('meeting-ticked').textContent || 'null');
    var skipped = {};
    var type = form.querySelector('[name=meeting_type]');
    var place = form.querySelector('[name=location]');
    var date = form.querySelector('[name=date]');
    var start = form.querySelector('[name=start]');
    var end = form.querySelector('[name=end]');
    var repeat = form.querySelector('[name=repeat]');
    var until = form.querySelector('[name=until]');
    var touched = {};
    [start, end, place, date, until].forEach(function (el) {
        if (el) { el.addEventListener('input', function () { touched[el.name] = true; }); }
    });

    function minutes(t) {
        if (!t) { return null; }
        var p = t.split(':');
        return parseInt(p[0], 10) * 60 + parseInt(p[1], 10);
    }
    function clock(m) {
        m = Math.max(0, Math.min(m, 23 * 60 + 59));
        var h = Math.floor(m / 60), mm = m % 60;
        return (h < 10 ? '0' : '') + h + ':' + (mm < 10 ? '0' : '') + mm;
    }
    var length = (minutes(end && end.value) || 0) - (minutes(start && start.value) || 0);
    if (!(length > 0)) { length = 60; }

    // A day as the date boxes hold it, 2027-01-14.
    function iso(d) {
        var m = d.getMonth() + 1, dd = d.getDate();
        return d.getFullYear() + '-' + (m < 10 ? '0' : '') + m + '-' + (dd < 10 ? '0' : '') + dd;
    }
    function today() { return iso(new Date()); }

    // Filling the form from the type's usual start, room and length.
    // The type's weekly meeting in the term a day falls in, or else the next term's after it.
    function termRow(d, day) {
        var rows = (d && d.terms) || [], i;
        for (i = 0; i < rows.length; i += 1) { if (rows[i].first <= day && day <= rows[i].last) { return rows[i]; } }
        for (i = 0; i < rows.length; i += 1) { if (rows[i].first > day) { return rows[i]; } }
        return null;
    }
    function nextWeekday(from, weekday) {
        var d = new Date(from + 'T12:00');
        d.setDate(d.getDate() + ((weekday - d.getDay() + 7) % 7));
        return iso(d);
    }
    // The calendar and clock show what a box holds only when told it changed (lnl.js).
    function put(box, value) {
        if (box.value === value) { return; }
        box.value = value;
        box.dispatchEvent(new Event('change'));
    }
    function fill(fromType) {
        var d = defaults[type.value];
        if (!d) { return; }
        var row = termRow(d, (date && date.value) || today());
        if (row && date && fromType && !touched.date) {
            var from = today() > row.first ? today() : row.first;
            var day = nextWeekday(from, row.day);
            if (day <= row.last) { put(date, day); }
        }
        if (row && date && !(row.first <= date.value && date.value <= row.last)) { row = null; }
        var use = row || d;
        if (!use.start) { return; }
        if (start && !touched.start) { put(start, use.start); }
        if (place && !touched.location && use.location) {
            place.value = use.location;
            if (place.selectedIndex < 0) { place.value = ''; }  // a room no longer offered would leave the box blank
        }
        if (!touched.end) { length = use.minutes; }
        if (start && end && start.value) { put(end, clock(minutes(start.value) + length)); }
        if (row && until && !touched.until) { put(until, row.last); }
        listDates();
    }
    if (type && !form.querySelector('[name=attendance]')) {
        type.addEventListener('change', function () { fill(true); });
        if (date) { date.addEventListener('change', function () { fill(false); }); }
    }
    var tell = form.querySelector('.lnl-tell-types');
    if (type && tell) {
        var offerTell = function () { tell.hidden = type.value === tell.getAttribute('data-saved-type'); };
        type.addEventListener('change', offerTell);
        offerTell();
    }
    if (start && end) {
        start.addEventListener('change', function () {
            if (start.value) { put(end, clock(minutes(start.value) + length)); }
        });
        end.addEventListener('change', function () {
            var gap = minutes(end.value) - minutes(start.value);
            if (gap > 0) { length = gap; }
        });
    }

    // Listing the dates a repeat makes.
    var box = form.querySelector('.lnl-repeat-dates');
    var most = parseInt(form.getAttribute('data-repeat-most') || '0', 10);
    var submit = form.querySelector('button[type=submit]');
    var untilWrap = form.querySelector('.lnl-repeat-until');
    function day(d) {
        return d.toLocaleDateString(undefined, {weekday: 'short', month: 'short', day: 'numeric', year: 'numeric'});
    }
    function toggled() {
        if (this.checked) { delete skipped[this.value]; } else { skipped[this.value] = true; }
        count();
    }
    function count() {
        var n = 1 + box.querySelectorAll('input[name=also_on]:checked').length;
        submit.textContent = n > 1 ? 'Add ' + n + ' meetings' : submit.getAttribute('data-label-one');
        box.querySelector('.lnl-repeat-count').textContent = n > 1
            ? 'This adds ' + n + ' meetings: the first on ' + day(new Date(date.value + 'T12:00')) + ', then:'
            : 'Only the first meeting will be added.';
    }
    function listDates() {
        if (!box || !repeat) { return; }
        var weeks = parseInt(repeat.value || '0', 10);
        if (untilWrap) { untilWrap.hidden = !weeks; }
        var list = box.querySelector('.lnl-repeat-list');
        var flag = box.querySelector('[name=dates_listed]');
        list.textContent = '';
        if (!weeks || !date.value || !until.value) {
            box.hidden = true;
            flag.disabled = true;
            submit.textContent = submit.getAttribute('data-label-one');
            return;
        }
        var d = new Date(date.value + 'T12:00'), last = new Date(until.value + 'T12:00'), n = 0;
        d.setDate(d.getDate() + 7 * weeks);
        while (d <= last && n < most) {
            var li = document.createElement('li');
            var label = document.createElement('label');
            label.className = 'form-check';
            var check = document.createElement('input');
            check.type = 'checkbox';
            check.className = 'form-check-input';
            check.name = 'also_on';
            check.value = iso(d);
            check.checked = ticked ? ticked.indexOf(check.value) !== -1 : !skipped[check.value];
            if (!check.checked) { skipped[check.value] = true; }
            check.addEventListener('change', toggled);
            label.appendChild(check);
            label.appendChild(document.createTextNode(' ' + day(d)));
            li.appendChild(label);
            list.appendChild(li);
            d.setDate(d.getDate() + 7 * weeks);
            n += 1;
        }
        ticked = null;      // what was sent back applies to the first list only
        box.hidden = false;
        flag.disabled = false;
        flag.value = '1';
        count();
    }
    [repeat, until, date].forEach(function (el) { if (el) { el.addEventListener('change', listDates); } });
    listDates();
});
