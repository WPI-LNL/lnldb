# A group's page in tabs, with its schedule, files, history and one survey

Status: **done.** Phases 1 to 4 built 2026-12-28. Reviewed by the maintainer 2026-12-28. Nothing open.

## What was asked

The maintainer (2026-12-28): a group's page should have the event page's Resources, Schedule and History, and a group should be able to have one survey instead of one per event. With real data a group's page has much more on it than a local copy shows, so it goes in tabs.

## Decisions

| # | Decision | Date |
|---|---|---|
| G1 | **The group page is in tabs**, named and drawn like the event page's: Detail, Schedule, Crew, Billing, Reports, Resources, Survey, History. A tab with nothing for the reader is left out, as on the event page. | 2026-12-28 |
| G2 | **Schedule** lists every event of the group with its times and occurrences, by day, read from the events. Changing times stays on each event. | 2026-12-28 |
| G3 | **History** is one timeline: the group's own changes (its saved versions) and every event's status changes, each saying which event. | 2026-12-28 |
| G4 | **Resources** has files on the group itself (a rider or stage plot for every night), and below them each event's files and pull list, read-only, each saying which event. | 2026-12-28 |
| G5 | **One survey for the whole group** is a box on the group, *One survey for the whole group*, ticked for new groups. Unticked, each event is surveyed as today. | 2026-12-28 |
| G6 | **Who gets it:** every different requester of the group's events, one email each, about the whole group, once its last event is over. | 2026-12-28 |
| G7 | **A group's files and pull list show on each of its events' Resources tab too,** marked as the group's, so whoever opens one night sees them. They are changed only on the group. | 2026-12-28 |
| G8 | **Ticking the box after some events were surveyed** warns first, saying which. Those keep their own surveys and answers; the rest are asked with the group, and a requester already sent one of the group's surveys isn't sent the group's too. Unticking it once the group's survey has gone also warns, and sends nothing more. | 2026-12-28 |
| G9 | **A group has its own pull list,** the gear its shared rig needs, ticked as pulled like an event's. Its lines are never priced: only a gear rental's are, and a group has no charges of its own. | 2026-12-28 |

## How

- **Tabs (G1):** the event page's tab row (`uglydetail.html`) and its way of remembering the open tab. One partial per tab, `partials/_group_tab_*.html`, as the event page has. Detail keeps the facts and the Events table.
- **Schedule (G2):** each event's `occurrences`, already prefetched on the group page, else the event's own start and end.
- **History (G3):** the group's versions (it is registered with django-reversion), and the `StatusChange` rows of its events, merged by time. One query each, so the page asks no more with more events (`assertQueriesHold`).
- **Files and the pull list on a group (G4, G7, G9):** `EventAttachment` gains a nullable `group`, its `event` becomes nullable, and a constraint keeps exactly one of the two. A group's file is sent by a view that checks the reader may open the group's page (`groups.can_open`), like an event's file. Adding one takes the site-wide `events.event_attachments` or being a crew chief on the group's crew. Duplicate copies them, as it copies an event's. `PullItem` gains `group` the same way, edited on a group pull list page like an event's, never priced (`pricing.py` and `analytics/charges.py` read only an event's lines, which has to be checked). An event's Resources tab lists its group's files and pull list under its own.
- **One survey (G5, G6):**
  - `EventGroup.one_survey` (default on) and `EventGroup.survey_sent`.
  - `SurveyResponse` gains a nullable `group`, its `event` becomes nullable, a constraint keeps exactly one, and one response per person and group.
  - The `send-surveys` job leaves out events of a group with the box ticked, and sends the group's once every event is over (or called off) and the last ended within the send window. It goes to each requester `surveys.asked` would ask for one of its events.
  - The questions are those of all its events together (`questions_for`), and the price question is left out only if every event is free.
  - Who may answer: any requester or client person of one of its events, or anyone with the group's emailed link.
  - Results count once for the group: the Surveys page and its response rate, the dashboard scores and analytics read group responses beside event ones. Each event's Survey tab says it was asked with its group and links there.

## Phases

1. **Tabs.** The page as it is, split into Detail, Crew, Billing and Reports. Nothing new on it.
2. **Schedule, History and the events' Resources.** Read-only, no model change.
3. **Files and a pull list on the group.** The model changes, adding and removing a group's files and pull list lines, the view that sends a file, Duplicate, and both shown on each event's Resources tab.
4. **One survey for the group.** The models, the job, answering, results, the Surveys page and the dashboard.

## Progress

- 2026-12-28: **Phase 1 built.** The group page is in tabs, Detail, Crew, Billing and Reports, one partial each (`partials/_group_tab_*.html`), with the event page's tab row and its memory of the open tab. Billing shows for whoever may make a quote or sees documents or costs; Crew for whoever may assign crew or when there is crew; Reports as before. Making a document, accepting a quote and saving the group's crew go back to their tab. The `#documents` anchor is gone, replaced by `#billing`, as on an event.
- 2026-12-28: **Phase 4 built.** `EventGroup.one_survey` (on) and `survey_sent`, and `SurveyResponse.group` (events 0118, checked forward and back on SQLite, a copy and MariaDB 10.5). Decided while building: a group's answers are kept on its last event not called off, with `group` set, rather than making `event` optional, so the Surveys page, its charts, analytics and anything that counts answers by event count the group once with no change; the response rate counts a group's unanswered events once. The rules are the `group_*` functions in `events/surveys.py`, the page `my:group-survey`, and the job sends it from `send-surveys`. An event's Survey row says *Will be asked with its group* or *Asked with its group*; once the group's survey has gone, unticking the box sends its events nothing (G8). The group's Survey tab reuses the event's partial, for an officer with the permission or a crew chief on its crew.
- 2026-12-28: **Phase 3 built.** `EventAttachment.group` and `PullItem.group` (events 0117, checked forward and back on SQLite, a copy and MariaDB 10.5; going back deletes a group's own rows), `event` optional, and a check that each row is on exactly one. Group files: `groups.edits_files`, `events:group-files` (the event's file form) and `events:group-attachment`, stored under `eventuploads/groups/<id>/`. Group pull list: `groups.keeps_pull_list`, the event's pull list views taking `group=True` at `groups/<id>/pull-list/...`, and the same partials with `pull_group`. Each event's Resources tab lists its group's files and gear read only. Duplicate copies both when it copies files, the lines unticked. Decided while building: a group's pull list has no *Copy from another event* (an event's still has); saving a group's files tells nobody, since its crew sees them on each event.
- 2026-12-28: **Phase 2 built.** Schedule (`groups.schedule`: each event's occurrences, or the event itself, by day; a list only, without the event page's hour grid; an event whose time isn't known and has no parts is left to the Events table), Resources (`groups.resources`: the events' files and pull list lines, read only, each linking to its event) and History (`groups.history`: the group's versions and its events' status changes, newest first; notes and comments only with `events.event_view_sensitive`, as on an event). Tab order is the event page's. The page asks no more as the group grows (`assertQueriesHold`).
- 2026-12-28: **Review after the merge.** A group with files or a pull list of its own can't be deleted until they are gone (`KEPT_BY`); Duplicate keeps *One survey for the whole group* as it was; Schedule leaves out events called off; an event taken out of a group whose survey went out is marked surveyed, so its requester isn't asked twice. Tests in `test_groups.py` and `test_surveys.py`. Open: an event added after the group's survey went out (refuse or warn), and whether groups made before 0118 start with the box ticked.
- 2026-12-28: **The maintainer's answers, built:** an event added after the group's survey went out is allowed, with a warning (`groups.survey_gone`); groups made before 0118 whose survey hasn't gone start with the box off (events 0125). A group's crew chief report is read only by its author and those who see every event in the group (`reports.readable`).
- 2026-12-28: **After testing groups end to end** (`events/tests/test_together.py`): a group's crew change no longer reaches an event that left the group. **The maintainer's answers, built:** a canceled night that is reopened keeps its crew, and its Crew tab and Reopen warn that it differs from the group's (`crew.out_of_step`), and a row changed by hand on the night's Edit crew is untied from the group so it isn't warned of; Duplicate on one night offers *Put the copies in <group>*, ticked at first; moving a whole group stays one event at a time.
