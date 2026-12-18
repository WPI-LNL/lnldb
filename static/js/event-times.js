// The event forms' "Time not known yet" box: while it is ticked the time boxes are put away, and the event takes its
// whole days. The server fills in the times, so this is only for show.
document.addEventListener('DOMContentLoaded', function () {
    const unknown = document.getElementById('id_time_unknown');
    if (!unknown) return;
    const times = ['id_datetime_start_1', 'id_datetime_end_1'].map(function (id) {
        return document.getElementById(id);
    }).filter(Boolean);
    const required = times.map(function (box) { return box.required; });

    function show() {
        times.forEach(function (box, index) {
            box.hidden = unknown.checked;
            box.required = required[index] && !unknown.checked;
        });
    }

    unknown.addEventListener('change', function () {
        // Coming back from a whole day, its midnight and 11:59 PM are not times anyone chose.
        if (!unknown.checked) {
            times.forEach(function (box) { box.value = ''; box.dispatchEvent(new Event('change')); });
        }
        show();
    });
    show();
});
