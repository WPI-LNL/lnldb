======================
Create / Edit an Event
======================

The event editor is how LNL members make and edit events in the LNLDB, with every detail, including the internal
ones clients don't see.

-----

Using the Event Editor
----------------------

To access the event editor, start from the `LNLDB <https://lnl.wpi.edu/db/>`_, then select `Events` in the
navigation bar and click `Add event` on the right.

The editor is one page, in the order a request usually comes in. The list at the left jumps to each part, and if
something needs fixing when you save, it says which part it is in. Check the help text under each box for what it does.

#. **Event:** The name, the kind of event, and whether the client has asked for it yet or LNL only expects them to. An
   event in a group or a program says so here. The description is what the client asked for, in their words.
#. **When and where:** The start, end and location. Changing the start date moves the end date with it. If only the
   date is known, tick `Time not known yet`; pages then show the date with "time TBD". Fill in `Setup complete by` only
   when the client gave a real deadline. Plan LNL's own setup as an occurrence named "Setup" on the event's `Schedule`
   tab, so setup crew can check in to it. The 25Live reference code is on the event's 25Live page. A day more than two
   years ahead or more than a year back is asked about first; if it is right, click the button again. Moving an event to
   another day later on takes its occurrences and its crew's call times along, and its crew are told. Check the
   `Schedule` tab if only part of it moved.
#. **People:** The *requester* is the one person LNL talks to about the event, and the client emails go to them. The
   *clients* are the organizations it is for. The *LNL contact* is responsible for it overall; left empty, a new event
   gets the one its program or kind names. Type a name in a box and pick it from the results. A box that takes one name
   shows it in the box, with an × to change it; *Clients* takes several, each shown above the box with its own ×. If the
   requester isn't a member of one of the clients, you are asked after saving whether to add them. Only do that for
   someone who should see that client's events and billing. Under the clients, each one's details on file are shown, and
   the payer's too: its email, owner, phone and worktag. Check them with the client while you have them, and
   use `Edit client` (it opens in a new tab) to fix anything; the panel catches up when you come back.
#. **Billing:** On a new event this is folded under one line saying what it will use, because the usual choices are
   nearly always right. Click `Change` to open it. The *payer* is the organization that is billed, which can be
   different from the clients; left empty, a new event gets the payer its program or kind names, if there is one.
#. **Visibility and notes:** Who can see the event, whether the requester gets the survey afterwards, and internal notes
   the client never sees.

Click `Add event` (or `Save changes` when editing) at the bottom of the screen. A new event then goes on to its
services page, where you choose what LNL is providing (see "Services and extras" below). Services aren't on the edit
page: change them with `Edit services` on the event's `Services` tab.

-----

Services and extras
-------------------

.. caution::
    **Permission Required:** Add charges and change event type (Officers and Crew Chiefs)

    Choosing services and extras takes permission to adjust event charges, which officers and the event's crew chiefs
    have. Anyone who can edit the event's text, its client included, can answer each service's questions.

On the event page, open the `Services` tab and click `Edit services`. There is a box for each category, such as
Lighting and Sound, listed at the left so you can jump to one, with:

- each service booked in it, which you can change to another in the same category (say, a bigger sound package) or
  take off with the × at its end (it stays, faded, until you save, and the × becomes a button to keep it), with the
  answers to its questions, such as how many microphones, and notes for anything else. When a
  category has more than one, drag them by the handle at the left, or use the up and down arrow keys on it, to put them
  in the order quotes and bills list them;
- a button that adds a service in that category, such as `Add a lighting service`. Its questions show once you save;
- the category's extras, such as an extra wireless mic, folded under one line that says how many are booked. Click
  `Show`, then type how many of each, or tick it.

Changing a service to another moves what was said about the old one into its notes, since the questions are different.

-----

Add One-Off Charges
-------------------

.. caution::
    **Permission Required:** Add charges and change event type (Officers and Crew Chiefs)

    To add extras or one-off charges to an event, you must have been assigned a role that gives you permission
    to adjust event charges. By default, only Officers and the event Crew Chiefs will have this permission.

These are usually specific or custom charges that need to be added to a client's bill. To add one of these charges,
go to the `Billing` tab, then click `Edit one-off charges`. Once the event is reviewed for billing, the Treasurer is
emailed when its charges change.

Rain Plans and Other Places
---------------------------

The `Schedule` tab shows the event's start and end, then its occurrences (setup, each show, strike) hour by hour, one column
for each day it runs. An occurrence held somewhere else names its place, and the gray shading behind the occurrences is the event
itself. `Week` and `Month` show the whole week or month around it, and the arrows move on when it runs longer than a
week. On a phone, and when you print the page, the occurrences are listed day by day instead.

On the event's `Schedule` tab, click `Edit other places` to add a rain location, or where load-in or storage is. If it
rains, `Call the rain plan` moves the event there: every page and calendar follows, and the crew and the VP are told. The
client isn't, so tell them yourself. Officers and the event's LNL contact can call it, and call it off again.

-----

LNL's Own Events
----------------

Tick `LNL's own event` when LNL is putting something on itself, such as a weekend film. Nobody is billed, whatever
client the event is on. It can't be ticked once the event has a bill.

`Last Modified: December 27, 2026`
