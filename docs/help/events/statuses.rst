==============
Event Statuses
==============

Every event has one status. It says how committed both sides are, and it decides what can be done next. The blue button
at the top of an event's page is the usual next step; the others, such as `The client has asked`, are under `More`.

======================  ==============================================================  ===============================
Status                  What it means                                                   What usually happens next
======================  ==============================================================  ===============================
Expected                We know it is coming, but the client hasn't asked yet           `The client has asked`
Requested               The client has asked and LNL hasn't answered                    `Accept`, `Confirm` or `Decline`
Accepted                LNL will do it; the client hasn't committed                     `Confirm`
Confirmed               Both sides are committed. Members can now see it                Nothing, until it is over
Happened                It is over. The site sets this by itself                        `Review for billing`
Reviewed                The price has been checked. The Treasurer bills it              The Treasurer closes it once paid
Closed                  Finished and locked, except reports, hours and checking out     Nothing
Declined                LNL said no                                                     Nothing
Canceled                Either side called it off                                       Nothing
======================  ==============================================================  ===============================

Once an event that can be billed is reviewed, the site says where its bill is instead of *Reviewed*: *To Be Billed*,
*Awaiting Payment*, *Paid* or *No Bill Needed*.

Who can see it
--------------

Until an event is confirmed, only officers and the people tied to it (its contact, its client and its crew) can see it.
Confirming shows it to whoever events of its kind are for: a normal event or a film goes on the public calendar, and a
rental or a training shows to members. To keep one hidden, tick `Keep it hidden for now` while confirming, or choose
who can see it on the event's `Edit` page at any time. Once an officer chooses, it stays that way.

Who is told
-----------

- The VP list hears when an event is confirmed or canceled.
- Everyone on the crew or signed up hears when an event is canceled or declined, and if it's back on.
- The client is never emailed by the site about a confirmation, a decline or a cancellation. Tell them yourself, so they
  hear it from a person.
- The VP list also hears at once when someone changes an event's times, place or charges. Every other edit comes in one
  email the next morning. Nobody is emailed about their own edit.
- If you're on an event's crew and want to hear about every change of status, tick `Status` under event changes in your
  preferences.

Warnings and reasons
--------------------

The site warns you about things that look wrong, such as confirming an event with no client, but it never stops you.
Some warnings ask for a reason. It is kept in the status log on the event's `History` tab, with what you were warned
about, who did it and when.

Closing an event whose bill isn't paid is one of them. The Treasurer normally closes events from the Billing page once
they're paid, and the site closes the ones with nothing to bill.

A closed event takes no more changes, but people can still enter hours, write reports and check out. Nobody can sign up or
check in.

Canceling, declining and reopening
-----------------------------------

- **Decline** is for saying no to a *Requested* event, before LNL has said yes. After that, use `Cancel event`, which
  asks who called it off.
- Only an officer can cancel an event, until it is marked *Happened*. From then on, choose `More` > `Back to confirmed`
  first. A client who wants theirs called off asks LNL.
- Everyone on the crew or signed up is told when an event is canceled or declined, and again if it is reopened, by
  email or Slack as
  they picked in their preferences.
- A canceled event leaves the public calendar. Members still see it on theirs, marked *Canceled*, and `Events` > `Called
  off` lists them with the declined ones.
- **Reopen** puts an event back to the status it had, or an earlier one if you pick it.
- If a canceled event still owes something, such as a rental that was already paid for, use `Bill cancellation costs`.

Events LNL isn't doing after all
--------------------------------

If a client hires someone else but the event still happens, choose `Not ours, keep on calendar` instead of canceling.
Members still see it on their calendar, it drops off the crew, billing and request lists, and next year's search finds it
with your reason. If it's LNL's after all, change its kind back on the `Edit` page.

For something LNL was never going to do but members should know about, make a new event and pick *Placeholder* as its
kind. It's on the members' calendar straight away.

Reviewing
---------

Reviewing is the check on the price. If the event comes to $0, the page says so: it will be marked *No bill needed* and
closed without going to the Treasurer. Fix the services first if that isn't right. A wrong review can be undone with
`Undo the review` until there is a bill.

An event in a group is reviewed with the rest of its group, from the group's page. The event's own review page links
there.

Each Monday morning the VP's list is emailed the events that are over and still waiting for review, the longest over
first. Nothing is sent when none are waiting.
