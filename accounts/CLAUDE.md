# Accounts

People: the one `User` model for members and clients alike, Preferences, officer positions and photos, the member lists, the radio (MDC) lists and files (`mdc.py`), who is due a change of membership (`membership.py`), radios (`Radio`: LNL's own, checked out of the charger, and members') and their rules (`radios.py`), the Secretary's pages (`secretary.py`), the new member wizard (`onboarding.py`) and login. `docs/reference/accounts.rst` explains how each works. Any change updates it.

## Rules that are easy to break

- **Groups say who someone is.** Active, Officer, Associate, Away, Inactive and Alumni make an LNL member (`User.is_lnl`). Anyone in none of them is a client or unaffiliated. The group names are written in code (`is_lnl`, `group_str`, the lookups, `data/search.py`), so renaming a group in the admin breaks them.
- **Accounts are made automatically**, on the first WPI login (SAML) and when a people picker finds someone in the WPI directory (`lookups.UserLookup` falls back to `graph.search_or_create_users`). Adding a person by hand (`UserAddForm`) is for when that fails.
- **Who can edit what on a profile** is `forms.UserEditForm.FieldAccess`: the person themselves (unless `locked`), `accounts.change_user`, `change_membership` (groups, away date, officer title) and `edit_mdc` (radio ID and repeater guidelines answer). Someone with only the last two gets only those fields on someone else's profile. Keep new fields in one of those levels.
- **Whose username, email or password someone may change** is `User.may_change_login`, asked by the profile form and the admin: a superuser's, an officer's or another staff account's is theirs or a superuser's to change. A new way to change any of the three asks it too.
- **A WPI ID typed into any form goes through `graph.typed_wpi_id`**, which refuses one on another account. Someone fills in their own only while it is blank; changing one takes `change_user`.
- **An account made without a password gets an unusable one** (`make_password(None)`), never a blank one.
- **Seeing another person's profile:** a member's needs `accounts.view_member`; a client's, or anyone else's, needs an object rule in `perms.py` (people who share an event, or a client, one step of associated clients and no more). `accounts.view_user` held globally opens every profile (`views.UserDetailView`).
- **Profile complete** (`User.is_complete`) is first name, last name and email. Class year is optional everywhere.
- **Preferences store what the page doesn't show directly.** The four always-sent event fields (`forms.EVENT_FIELDS_ALWAYS`) are added on save; report reminders and event changes can't be switched off (no "off" value); `meeting_invites` follows whether any meeting type is ticked or `meeting_invites_all` (every kind, new ones too). `theme` is no longer used but the column stays.
- **The MDC files are read by radio software.** CPS2 needs every column and both header rows (`mdc.XPR_CONTACT_COLUMNS`), and `User.mdc_name` and `Radio.mdc_name` keep only what the radios accept (`radio_chars`). LNL's own radios go in every MDC list and file after the members. Test any change against the file format in the reference page.
- **Who has a radio changes only through `radios.move`**, which logs it and checks the charger. The radio log (`RadioMove`) is never edited, and a radio it has can't be removed on Edit radios; deleting one in the admin takes its logs too, on purpose. LNL's radios have no owner, so only a newly missing radio is told, to the Repeater Manager group (`docs/plans/radios.md`, R3 and R9).
- **`Radio` holds members' radios too.** Anything about LNL's own radios (the MDC files and page, Edit radios, Checkout) asks for `Radio.objects.lnl()`; a member's radio has no MDC. A member radio's status and owner change only through `radios.add`, `ask_transfer`, `retire` and `decide`, which log each step.
- **Ask `User.repeater_ok`, never the field**, for whether someone agreed to the repeater guidelines: agreed here and agreed on paper both count. Taking a radio out or being handed one needs it (`radios.may_hold`).
- **The attendance picker** (`AttendeeLookup`) matches real first and last names before nicknames (#1007). Don't merge it back into `UserLookup`.
- **A lookup channel refuses by raising.** `check_auth` must raise `PermissionDenied`; `ajax_select` throws away what it returns. The people pickers are for members (`lookups.require_member`). The Users picker also answers whoever is in charge of a client, because clients add their own people on their organization's edit page.
- **Nothing sends texts.** The Messages page and the code onboarding texted to check a phone number were removed and stay removed. `User.carrier` is unused, and no form shows it; its column stays.

## Old code

The watson registration in `apps.py` is unused (site search is `data/search.py`). `ldap.py` only reads student IDs from the server's own accounts; the pickers use the Microsoft directory (`graph.py`).
