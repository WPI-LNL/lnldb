"""
Import real events from the production LNLDB so revenue linking can be tested
against real event names.

Why
---

Whether :func:`finance.suggestions.suggest_linked_event` finds the event a memo
names can only be measured against real names. Matching is ``iexact`` with
nothing fuzzy (a filled box is one nobody reads again), so what matters is how
a show's name in a Workday memo differs from the event's name here, and that
can't be invented.

Where the data comes from
-------------------------

Two sources; the default needs no server access:

* **The public API** (``/api/v1/events``). Anonymous (``EventViewSet`` sets
  ``authentication_classes = []`` and the project has no default permission
  class) and limited to events marked Public and not called off
  (``events.visibility.public``). It gives the name, description, dates and
  location: enough for the memo lookup, not for
  :func:`finance.models.client_type_for`, which reads a client's category and
  ``workday_fund``.

  With no date filter the endpoint gives only events not over and not yet
  reviewed, so this command always sends a window.

* **A ``dumpdata`` export** from the server, via ``--file``. It also has the
  billing org and Workday fund, but it is a dump of live records, so only
  events anyone may see come in (Public, and not a test: :func:`_hidden`),
  ``internal_notes`` is not copied, and every user foreign key points at one
  local account. No production user rows are read or written.

Usage::

    python manage.py import_real_events --fiscal-year 2026
    python manage.py import_real_events --file events_prod.json
    python manage.py import_real_events --clear             # remove them again
    python manage.py import_real_events --clear --create    # rebuild
    python manage.py import_real_events -y 2026 --dry-run   # look, write nothing

Every event written is tagged in ``internal_notes`` with :data:`IMPORT_MARKER`
plus the source event's id, so a second run writes nothing new, and
``--clear`` matches on it (a client it makes carries the bare marker in its
notes). The events are of the default kind, not a test kind, because
:class:`finance.lookups.EventLookup` leaves out kinds that do not count in the
stats.
"""
import datetime
import json
import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from events.models import (BaseEvent, Building, Event2019, EventKind, Location, Organization,
                           ServiceInstance)
from events.visibility import Visibility
from events.states import NOT_OFF, OFF, State
from finance.models import (ParsedTransaction, WorkdayTransaction, current_fiscal_year,
                            fiscal_year_bounds)
from finance.suggestions import event_name_from_transaction

#: Written into ``internal_notes`` on every row this command creates, followed
#: by ``id=<source pk>``. ``--clear`` matches the bare marker; the marker with
#: an id stops a second run importing an event again.
IMPORT_MARKER = '[lnldb-import:real-events]'


def imported_as(source_id):
    """ The pks of the events here that this command made from the source's event ``source_id``. """
    marker = '%s id=%s' % (IMPORT_MARKER, source_id)
    # The whole number: event 12's marker is also the start of event 123's.
    whole = re.compile(re.escape(marker) + r'(?!\d)')
    return [pk for pk, notes in BaseEvent.objects.non_polymorphic().filter(internal_notes__contains=marker)
            .order_by('pk').values_list('pk', 'internal_notes') if whole.search(notes)]


#: Where the production site is. ``--url`` points at another copy instead.
DEFAULT_BASE_URL = 'https://lnl.wpi.edu'

#: A :class:`~events.models.Location` needs a building, so a room not found
#: here goes under this one, where it is easy to find and remove.
IMPORTED_BUILDING = ('Imported', 'IMP')


def _hidden(fields, kinds):
    """
    Whether a dumped event stays out of a development database: anything but a
    Public event, and any test. ``kinds`` is the dump's event kinds by id.

    A dump from before events had a visibility has ``sensitive``,
    ``test_event`` and ``approved`` instead, and what became Public was an
    approved event that was neither of the first two. A row that says neither
    way is left out too: what can't be told to be public isn't taken to be.
    """
    if 'visibility' in fields:
        return (fields['visibility'] != Visibility.PUBLIC
                or (kinds.get(fields.get('kind')) or {}).get('purpose') == EventKind.Purpose.TEST)
    return (fields.get('sensitive') is not False or bool(fields.get('test_event'))
            or fields.get('approved') is False)


def _called_off(fields):
    """ Whether a dumped event was canceled or declined, in today's fields or the older ``cancelled``. """
    return fields.get('state') in OFF or bool(fields.get('costs_billed')) or bool(fields.get('cancelled'))


class Command(BaseCommand):
    """ Pull real events into a development database, or take them back out. """

    help = ('Import real events from the production LNLDB (public API by default) so '
            'the finance revenue-to-event linking can be tested against real names.')

    def add_arguments(self, parser):
        parser.add_argument(
            '--fiscal-year', '-y', type=int, nargs='+', metavar='FY',
            help='Fiscal year(s) to fetch, e.g. "-y 2026" or "-y 2025 2026". '
                 'Defaults to the current fiscal year.')
        parser.add_argument(
            '--start', help='Start of the window as YYYY-MM-DD, overriding --fiscal-year.')
        parser.add_argument(
            '--end', help='End of the window as YYYY-MM-DD, overriding --fiscal-year.')
        parser.add_argument(
            '--file', help='Read events from a JSON file instead of the API. Accepts '
                           'either the API response shape or a dumpdata export.')
        parser.add_argument(
            '--url', default=DEFAULT_BASE_URL,
            help='Base URL of the instance to read from (default %s).' % DEFAULT_BASE_URL)
        parser.add_argument(
            '--user', help='Username to record as the submitter. Defaults to a superuser.')
        parser.add_argument(
            '--clear', action='store_true',
            help='Remove everything a previous run of this command created.')
        parser.add_argument(
            '--create', action='store_true',
            help='Import the events. Implied unless --clear is given on its own.')
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Report what would be imported without writing anything.')
        parser.add_argument(
            '--timeout', type=int, default=30, help='API timeout in seconds (default 30).')

    def handle(self, *args, **options):
        """ Clear, import, or both, inside one transaction. Only on a development copy. """
        if not settings.DEBUG:
            raise CommandError("This fills a development copy with production's public events. DEBUG is off, so this may be "
                               "production itself.")
        do_clear = options['clear']
        do_create = options['create'] or not do_clear
        dry_run = options['dry_run']

        with transaction.atomic():
            if do_clear:
                self._clear(dry_run)
            if do_create:
                rows = self._collect(options)
                self._import(rows, options, dry_run)
            self._report_match_rate()
            if dry_run:
                # Everything above ran for its output; none of it should land.
                transaction.set_rollback(True)
                self.stdout.write(self.style.WARNING('Dry run: nothing was written.'))

    # -----------------------------------------------------------------------
    # Sources
    # -----------------------------------------------------------------------
    def _collect(self, options):
        """ Normalized event dicts from whichever source was asked for. """
        if options['file']:
            return self._from_file(options['file'])
        return self._from_api(options)

    def _window(self, options):
        """
        The ``(start, end)`` datetimes to ask the API for.

        Fiscal years go through :func:`finance.models.fiscal_year_bounds`,
        since where a year starts is a setting.
        """
        if options['start'] or options['end']:
            if not (options['start'] and options['end']):
                raise CommandError('--start and --end must be given together.')
            first = self._parse_date(options['start'])
            last = self._parse_date(options['end'])
        else:
            years = options['fiscal_year'] or [current_fiscal_year()]
            bounds = [fiscal_year_bounds(year) for year in years]
            first = min(bound[0] for bound in bounds)
            last = max(bound[1] for bound in bounds)

        start = timezone.make_aware(datetime.datetime.combine(first, datetime.time.min))
        end = timezone.make_aware(datetime.datetime.combine(last, datetime.time.max))
        return start, end

    @staticmethod
    def _parse_date(text):
        """ ``YYYY-MM-DD`` to a date, with a message that says what was wrong. """
        try:
            return datetime.datetime.strptime(text, '%Y-%m-%d').date()
        except ValueError:
            raise CommandError('Dates must be YYYY-MM-DD; got "%s".' % text) from None

    def _from_api(self, options):
        """
        Fetch the window from ``/api/v1/events``.

        A 204 means the endpoint matched nothing. It has no body to read as
        JSON, so the status code is checked first.
        """
        import requests

        start, end = self._window(options)
        url = options['url'].rstrip('/') + '/api/v1/events'
        params = {'start': start.isoformat(), 'end': end.isoformat()}
        self.stdout.write('Fetching events from %s (%s to %s)...'
                          % (url, start.date(), end.date()))
        try:
            response = requests.get(url, params=params, timeout=options['timeout'])
        except Exception as error:
            raise CommandError('Could not reach %s: %s' % (url, error)) from error

        if response.status_code == 204:
            return []
        if response.status_code != 200:
            raise CommandError('%s returned HTTP %s.' % (url, response.status_code))
        try:
            payload = response.json()
        except ValueError:
            raise CommandError('%s did not return JSON. Is the URL right?' % url) from None
        if not isinstance(payload, list):
            return []
        return [self._from_api_row(row) for row in payload]

    @staticmethod
    def _from_api_row(row):
        """
        One API record in the shape :meth:`_import` expects.

        The serializer has seven fields, so the billing org and the Workday
        fund are left empty, not guessed. An event with no org counts as
        neither a student org nor a department.
        """
        return {
            'source_id': row.get('id'),
            'event_name': (row.get('event_name') or '').strip(),
            'description': row.get('description') or '',
            'location_name': (row.get('location') or '').strip(),
            'datetime_start': parse_datetime(row.get('datetime_start') or ''),
            'datetime_end': parse_datetime(row.get('datetime_end') or ''),
            'datetime_setup_complete': None,
            'org_name': None,
            'workday_fund': None,
            'cancelled': False,
        }

    def _from_file(self, path):
        """ Read either export shape out of ``path``. """
        try:
            with open(path, encoding='utf-8') as handle:
                payload = json.load(handle)
        except OSError as error:
            raise CommandError('Could not read %s: %s' % (path, error)) from error
        except ValueError as error:
            raise CommandError('%s is not valid JSON: %s' % (path, error)) from error

        if not isinstance(payload, list):
            raise CommandError('%s should contain a list of events.' % path)
        if payload and isinstance(payload[0], dict) and 'model' in payload[0]:
            return self._from_dumpdata(payload)
        return [self._from_api_row(row) for row in payload]

    def _from_dumpdata(self, payload):
        """
        Flatten a ``dumpdata`` export into the same normalized dicts.

        ``BaseEvent`` uses multi-table inheritance, so an export has two rows
        per event: ``events.baseevent`` with the name, dates and location, and
        ``events.event2019`` with the Workday fund. They are joined on the
        primary key, and an export missing either half is reported.

        Locations and organizations are looked up in the same file, because
        neither model has a natural key and their primary keys mean nothing in
        this database.
        """
        by_model = {}
        for row in payload:
            by_model.setdefault(row.get('model'), {})[row.get('pk')] = row.get('fields', {})

        base = by_model.get('events.baseevent', {})
        extra = by_model.get('events.event2019', {})
        locations = by_model.get('events.location', {})
        orgs = by_model.get('events.organization', {})
        kinds = by_model.get('events.eventkind', {})
        if not base:
            raise CommandError(
                'No events.baseevent rows in that file. A complete export needs both '
                '"events.BaseEvent" and "events.Event2019": dumping either one alone '
                'gives you half of each event.')
        if not extra:
            self.stdout.write(self.style.WARNING(
                'No events.event2019 rows in that file, so no Workday funds will be '
                'imported and the client-type split stays untested.'))

        rows = []
        skipped_sensitive = 0
        for pk, fields in base.items():
            # The privacy filter for this source: an event not everyone may
            # know about stays out of a development database.
            if _hidden(fields, kinds):
                skipped_sensitive += 1
                continue
            location = locations.get(fields.get('location')) or {}
            org = orgs.get(fields.get('billing_org')) or {}
            rows.append({
                'source_id': pk,
                'event_name': (fields.get('event_name') or '').strip(),
                'description': fields.get('description') or '',
                'location_name': (location.get('name') or '').strip(),
                'datetime_start': parse_datetime(fields.get('datetime_start') or ''),
                'datetime_end': parse_datetime(fields.get('datetime_end') or ''),
                'datetime_setup_complete': parse_datetime(
                    fields.get('datetime_setup_complete') or ''),
                'org_name': (org.get('name') or '').strip() or None,
                # The event's own fund before the org's, the order
                # client_type_for reads them in (after a category, which an
                # import has none of).
                'workday_fund': ((extra.get(pk) or {}).get('workday_fund')
                                 or org.get('workday_fund')),
                'cancelled': _called_off(fields),
            })

        if skipped_sensitive:
            self.stdout.write(self.style.WARNING(
                'Skipped %d event(s) that are not public, or are tests.' % skipped_sensitive))
        return rows

    # -----------------------------------------------------------------------
    # Import
    # -----------------------------------------------------------------------
    def _import(self, rows, options, dry_run):
        """ Write one event per source row, skipping any already imported. """
        usable = [row for row in rows
                  if row['event_name'] and row['datetime_start'] and row['datetime_end']]
        malformed = len(rows) - len(usable)
        if not usable:
            self.stdout.write(self.style.WARNING(
                'Nothing to import. If you read from the API, check the date window: '
                'without one it only returns upcoming events.'))
            return

        user = self._pick_user(options['user'])
        created = 0
        existing = 0
        for row in usable:
            marker = '%s id=%s' % (IMPORT_MARKER, row['source_id'])
            if imported_as(row['source_id']):
                existing += 1
                continue
            if not dry_run:
                self._create_event(row, user, marker)
            created += 1

        self.stdout.write(self.style.SUCCESS(
            'Imported %d real event(s) (%d already present%s).'
            % (created, existing, ', %d unusable' % malformed if malformed else '')))

    def _create_event(self, row, user, marker):
        """
        Write one event, its location, and its billing org if we know one.

        Every user foreign key points at ``user``, so no production user rows
        are copied into a development database; nothing in finance reads them.
        """
        org = self._organization(row['org_name'], row['workday_fund'], user)
        start = row['datetime_start']
        setup = row['datetime_setup_complete'] or (start - datetime.timedelta(hours=2))
        past = row['datetime_end'] < timezone.now()

        event = Event2019.objects.create(
            event_name=row['event_name'][:128],
            submitted_by=user,
            submitted_ip='127.0.0.1',
            location=self._location(row['location_name']),
            billing_org=org,
            datetime_setup_complete=setup,
            datetime_start=start,
            datetime_end=row['datetime_end'],
            description=row['description'],
            # The marker replaces the real notes, which the client should never
            # see and which stay on the server.
            internal_notes=marker,
            workday_fund=row['workday_fund'],
            state=(State.CANCELLED if row['cancelled'] else State.CLOSED if past else State.CONFIRMED),
            visibility=Visibility.PUBLIC,
        )
        if org:
            event.org.add(org)
        return event

    def _pick_user(self, username):
        """ Somebody local to hang every user foreign key off. """
        User = get_user_model()
        if username:
            user = User.objects.filter(username=username).first()
            if user is None:
                raise CommandError('No user named "%s" in this database.' % username)
            return user
        user = User.objects.filter(is_superuser=True).first() or User.objects.first()
        if user is None:
            raise CommandError(
                'No users exist, and an event needs a submitter. '
                'Create one with `manage.py createsuperuser` first.')
        return user

    def _location(self, name):
        """
        The local room of that name, or a new one under the Imported building.

        Matched case-insensitively on the name alone, since the API gives no
        building: wrong only where two buildings have rooms of the same name,
        and nothing in finance reads the location.
        """
        if name:
            match = Location.objects.filter(name__iexact=name).first()
            if match:
                return match
        building, _ = Building.objects.get_or_create(
            name=IMPORTED_BUILDING[0], defaults={'shortname': IMPORTED_BUILDING[1]})
        return Location.objects.create(
            name=(name or 'Unknown')[:64], building=building, show_in_wo_form=False)

    def _organization(self, name, workday_fund, user):
        """
        The client of that name, created if we have not seen it before.

        Orgs are imported for ``workday_fund``, which
        :func:`finance.models.client_type_for` reads to call a payer with no
        category a student organization or a department. An existing org keeps
        the fund it has, since a local edit is more likely right.
        """
        if not name:
            return None
        org, created = Organization.objects.get_or_create(
            name=name[:128],
            defaults={
                'shortname': name[:8],
                'phone': '',
                'user_in_charge': user,
                'workday_fund': workday_fund,
                'notes': IMPORT_MARKER,
            })
        if created:
            org.associated_users.add(user)
        elif workday_fund and org.workday_fund is None:
            org.workday_fund = workday_fund
            org.save(update_fields=['workday_fund'])
        return org

    # -----------------------------------------------------------------------
    # Removal
    # -----------------------------------------------------------------------
    def _clear(self, dry_run):
        """
        Delete every row a previous run created, except those now in use.

        ``ParsedTransaction.linked_event`` is a ``PROTECT`` foreign key, so an
        event with revenue or a cost linked to it is kept, and reported, rather
        than stopping the run.
        """
        events = BaseEvent.objects.filter(internal_notes__contains=IMPORT_MARKER)
        linked = set(ParsedTransaction.objects
                     .filter(linked_event__in=events)
                     .values_list('linked_event_id', flat=True))
        removable = events.exclude(pk__in=linked)
        count = removable.count()

        if dry_run:
            org_count = Organization.objects.filter(notes__contains=IMPORT_MARKER).count()
        else:
            ServiceInstance.objects.filter(event__in=removable).delete()
            # Deleting an event does not clear its orgs, and the org delete
            # below would still see the link.
            for event in removable:
                event.org.clear()
            removable.delete()

            orgs = Organization.objects.filter(
                notes__contains=IMPORT_MARKER, events__isnull=True,
                billedevents__isnull=True)
            org_count = orgs.count()
            orgs.delete()

            rooms = Location.objects.filter(
                building__name=IMPORTED_BUILDING[0], baseevent__isnull=True)
            try:
                rooms.delete()
            except ProtectedError:
                # Something outside events (a meeting, say) still books the
                # room, so it stays.
                pass

        self.stdout.write(self.style.WARNING(
            'Removed %d imported event(s) and %d imported organization(s).'
            % (count, org_count)))
        if linked:
            self.stdout.write(self.style.WARNING(
                'Kept %d event(s) that reconciled transactions still point at.'
                % len(linked)))

    # -----------------------------------------------------------------------
    # Reporting
    # -----------------------------------------------------------------------
    def _report_match_rate(self):
        """
        How many revenue memos now name an event that exists.

        Split three ways, because a memo matched only by an event that didn't
        come from production may be matched by one made up for it. Only the
        first line is a real result.
        """
        names = {}
        for txn in WorkdayTransaction.objects.filter(net_amount__gt=0):
            name = event_name_from_transaction(txn)
            if name:
                names.setdefault(name.lower(), name)

        if not names:
            self.stdout.write('No revenue memos in the ledger to match against yet.')
            return

        real = seeded = 0
        unmatched = []
        for name in names.values():
            candidates = BaseEvent.objects.filter(
                NOT_OFF, event_name__iexact=name, kind__counts_in_stats=True)
            if candidates.filter(internal_notes__contains=IMPORT_MARKER).exists():
                real += 1
            elif candidates.exists():
                seeded += 1
            else:
                unmatched.append(name)

        self.stdout.write('')
        self.stdout.write('Revenue memos naming an event: %d' % len(names))
        self.stdout.write(self.style.SUCCESS(
            '  matched by a real imported event: %d' % real))
        self.stdout.write('  matched only by another event:    %d' % seeded)
        self.stdout.write('  not matched at all:               %d' % len(unmatched))
        for name in sorted(unmatched)[:10]:
            self.stdout.write('      %s' % name)
        if len(unmatched) > 10:
            self.stdout.write('      ... and %d more' % (len(unmatched) - 10))
