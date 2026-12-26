# Accounts

People: the one `User` model for members and clients alike, Preferences, officer positions and photos, the member lists, the radio (MDC) lists and files (`mdc.py`), who is due a change of membership (`membership.py`), radios (`Radio`: LNL's own, checked out of the charger, and members') and their rules (`radios.py`), the Secretary's pages (`secretary.py`), the new member wizard (`onboarding.py`) and login. `docs/reference/accounts.rst` explains how each works. Any change updates it.

## Rules that are easy to break

- **Groups say who someone is.** Active, Officer, Associate, Away, Inactive and Alumni make an LNL member (`User.is_lnl`). Anyone in none of them is a client or unaffiliated. Which group is which is `GroupRole`, set in the admin and asked through `helpers/challenges.py`, so a group can be renamed freely, and one with a role can't be deleted. Never look a group up by its name.
- **Who comes off a role:** taking someone out of Officer ends their positions, their staff status and their place in exec's Slack channel.
- **The membership rules** (`membership.py`: how many events, meetings and weeks make someone Active or Inactive, which PIT and which kind of meeting) are `MembershipSettings`, one row in the admin. Read them with `MembershipSettings.load()` and never write a number in code or on a page. They only suggest; the Secretary decides.
- **Accounts are made automatically**, on the first WPI login (SAML) and when a people picker finds someone in the WPI directory (`lookups.UserLookup` falls back to `graph.search_or_create_users`). Adding a person by hand (`UserAddForm`) is for when that fails.
- **Who can edit what on a profile** is `forms.UserEditForm.FieldAccess`: the person themselves (unless `locked`), `accounts.change_user`, `change_membership` (groups, away date, officer title) and `edit_mdc` (radio ID and repeater guidelines answer). Someone with only the last two gets only those fields on someone else's profile. Keep new fields in one of those levels.
- **Only a superuser changes a username.** Whose email someone may change is `User.may_change_login`, asked by the profile form and the admin: that of a superuser, an officer, another staff account or anyone with an LNLDB password is theirs or a superuser's to change. A new way to change either asks it too.
- **Acting as someone is logged** in the admin's log when it begins and ends (`acting.py`).
- **A password is set only by the person or a superuser** (`User.may_set_password`), on the site and in the admin, and only a superuser uses the admin's *Add user*.
- **A WPI ID typed into any form goes through `graph.typed_wpi_id`**, which refuses one on another account. Someone fills in their own only while it is blank; changing one takes `change_user`.
- **An account made without a password gets an unusable one** (`make_password(None)`), never a blank one.
- **Nobody with crew history can be deleted in the admin** (`admin.who_crewed`). They are deactivated.
- **Don't register `User` with reversion.** Its versions would keep personal data and password hashes.
- **Nine digits:** a WPI ID someone types on the site has nine, checked as typed and only when it changed. The directory may hand over fewer, and the admin takes one.
- **Seeing another person's profile:** a member's needs `accounts.view_member`; a client's, or anyone else's, needs an object rule in `perms.py` (people who share an event, or a client, one step of associated clients and no more). An event the viewer only submitted counts while they are a member. `accounts.view_user` held globally opens every profile (`views.UserDetailView`).
- **Profile complete** (`User.is_complete`) is first name, last name and email. Class year is optional everywhere.
- **Preferences store what the page doesn't show directly.** The four always-sent event fields (`forms.EVENT_FIELDS_ALWAYS`) are added on save; report reminders and event changes can't be switched off (no "off" value); `meeting_invites` follows whether any meeting type is ticked or `meeting_invites_all` (every kind, new ones too). `theme` is no longer used but the column stays.
- **The MDC files are read by radio software.** CPS2 needs every column and both header rows (`mdc.XPR_CONTACT_COLUMNS`), and `User.mdc_name` and `Radio.mdc_name` keep only what the radios accept (`radio_chars`). LNL's own radios go in every MDC list and file after the members. Test any change against the file format in the reference page.
- **Who has a radio changes only through `radios.move`**, which logs it and checks the charger (a hand-off happens away from it, and checks nothing). The radio log (`RadioMove`) is never edited, and a radio it has can't be removed on Edit radios; deleting one in the admin takes its logs too, on purpose. LNL's radios have no owner, so only a newly missing radio is told, to the Repeater Manager group (`docs/plans/radios.md`, R3 and R9).
- **`Radio` holds members' radios too.** Anything about LNL's own radios (the MDC files and page, Edit radios, Checkout) asks for `Radio.objects.lnl()`; a member's radio has no MDC. A member radio's status and owner change only through `radios.add`, `ask_transfer`, `retire` and `decide`, which log each step. The admin can change either with no log, on purpose: it is the way through for a fix.
- **Ask `User.repeater_ok`, never the field**, for whether someone agreed to the repeater guidelines: agreed here and agreed on paper both count. Taking a radio out or being handed one needs it (`radios.may_hold`). *Revoked* is the Repeater Manager's answer: only someone else with `edit_mdc`, or a superuser, undoes it, so anything that records an answer goes through `radios.record_agreement`.
- **The attendance picker** (`AttendeeLookup`) matches real first and last names before nicknames (#1007). Don't merge it back into `UserLookup`.
- **A lookup channel refuses by raising.** `check_auth` must raise `PermissionDenied`; `ajax_select` throws away what it returns. The people pickers are for members (`lookups.require_member`). Whether Associates may use them is an open question, as is whether they may hold a radio. The Users picker also answers whoever is in charge of a client, because clients add their own people on their organization's edit page.
- **Nothing sends texts.** The Messages page and the code onboarding texted to check a phone number were removed and stay removed. `User.carrier` is unused, and no form shows it; its column stays.

## Old code

`ldap.py` only reads student IDs from the server's own accounts; the pickers use the Microsoft directory (`graph.py`).
