/* Ingestion queue: the import panel, the per-row "More" fold, settling one row
   at a time, undo, the bulk bar, and applying a suggestion with one click. */
(function ($) {
    'use strict';

    /* ---- Import panel -----------------------------------------------------
       Folded away behind a button. Importing happens once a month; the rest of
       the month this page is for settling lines, so the drop zone stays out of
       the way. */
    $('#fin-import-toggle').on('click', function () {
        var $button = $(this);
        var open = $('#fin-import-panel').toggleClass('is-folded').hasClass('is-folded') === false;
        $button.attr('aria-expanded', open ? 'true' : 'false')
               .toggleClass('btn-primary', open).toggleClass('btn-outline-secondary', !open);
    });

    /* ---- The per-row fold --------------------------------------------------
       Project, the event a cost was hired in for, the request SGA took money
       back for, the partition and the cross-year opt-in are all real fields
       that most lines leave alone: seven of 253 lines on a year's export carry
       a project. Kept one click away rather than on screen twenty-five times;
       the view opens the fold on a row that has something in it. */
    function setFold($row, open) {
        $row.find('.fin-fields-more').toggleClass('is-folded', !open);
        $row.find('.fin-more-toggle').attr('aria-expanded', open ? 'true' : 'false');
    }

    $(document).on('click', '.fin-more-toggle', function () {
        var $button = $(this);
        setFold($button.closest('.fin-queue-row'),
                $button.attr('aria-expanded') !== 'true');
    });

    /* ---- Drag and drop ---------------------------------------------------- */
    var $zone = $('#fin-dropzone');
    var $input = $('#fin-upload-form input[type="file"]');
    var $name = $('#fin-file-name');
    var $btn = $('#fin-upload-btn');

    function showFile(files) {
        if (files && files.length) {
            // The journal export and the purchase order report can come together.
            $name.text($.map(files, function (file) { return file.name; }).join(', '));
            $btn.prop('disabled', false);
        } else {
            $name.text('');
            $btn.prop('disabled', true);
        }
    }

    if ($zone.length) {
        $zone.on('click', function () { $input.trigger('click'); });
        $('#fin-browse').on('click', function (e) {
            e.preventDefault();
            e.stopPropagation();
            $input.trigger('click');
        });

        $input.on('change', function () { showFile(this.files); });

        // Stop the browser from navigating away when a file misses the zone.
        $(document).on('dragover drop', function (e) { e.preventDefault(); });

        $zone.on('dragenter dragover', function (e) {
            e.preventDefault();
            e.stopPropagation();
            $zone.addClass('is-dragover');
        });

        $zone.on('dragleave dragend', function (e) {
            e.preventDefault();
            e.stopPropagation();
            $zone.removeClass('is-dragover');
        });

        $zone.on('drop', function (e) {
            e.preventDefault();
            e.stopPropagation();
            $zone.removeClass('is-dragover');
            var files = e.originalEvent.dataTransfer && e.originalEvent.dataTransfer.files;
            if (files && files.length) {
                // Assigning to .files keeps the plain form POST working: no
                // XHR needed, so CSRF and the normal redirect flow are unchanged.
                try {
                    $input[0].files = files;
                } catch (err) {
                    var dt = new DataTransfer();
                    $.each(files, function (index, file) { dt.items.add(file); });
                    $input[0].files = dt.files;
                }
                showFile(files);
            }
        });
    }

    /* ---- Settle one row without disturbing the others ---------------------- */

    /* The queue is worked a screenful at a time: you fill in five rows, then
       start settling them. Reloading the page would throw away everything
       typed into every other row, so each row is
       posted on its own and the answer is applied to that row alone.

       Without JavaScript the same forms still submit and redirect as before. */

    function rowMessage($row, text, kind) {
        var $note = $row.find('.fin-queue-note');
        if (!$note.length) {
            $note = $('<div class="fin-queue-note"></div>').appendTo($row.find('.fin-queue-body'));
        }
        // Said aloud by a screen reader: the row changes in place, with nothing else to announce it.
        $note.attr({'class': 'fin-queue-note fin-queue-note-' + kind, role: kind === 'error' ? 'alert' : 'status'}).text(text);
        return $note;
    }

    /* ---- Undo -------------------------------------------------------------
       The moment you notice you settled a line wrong is the moment right after
       you settled it, so the way back is offered there and then rather than
       three pages away in the ledger. The row is kept in the DOM, grayed out,
       until the window closes: undoing has to put the Treasurer's own
       answers back in front of them, and the only copy of those answers is
       the form still sitting in that row. */

    var UNDO_MS = 12000;

    /* How long a row waits for its answer. On poor wifi one may never come,
       and the row would stay busy for good. Pressing again is safe: a line
       that did get settled refuses a second entry, and says so. */
    var ANSWER_MS = 30000;
    var NO_ANSWER = 'No answer from the server. Check the connection and try again.';

    function undoButton($row, pk) {
        var $note = $row.find('.fin-queue-note');
        var $undo = $('<button type="button" class="fin-queue-undo">Undo</button>');
        $undo.appendTo($note);

        var timer = window.setTimeout(function () {
            $row.slideUp(200, function () { $row.remove(); });
        }, UNDO_MS);

        $undo.on('click', function () {
            window.clearTimeout(timer);
            $undo.prop('disabled', true).text('Undoing...');
            $.ajax({
                url: undoUrl(pk),
                method: 'POST',
                data: {csrfmiddlewaretoken: csrfToken()},
                headers: {'X-Requested-With': 'XMLHttpRequest'},
                timeout: ANSWER_MS
            }).done(function (data) {
                if (!data || !data.ok) {
                    rowMessage($row, (data && data.message) || 'That could not be undone.', 'error');
                    return;
                }
                // Back to an ordinary, editable row with everything the
                // Treasurer typed still in it. Undoing a match also puts the
                // money back on the encumbrance, which the warning says.
                $row.removeClass('fin-queue-done');
                $row.find('.fin-queue-note').remove();
                if (data.warning) {
                    rowMessage($row, data.message, 'warning');
                }
                $row.find('button[type="submit"]').prop('disabled', false).removeClass('fin-busy');
                updateCounts(1);
            }).fail(function (xhr) {
                var data = xhr.responseJSON;
                if (!xhr.status) {
                    // Offline or too slow: Undo is offered again, for as long as it was.
                    rowMessage($row, NO_ANSWER, 'error');
                    undoButton($row, pk);
                    return;
                }
                rowMessage($row, (data && data.message) ||
                           'That could not be undone. Reload the page and try again.', 'error');
            });
        });
    }

    function undoUrl(pk) {
        // Built from the row's own settle action, so the URL prefix this app
        // is mounted under is never guessed at.
        //
        // Found by class rather than taken as "the form in this row": the
        // encumbrance picker above it is a form too, and .find('form') would
        // return that one and send every Undo to the wrong endpoint.
        return String($('#txn-' + pk).find('form.fin-reconcile-form').attr('action'))
            .replace(/reconcile\/$/, 'undo/');
    }

    function csrfToken() {
        return $('input[name="csrfmiddlewaretoken"]').first().val();
    }

    function clearErrors($form) {
        $form.find('.fin-field-error').remove();
        $form.find('.lnl-has-error').removeClass('lnl-has-error');
        $form.closest('.fin-queue-row').find('.fin-queue-note').remove();
    }

    function showErrors($form, errors, reference) {
        var unplaced = [];
        $.each(errors, function (field, messages) {
            // Field names are prefixed per row: txn12-fund_source.
            var $field = $form.find('[name$="-' + field + '"], [name="' + field + '"]').first();
            var text = messages.join(' ');
            if ($field.length) {
                var $group = $field.closest('.mb-3');
                $group.addClass('lnl-has-error');
                $('<div class="fin-field-error"></div>').text(text).appendTo($group);
                // An error on a folded field would be invisible, so open the fold.
                if ($group.closest('.fin-fields-more').length) {
                    setFold($form.closest('.fin-queue-row'), true);
                }
            } else {
                unplaced.push(text);
            }
        });
        if (unplaced.length) {
            rowMessage($form.closest('.fin-queue-row'), unplaced.join(' '), 'error');
        } else {
            rowMessage($form.closest('.fin-queue-row'),
                       reference + ': check the highlighted fields.', 'error');
        }
    }

    /* ---- Save anyway --------------------------------------------------------
       A check (finance.checks) is a rule about how things normally go, which
       the Treasurer can save past with a reason. The server sends the row's
       checks; the box goes inside the form, so its tick, its reason and the
       checks it covers are posted with the next save. */

    function showChecks($form, checks) {
        $form.find('.fin-override').remove();
        if (!checks) {
            return;
        }
        var name = function (field) { return checks.prefix + '-' + field; };
        var $box = $('<div class="alert alert-warning fin-override" role="alert"></div>');
        $('<p></p>')
            .append('<span class="bi bi-exclamation-triangle" aria-hidden="true"></span> ')
            .append($('<strong></strong>').text(checks.messages.length === 1
                ? "This isn't how it normally goes" : "These aren't how it normally goes"))
            .appendTo($box);
        var $list = $('<ul></ul>').appendTo($box);
        $.each(checks.messages, function (_, text) {
            $('<li></li>').text(text).appendTo($list);
        });
        $('<input type="hidden">').attr('name', name('tokens')).val(checks.tokens).appendTo($box);
        if (checks.fixes_needed) {
            $('<p class="small"></p>')
                .text('Fix the problems marked in red first. Then you can save anyway, if this is right.')
                .appendTo($box);
        } else {
            $('<p class="small"></p>')
                .text("If it's right anyway, tick Save anyway and say why. It's recorded on the entry and on the Overrides report.")
                .appendTo($box);
            $('<label class="fin-inline-check"></label>')
                .append($('<input type="checkbox" value="on">').attr('name', name('confirm')))
                .append(' Save anyway')
                .appendTo($box);
            var $why = $('<div class="mb-3"></div>').appendTo($box);
            var id = 'id_' + name('reason');
            $('<label class="form-label">Why</label>').attr('for', id).appendTo($why);
            $('<input type="text" class="form-control" maxlength="500">')
                .attr({name: name('reason'), id: id}).val(checks.reason || '').appendTo($why);
            if (checks.missing_reason) {
                $why.addClass('lnl-has-error');
                $('<span class="form-text">Say why, to save anyway.</span>').appendTo($why);
            }
        }
        $form.prepend($box);
    }

    function updateCounts(delta) {
        var $count = $('.lnl-stat-value').first();
        var current = parseInt($count.text().replace(/[^0-9-]/g, ''), 10);
        if (!isNaN(current)) {
            var next = Math.max(0, current + delta);
            $count.text(next);
            $count.toggleClass('text-warning', next > 0).toggleClass('text-success', next === 0);
        }
    }

    $(document).on('submit', '.fin-queue-body form', function (event) {
        var $form = $(this);
        var $row = $form.closest('.fin-queue-row');
        var $submit = $form.find('button[type="submit"]');

        event.preventDefault();
        clearErrors($form);
        $submit.prop('disabled', true).addClass('fin-busy');

        $.ajax({
            url: $form.attr('action'),
            method: 'POST',
            data: $form.serialize(),
            headers: {'X-Requested-With': 'XMLHttpRequest'},
            timeout: ANSWER_MS
        }).done(function (data) {
            if (!data || !data.ok) {
                $submit.prop('disabled', false).removeClass('fin-busy');
                // The sign-in page, once the session has run out
                rowMessage($row, "That wasn't saved. Reload the page, sign in and try again.", 'error');
                return;
            }
            showChecks($form, null);
            if (data.done) {
                // Fully settled, so it has left the queue. Faded rather than
                // yanked, so the eye can follow what happened, and it stays
                // put while the undo window is open.
                var pk = $row.attr('id').replace('txn-', '');
                $row.addClass('fin-queue-done');
                // A match whose charge was more than was encumbered warns.
                rowMessage($row, data.message, data.warning ? 'warning' : 'success');
                updateCounts(-1);
                undoButton($row, pk);
                $(document).trigger('fin:row-done', [pk]);
            } else {
                // Settling part of a line leaves work behind, so the row stays and
                // says how much is still loose. A match's warning says it
                // already.
                $submit.prop('disabled', false).removeClass('fin-busy');
                if (data.warning) {
                    rowMessage($row, data.message, 'warning');
                } else {
                    rowMessage($row, data.message + ' ' + data.unallocated + ' left to settle.',
                               'success');
                }
                $form[0].reset();
            }
        }).fail(function (xhr) {
            $submit.prop('disabled', false).removeClass('fin-busy');
            var data = xhr.responseJSON;
            // Drawn again, or taken away once nothing trips a check.
            showChecks($form, data && data.checks);
            if (data && data.errors && !$.isEmptyObject(data.errors)) {
                showErrors($form, data.errors, data.reference || 'This line');
            } else if (data && data.checks) {
                rowMessage($row, (data.reference || 'This line') + ': see the box above.', 'warning');
            } else if (data && data.errors) {
                showErrors($form, data.errors, data.reference || 'This line');
            } else if (!xhr.status) {
                // Offline or too slow. Nothing typed in this row or the others is lost.
                rowMessage($row, NO_ANSWER, 'error');
            } else {
                rowMessage($row, (data && data.message) ||
                           'That could not be saved. Reload the page and try again.', 'error');
            }
        });
    });


    /* ---- Settle several at once --------------------------------------------
       The per-row form is right when the rows differ. When they do not (a
       dozen supply orders on one export, all Consumables out of Legacy) it
       asks the same two questions a dozen times. Selecting rows
       and answering once is the ledger's bulk bar, pointed at this page, and
       it behaves the same way down to the shift-click range select. */

    var $qbar = $('#fin-qbulk-bar');

    if ($qbar.length) {
        var $qcount = $('#fin-qbulk-count');
        var $qselected = $('#fin-qbulk-selected');
        var lastChecked = null;

        function checkedIds() {
            return $('.fin-queue-check:checked').map(function () { return this.value; }).get();
        }

        function refreshBulk() {
            var ids = checkedIds();
            $qcount.text(ids.length);
            $qselected.val(ids.join(','));
            $qbar.toggleClass('is-visible', ids.length > 0);
            $('.fin-queue-check').each(function () {
                $(this).closest('.fin-queue-row').toggleClass('fin-queue-selected', this.checked);
            });
        }

        $(document).on('click', '.fin-queue-check', function (e) {
            // Shift-click takes the run between the two, as the ledger does.
            if (e.shiftKey && lastChecked && lastChecked !== this) {
                var boxes = $('.fin-queue-check');
                var start = boxes.index(lastChecked);
                var end = boxes.index(this);
                var state = this.checked;
                boxes.slice(Math.min(start, end), Math.max(start, end) + 1)
                     .prop('checked', state);
            }
            lastChecked = this;
            refreshBulk();
        });

        $('#fin-qbulk-cancel').on('click', function () {
            $('.fin-queue-check').prop('checked', false);
            lastChecked = null;
            refreshBulk();
        });

        $('#fin-qbulk-form').on('submit', function () {
            $qselected.val(checkedIds().join(','));
        });

        // A row settled on its own leaves the queue, so its selection has to
        // go with it or the bar would keep counting a row that is not there.
        $(document).on('fin:row-done', function (event, pk) {
            $('#txn-' + pk).find('.fin-queue-check').prop('checked', false);
            refreshBulk();
        });

        refreshBulk();
    }

    /* ---- Auto-suggest badges ----------------------------------------------
       Most fields that offer a chip are a <select>: fund, spend category,
       funding request line, project. The one exception is "Incurred for
       event" on an expense, where a rental memo can only be *guessed* against
       an event: revenue's ISD memo names its event outright and is filled in
       server-side, so it never offers a chip.

       The event picker is an ajax-select widget, which keeps its value in a
       hidden input and shows the choice in an "on deck" box beside it. Setting
       the hidden input alone would save the event while showing nothing, so
       the chip goes through the widget's own didAddPopup hook, which does
       both. The chip targets the visible text box (the field's id_for_label);
       the hidden input is that id without "_text". */
    function escapeHtml(text) {
        return $('<div>').text(text).html();
    }

    $(document).on('click', '.fin-suggest', function () {
        var $badge = $(this);
        var targetId = $badge.data('target');
        var value = String($badge.data('value'));
        if (!targetId) { return; }

        var hiddenId = String(targetId).replace(/_text$/, '');
        if (hiddenId !== targetId && $('#' + hiddenId + '_on_deck').length) {
            // The label is injected into the deck as HTML by ajax_select.js.
            $('#' + hiddenId).trigger('didAddPopup',
                                      [value, escapeHtml(String($badge.data('label') || ''))]);
            $badge.addClass('fin-suggest-applied');
            return;
        }

        var $target = $('#' + targetId);
        if (!$target.length) { return; }

        $target.val(value).trigger('change');
        $badge.addClass('fin-suggest-applied');
    });
})(jQuery);
