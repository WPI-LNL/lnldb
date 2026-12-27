// The "I'm coming" page (event_signup.html). Shows only the time boxes the stagehand's choice needs: "I'll get there at"
// for late, "I have to leave at" for leaving early, both for both. Without this script both boxes show, and the form
// ignores the one the choice doesn't use.
document.addEventListener('DOMContentLoaded', function () {
    const choices = document.querySelectorAll('[data-signup-plan]');
    const boxes = document.querySelectorAll('[data-signup-for]');

    function show() {
        const picked = document.querySelector('[data-signup-plan]:checked');
        const plan = picked ? picked.value : 'whole';
        boxes.forEach(function (box) {
            const wrapper = box.closest('[id^="div_id_"]') || box.parentElement;
            wrapper.hidden = !box.dataset.signupFor.split(' ').includes(plan);
            box.dataset.settled = '';  // until now lnl-theme.css kept it off the page, so nothing jumps when it goes
        });
    }

    choices.forEach(function (choice) { choice.addEventListener('change', show); });
    show();
});
