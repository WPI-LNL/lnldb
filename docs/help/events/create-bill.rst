====================================
Generate and Send a Bill (Treasurer)
====================================

Make an event's bill from what the LNLDB knows about it, and email it to the client to ask for their Workday worktag.

.. seealso::
    The finance app's :doc:`Billing page </help/finance/billing>` lists every event waiting to be billed, and every
    bill at the step it is waiting on, from sending it to closing the event. Once an event is reviewed, the top of its
    `Billing` tab shows the next step.


Generate an Invoice
-------------------

Once an event has been reviewed, open its `Billing` tab and click `Download invoice`. To send a price before the event,
see :doc:`quotes`.

-----

Billing a Client
----------------

.. caution::
    **Permission Required:** Send bills and mark event paid

    No `Create bill` button? Your role doesn't let you bill events.


Create and Send a Bill
^^^^^^^^^^^^^^^^^^^^^^

.. note::
    An event is billed only once it's reviewed. If it still says `Happened`, ask whoever reviews it.

#. Click `Create bill` on the event page. It shows once the event is reviewed, and not for an event on a multi-bill,
   which is billed there, or in a group, which is billed from the group's page.
#. Check the date billed and the amount. They start as today and the total from the `Price breakdown`.
#. Click `Save and make email` to email the client for their worktag, or `Save and return` to send nothing yet.
#. The email page fills in a subject and a message you can change. `User recipients` are people to send it to, and
   `Client recipients` the client's exec board aliases. Click `Send email`. The bill goes with it as an attachment.
   The attached bill shows what the event comes to now, so the page warns you if that isn't the amount you billed.


When the Client Sends Their Worktag
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

When the client fills in the payment form from the email, the Treasurer gets a
`Worktag Received: <event name>` email listing the funding source, worktag and any comments. The event is then ready
for you to create the Internal Service Delivery in Workday.

If the client goes back and changes what they sent, you get a `Workday info changed` email listing exactly what
changed, old value to new. The form locks once the ISD is recorded on the finance Billing page.

If the client replies with the worktag by email instead, record it yourself with `Enter worktag` on the Billing page.

The client's form is pre-filled with the funding source and worktag they used last, so a returning client usually only
has to check it and submit.


Updating a Bill
^^^^^^^^^^^^^^^

To change a bill, click `Edit` beside it, change the amount and click `Save changes`. Whether the bill is
paid is not changed here; see below.


Mark a Bill as Paid
^^^^^^^^^^^^^^^^^^^

Most bills are marked paid in the finance queue, as the payment from Workday that covers them is settled. See
:doc:`/help/finance/billing`.

Otherwise, click `Mark paid…` beside the bill on the `Billing` tab. The button is also in the Tasks column of
`Events` > `Open`. It opens a form asking the day the bill was paid. If no
payment received in Workday covers the bill, it also asks how it was paid, such as a check or cash.

`Last Modified: December 25, 2026`
