// The event forms' "Time not known yet" box: while it is ticked the time boxes are put away, and the event takes its
// whole days. The server fills in the times, so this is only for show. Unticking it brings back what was typed.
document.addEventListener('DOMContentLoaded', function () {
    const unknown = document.getElementById('id_time_unknown');
    if (!unknown) return;
    const times = ['id_datetime_start_1', 'id_datetime_end_1'].map(function (id) {
        return document.getElementById(id);
    }).filter(Boolean);
    const required = times.map(function (box) { return box.required; });
    // What was typed before it was ticked. Nothing on a page that opens ticked: a whole day's midnight and 11:59 PM
    // are not times anyone chose.
    let typed = times.map(function () { return ''; });

    function show() {
        times.forEach(function (box, index) {
            box.hidden = unknown.checked;
            box.required = required[index] && !unknown.checked;
        });
    }

    unknown.addEventListener('change', function () {
        if (unknown.checked) {
            typed = times.map(function (box) { return box.value; });
        } else {
            times.forEach(function (box, index) { box.value = typed[index]; box.dispatchEvent(new Event('change')); });
        }
        show();
    });
    show();
});
