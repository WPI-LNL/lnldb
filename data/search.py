"""
Search across the database: events, people, clients, meetings (minutes too),
crew chief reports and the app's own pages.

How a match is decided
----------------------
Every word typed must be found in the record. A word is found when it is:

* **exact**: a whole word of the record (``alden``), or the start of one, so a
  half-typed word already finds (``ald``), or inside one (``ight`` in "Lights");
* **close**: a word with a typo or two in it: one for a word of four letters
  or more (``jhon`` → John, ``aldne`` → Alden), two from seven letters
  (``harrignton`` → Harrington). A swapped pair of letters is one typo. Shorter
  words must match exactly, because a three-letter word is one typo away from
  hundreds of others, and so must numbers (2023 is not a typo of 2024).

Close matches are offered for a kind of record only when no name or title of
that kind matched exactly, as Typesense and Algolia do: someone who typed "alden" and has
Alden Hall wants it, not every Allen.

Names and titles (event name, location, client, crew chiefs; a person's names,
username and email; a client's names and email; a meeting's type, place, date and
attachment names; a report's crew chief and event) are scored word by word with RapidFuzz
in memory, which works the same on SQLite and MySQL. LNL's tables are small
(thousands of rows), but reading and splitting every name is still most of a
search's time: about 0.2 seconds for all the kinds on a copy of the real data.

The top bar searches again at each pause in typing, so each kind's names, once
read and split for a person, are kept in the process for ``KEEP_SECONDS`` and
the next few searches only score them (about 0.05 seconds). They are kept per
person, since who is searching decides which records are read. Saving or
deleting an event, meeting, person or group in the same process empties the
store. A change made in another process, or without a save (``update``,
``bulk_create``), is not found by name, or is still found, by that person for
up to those seconds. The long text is always asked of the database, and so are
the hits about to be shown: one this person may no longer see, or that is gone,
is left out, so only the count beside a kind can be behind.

Long text is matched exactly, by the database, since a typo-tolerant pass over
paragraphs finds nonsense. Each kind lists its long text in ``text_fields``,
per person: an event's description and service requests (its internal notes
and reason for canceling too, for those allowed to see them); a meeting's
agenda, minutes and emails (its closed minutes too, for those allowed); a crew
chief report; a client's address (and internal notes, for those allowed). A
record found in its long text shows the stretch of text it was found in and
which part that was, and links to that tab of the record's page.

How results are ordered
-----------------------
Exact name matches first, then matches found only in long text, then close
matches, which the page marks as such, the closer first. Within each, the newer
event or meeting comes first, then the name.

Who sees what
-------------
A kind of record is searched only for someone who could open its page, with the
same check the page itself makes, and sensitive or test events only for those
allowed to see them. Pages are offered only if the menus would offer them.
"""
import datetime
import functools
import re
import time
import unicodedata

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from rapidfuzz import process
from rapidfuzz.distance import OSA

from data.dates import day_end, midnight
from helpers.challenges import MEMBER_ROLES, with_role

#: Word lengths that may carry one typo, and two (the Typesense defaults).
ONE_TYPO_FROM = 4
TWO_TYPOS_FROM = 7
#: A word scores at least this when it is exact (whole, start, or inside a word).
EXACT = 90
#: Score of a typed word that is a whole word of the record, and of one that starts a word.
WHOLE_WORD = 100
WORD_START = 98
#: Score of a record found only in its long text.
TEXT_ONLY = 89
#: Score of a word one typo away; each further typo costs this much more.
TYPO = 80
TYPO_STEP = 10

_SPLIT = re.compile(r"[\W_]+")  # letters of every alphabet are kept
#: The part of a typed email address after the name: people and clients are found by the part before the @.
_DOMAIN = re.compile(r'(?<=\w)@[\w.-]+')


@functools.lru_cache(maxsize=65536)
def _normalize(text):
    if not text.isascii():
        text = unicodedata.normalize('NFKD', text)
        text = ''.join(c for c in text if not unicodedata.combining(c))
    return _SPLIT.sub(' ', text.lower()).strip()


def normalize(text):
    """ Lower case, accents dropped, punctuation turned into spaces. """
    return _normalize(str(text)) if text else ''


@functools.lru_cache(maxsize=65536)
def _words(text):
    return tuple(_normalize(text).split())


def words_of(*texts):
    """ The words of these texts, normalized. """
    out = []
    for t in texts:
        if t:
            out.extend(_words(str(t)))
    return out


def _words_by_pk(qs, *fields):
    """ ``{pk: words}`` of these fields, for each record. """
    return {pk: words_of(*texts) for pk, *texts in qs.order_by().values_list('pk', *fields)}


def typos_allowed(word):
    """ How many typos a typed word may have and still be found. """
    # A year, a date or a number is either right or a different one: 2023 is not a typo of 2024.
    if any(c.isdigit() for c in word):
        return 0
    if len(word) >= TWO_TYPOS_FROM:
        return 2
    if len(word) >= ONE_TYPO_FROM:
        return 1
    return 0


def word_scores(word, vocabulary):
    """
    ``{token: score}`` for every word of the vocabulary this typed word is found
    in. Scored once per search over the distinct words of a kind of record,
    rather than once per record, which keeps the scoring to a few milliseconds.
    """
    found = {}
    for t in vocabulary:
        if t == word:
            found[t] = WHOLE_WORD
        elif t.startswith(word):
            found[t] = WORD_START
        elif word in t:
            found[t] = EXACT
    allowed = typos_allowed(word)
    if allowed:
        # Whole words with a typo or two, and half-typed words with one: the
        # first len(word) letters of a longer word ("gompie" for Gompei Con).
        for t, d, _ in process.extract_iter(word, vocabulary, scorer=OSA.distance, score_cutoff=allowed):
            if t not in found:
                found[t] = TYPO - TYPO_STEP * (d - 1)
        stems = {}
        for t in vocabulary:
            if len(t) > len(word) and t not in found:
                stems.setdefault(t[:len(word)], []).append(t)
        for stem, d, _ in process.extract_iter(word, list(stems), scorer=OSA.distance, score_cutoff=1):
            for t in stems[stem]:
                found.setdefault(t, TYPO - TYPO_STEP * d)
    return found


def word_score(word, tokens):
    """ How well one typed word is found among one record's words, 0-100 (0: not found). The tests check the rule with it. """
    scores = word_scores(word, set(tokens))
    return max(scores.values()) if scores else 0


def _score_rows(query_words, rows):
    """ ``(pk, score)`` for each row whose words hold every typed word. """
    vocabulary = set().union(*(row[1] for row in rows))
    per_word = [word_scores(w, vocabulary) for w in query_words]
    if not all(per_word):
        return []
    out = []
    for row in rows:
        tokens = row[1]
        # Nearly every row is out at its first word, so this is asked of the set, not of each token in turn.
        if not any(scores.keys().isdisjoint(tokens) for scores in per_word):
            best = [max(scores[t] for t in tokens if t in scores) for scores in per_word]
            mean = sum(best) / len(best)
            # One guessed word makes the whole match a close one, however exact the others are.
            out.append((row, mean if min(best) >= EXACT else min(mean, TYPO)))
    return out


def record_score(query_words, tokens):
    """ ``None`` if some word is not found; else the mean word score, held to a close match's when a word is only close.
    The tests check the rule with it. """
    scored = _score_rows(query_words, [(None, tokens)])
    return scored[0][1] if scored else None


def text_matches(qs, query_words, fields):
    """ Records that hold every word exactly, each word in some one of ``fields``: search asks it of long text, and the
    people pickers of names (``accounts/lookups.py``). """
    if not fields:
        return qs.none()
    for w in query_words:
        cond = Q()
        for f in fields:
            cond |= Q(**{f + '__icontains': w})
        qs = qs.filter(cond)
    return qs


#: An excerpt starts about this many characters before the word it was found by, and is about this long.
EXCERPT_BEFORE = 60
EXCERPT_LENGTH = 200

_LINK = re.compile(r"!?\[([^\[\]]*)\]\([^)]*\)")
_MARKUP = re.compile(r"[*_`#>|~]+|<[^>]*>")
_SPACE = re.compile(r"\s+")


def plain_text(text):
    """ Markdown and HTML reduced to plain words, on one line. """
    return _SPACE.sub(' ', _MARKUP.sub(' ', _LINK.sub(r'\1', str(text)))).strip()


def _word_pattern(words):
    # Single letters would light up every "a" in a paragraph, so they are not marked.
    words = sorted({w for w in words if len(w) > 1}, key=len, reverse=True)
    return re.compile('|'.join(re.escape(w) for w in words), re.I) if words else None


def excerpt(text, words):
    """
    A short stretch of ``text`` around the first typed word in it, as
    ``(text, is_match)`` pieces so the page can mark the words. From the start
    of the text when no word is in it.
    """
    plain = plain_text(text)
    pattern = _word_pattern(words)
    first = pattern.search(plain) if pattern else None
    start = 0
    if first and first.start() > EXCERPT_BEFORE:
        start = plain.rfind(' ', 0, first.start() - EXCERPT_BEFORE) + 1
    end = len(plain)
    if end - start > EXCERPT_LENGTH:
        end = plain.rfind(' ', start, start + EXCERPT_LENGTH)
        if end <= start:
            end = start + EXCERPT_LENGTH
    piece = plain[start:end]
    pieces = [('…', False)] if start else []
    pos = 0
    for m in (pattern.finditer(piece) if pattern else ()):
        if m.start() > pos:
            pieces.append((piece[pos:m.start()], False))
        pieces.append((m.group(), True))
        pos = m.end()
    if pos < len(piece):
        pieces.append((piece[pos:], False))
    if end < len(plain):
        pieces.append(('…', False))
    return pieces


def _words_in(text, words):
    low = text.lower()
    return sum(1 for w in set(words) if w in low)


class Hit:
    """ One record found: the record (filled in later), how well it matched, and how to sort it. """

    def __init__(self, pk, score, when=None, name=''):
        self.pk = pk
        self.score = score
        self.when = when
        self.name = name
        self.obj = None
        # Set by the kind: the typed words and the long text it searched.
        self.words = ()
        self.fields = ()
        # Filled in with the record, for a record found in its long text: which
        # part ("Closed minutes"), the tab it is on ("#closed") and the excerpt.
        self.where = ''
        self.anchor = ''
        self.excerpt = None

    @property
    def text_only(self):
        """ Found in its long text, not by its name. """
        return TEXT_ONLY <= self.score < EXACT

    @property
    def close(self):
        """ Found only by a close spelling, not exactly. """
        return self.score < TEXT_ONLY

    def sort_key(self):
        # Buckets first (exact, text only, close), then the better close match,
        # then newest, then by name.
        bucket = 0 if self.score >= EXACT else (1 if self.score >= TEXT_ONLY else 2)
        close_rank = -round(self.score) if bucket == 2 else 0
        when = self.when.timestamp() if self.when else 0
        return bucket, close_rank, -when, self.name


def _rank(query_words, rows, text_ids=()):
    """
    ``rows``: ``(pk, tokens, when, name)``. Returns hits, best first. A record in
    ``text_ids`` is found even if its names don't match, at the text-only score.
    Close matches are dropped when anything matched exactly.
    """
    rows = list(rows)
    text_ids = set(text_ids)
    scored = {row[0]: s for row, s in _score_rows(query_words, rows)}
    hits = []
    for pk, tokens, when, name in rows:
        s = scored.get(pk)
        if pk in text_ids and (s is None or s < TEXT_ONLY):
            s = TEXT_ONLY
        if s is not None:
            hits.append(Hit(pk, s, when, name))
    if any(h.score >= EXACT for h in hits):
        hits = [h for h in hits if not h.close]
    hits.sort(key=Hit.sort_key)
    return hits


# -- Names kept between searches -------------------------------------------------

#: How long a kind's names are kept for one person, and how many sets of them at most (five kinds a person).
KEEP_SECONDS = 30
KEEP_MOST = 40
#: The apps whose records are searched, or decide who sees which (groups and permissions).
_SEARCHED_APPS = {'events', 'meetings', 'accounts', 'auth'}
_kept = {}


def kept_rows(kind, user, filters, build):
    """ The rows ``build()`` returns, read again only when this person's last ones are older than ``KEEP_SECONDS``.
    Rows are shared by the searches that follow, so nothing may change them. """
    key = (kind.key, user.pk, tuple(sorted(filters.items())))
    now = time.monotonic()
    kept = _kept.get(key)
    if kept is None or now - kept[0] > KEEP_SECONDS:
        if len(_kept) >= KEEP_MOST:
            _kept.clear()
        kept = _kept[key] = (now, build())
    return kept[1]


def _forget(sender, **kwargs):
    _kept.clear()


def listen():
    """ Forgets the kept rows when a searched record, a group or a permission changes (``DataConfig.ready`` calls this).
    It listens to those apps' models one by one, the tables between two of them included: a listener for every model
    would stop Django deleting any table's rows in one statement. """
    for app in _SEARCHED_APPS:
        for model in apps.get_app_config(app).get_models(include_auto_created=True):
            for signal in (post_save, post_delete, m2m_changed):
                signal.connect(_forget, sender=model, dispatch_uid='data.search.forget')


# -- Kinds of record -----------------------------------------------------------

class Kind:
    """ One kind of record: who may search it, what of it is searched, and how a hit is shown. ``Events``, ``People`` and
    the rest below each fill one in. """
    key = ''
    title = ''
    noun = ''        # "event", for "3 events"

    @property
    def title_inside(self):
        """ The title inside a sentence: "events", but "CC reports" keeps its capitals. """
        return self.title if self.title[:2].isupper() else self.title.lower()

    #: Show an excerpt for every hit, not only those found in their long text.
    always_excerpt = False
    #: The names ``filters_from`` reads from the address, which the results page keeps in its links.
    filter_names = ()
    #: The Bootstrap icon beside a hit of this kind in the top bar's drop-down.
    icon = 'dot'

    def quick_row(self, obj):
        """ Label, detail line and address of one record in the top bar's drop-down. """
        return {'label': str(obj), 'meta': '', 'url': '#'}

    def allowed(self, user):
        """ Whether this person may open the kind's pages, and so search it. """
        raise NotImplementedError

    def text_fields(self, user):
        """ ``(lookup, label, tab)`` for each piece of long text this person may search, in the order to show them. """
        return []

    def model(self):
        """ The model ``text_fields`` are looked up on. """
        return None

    def search(self, user, query_words, filters):
        """ Hits, best first, without their records. """
        raise NotImplementedError

    def text_ids(self, qs, user, query_words):
        """ The records whose long text holds every typed word. """
        lookups = [f[0] for f in self.text_fields(user)]
        return set(text_matches(qs, query_words, lookups).values_list('pk', flat=True))

    def ranked(self, user, query_words, rows, qs=None):
        """ ``_rank`` the rows, with the records found in long text, and remember what was searched. """
        rows = list(rows)
        fields = self.text_fields(user)
        text_ids = set()
        if qs is not None and fields:
            # Each word on its own, so one can be in the names ("gbm") and another only in the text ("elections").
            names = {row[0]: ' '.join(row[1]) for row in rows}
            text_ids = set(names)
            for word in query_words:
                text_ids &= {pk for pk, name in names.items() if word in name} | self.text_ids(qs, user, [word])
        hits = _rank(query_words, rows, text_ids)
        for h in hits:
            h.words = query_words
            h.fields = fields
        return hits

    def load(self, hits, user):
        """ Fill in ``hit.obj`` for the hits about to be shown, and where each was found. Returns the hits to show:
        those whose record this person may see now, whatever the kept names said. """
        objs = self.objects([h.pk for h in hits], user)
        hits = [h for h in hits if h.pk in objs]
        for h in hits:
            h.obj = objs[h.pk]
        self.add_excerpts([h for h in hits if h.fields and (self.always_excerpt or h.text_only)])
        return hits

    def add_excerpts(self, hits):
        """ For each hit, the piece of its long text holding the most typed words, and a stretch of it. """
        if not hits:
            return
        texts = {h.pk: [] for h in hits}
        fields = hits[0].fields
        rows = list(self.model().objects.filter(pk__in=list(texts)).values_list('pk', *(f[0] for f in fields)))
        for i, (_, label, tab) in enumerate(fields, start=1):
            for row in rows:
                # A meeting with several emails is on several rows, each with its minutes again.
                if row[i] and (row[i], label, tab) not in texts[row[0]]:
                    texts[row[0]].append((row[i], label, tab))
        for h in hits:
            best, best_n = None, 0
            for text, label, tab in texts[h.pk]:
                n = _words_in(text, h.words)
                if n > best_n:
                    best, best_n = (text, label, tab), n
            if best is None and self.always_excerpt and texts[h.pk]:
                best = texts[h.pk][0]
            if best is not None:
                h.excerpt = excerpt(best[0], h.words)
                h.where, h.anchor = best[1], best[2]

    def objects(self, pks, user):
        """ ``{pk: record}`` of those this person may see, with what the results page shows of each. """
        raise NotImplementedError

    def filters_from(self, params):
        """ The kind's filters, as chosen in the page's address. """
        return {}

    def filter_choices(self):
        """ The filters the results page offers. """
        return []


@functools.lru_cache(maxsize=12)
def _month_words(month):
    """ "march" and "mar". Kept, because strftime is slow to ask for every meeting. """
    first = datetime.date(2000, month, 1)
    return first.strftime('%B').lower(), first.strftime('%b').lower()


def _short_date(dt):
    """ "Mar 4, 2024", for a drop-down's detail line. """
    if not dt:
        return ''
    local = timezone.localtime(dt)
    return '%s %d, %d' % (local.strftime('%b'), local.day, local.year)


def _years_and_months(dt):
    """ Words that let "gbm march 2024" find a meeting by its date. """
    if not dt:
        return []
    local = timezone.localtime(dt) if timezone.is_aware(dt) else dt
    return [str(local.year), *_month_words(local.month)]


class Events(Kind):
    """ Events, found by name, place, client and crew chief, and in their long text. Only those the event lists would
    show this person (``events.visibility.visible_to``). """
    key, title, noun, icon = 'events', 'Events', 'event', 'calendar-event'

    #: The categories an event from before 2019 has a field for, each called what the category's ``purpose`` is.
    OLD_SERVICES = ('lighting', 'sound', 'projection')

    def allowed(self, user):
        return user.has_perm('events.view_events')

    def model(self):
        from events.models import BaseEvent
        return BaseEvent

    def text_fields(self, user):
        # The service requests are on events from before 2019 (events.Event) only.
        fields = [('description', 'Description', ''),
                  ('event__lighting_reqs', 'Lighting request', '#services'),
                  ('event__sound_reqs', 'Sound request', '#services'),
                  ('event__proj_reqs', 'Projection request', '#services'),
                  ('event__otherservice_reqs', 'Other services request', '#services')]
        if user.has_perm('events.event_view_sensitive'):
            fields += [('internal_notes', 'Internal notes', ''),
                       ('cancelled_reason', 'Reason for canceling', '')]
        return fields

    def visible(self, user):
        from events.models import BaseEvent
        from events.visibility import visible_to
        return visible_to(user, BaseEvent.objects.all())

    filter_names = ('from', 'to', 'when', 'service', 'location')

    def filters_from(self, params):
        f = {}
        for key in ('from', 'to'):
            try:
                f[key] = datetime.date.fromisoformat(params.get(key) or '')
            except ValueError:
                pass
        if params.get('when') in ('upcoming', 'past'):
            f['when'] = params['when']
        if params.get('service'):
            f['service'] = params['service']
        if (params.get('location') or '').strip():
            f['location'] = params['location'].strip()
        return f

    def filter_choices(self):
        from events.models import Category
        return list(Category.objects.order_by('name').values_list('name', flat=True))

    def apply_filters(self, qs, f):
        if 'from' in f:
            qs = qs.filter(datetime_start__gte=midnight(f['from']))
        if 'to' in f:
            qs = qs.filter(datetime_start__lt=day_end(f['to']))
        if f.get('when') == 'upcoming':
            qs = qs.filter(datetime_end__gte=timezone.now())
        elif f.get('when') == 'past':
            qs = qs.filter(datetime_end__lt=timezone.now())
        if f.get('service'):
            from events.models import Category
            cond = Q(serviceinstance__service__category__name=f['service'])
            for purpose in Category.objects.filter(name=f['service'], purpose__in=self.OLD_SERVICES).values_list(
                    'purpose', flat=True):
                cond |= Q(**{'Event___%s__isnull' % purpose: False})
            qs = qs.filter(cond).distinct()
        if f.get('location'):  # part of a room's or a building's name, or a building's short name
            qs = qs.filter(Q(location__name__icontains=f['location']) | Q(location__building__name__icontains=f['location'])
                           | Q(location__building__shortname__iexact=f['location']))
        return qs

    def search(self, user, query_words, filters):
        qs = self.apply_filters(self.visible(user), filters)
        return self.ranked(user, query_words, kept_rows(self, user, filters, lambda: self.rows(qs)), qs)

    @staticmethod
    def rows(qs):
        """ ``(pk, words, start, name)`` of each of these events: its name, place, clients and crew chiefs. """
        from events.models import BaseEvent, Location, Organization, Position
        # Places, clients and people are on many events each, so their names are read and split once, not per event.
        places = _words_by_pk(Location.objects.all(), 'name', 'building__name')
        clients = _words_by_pk(Organization.objects.all(), 'name', 'shortname')
        chief_rows = Position.objects.filter(tier='chief', event__isnull=False, person__isnull=False).order_by()
        people = _words_by_pk(get_user_model().objects.filter(pk__in=chief_rows.values('person')),
                              'first_name', 'last_name', 'nickname')
        rows = {}
        for pk, name, start, place in qs.values_list('pk', 'event_name', 'datetime_start', 'location'):
            rows[pk] = [words_of(name) + places.get(place, []), start, name or '']
        for pk, client in BaseEvent.org.through.objects.values_list('baseevent', 'organization'):
            if pk in rows:
                rows[pk][0].extend(clients.get(client, []))
        for pk, chief in chief_rows.values_list('event', 'person'):
            if pk in rows:
                rows[pk][0].extend(people.get(chief, []))
        return [(pk, r[0], r[1], r[2]) for pk, r in rows.items()]

    def quick_row(self, obj):
        when = _short_date(obj.datetime_start)
        return {'label': obj.event_name, 'meta': ' · '.join(x for x in (when, str(obj.location or '')) if x),
                'url': reverse('events:detail', args=[obj.pk])}

    def objects(self, pks, user):
        from events.models import with_bills
        qs = with_bills(self.visible(user).filter(pk__in=pks)).select_related('location__building').prefetch_related('org')
        return {e.pk: e for e in qs}


class People(Kind):
    """ People, found by name, username or the name in their email. Members are found by those with
    ``accounts.view_member``, and everyone else by those with ``accounts.view_user`` (``visible``). """
    key, title, noun, icon = 'people', 'People', 'person', 'person'

    GROUPS = {role.label: role for role in MEMBER_ROLES}  # as the filter names them, in the page's address too

    def allowed(self, user):
        return user.has_perm('accounts.view_member') or user.has_perm('accounts.view_user')

    def visible(self, user):
        # The list form of accounts.perms.may_open_profile, without its rule for one person: keep the two in step.
        qs = get_user_model().objects.all()
        members = with_role(*MEMBER_ROLES)
        if not user.has_perm('accounts.view_user'):
            # Members may look each other up; anyone else's record needs View user.
            qs = qs.filter(pk__in=get_user_model().objects.filter(members).values('pk'))
        elif not user.has_perm('accounts.view_member'):
            qs = qs.exclude(pk__in=get_user_model().objects.filter(members).values('pk'))
        return qs

    filter_names = ('group', 'student')

    def filters_from(self, params):
        f = {}
        if params.get('group') in (*self.GROUPS, 'none'):
            f['group'] = params['group']
        if params.get('student') == '1':
            f['student'] = True
        return f

    def filter_choices(self):
        return list(self.GROUPS)

    @staticmethod
    def still_students():
        """ Class years not yet graduated: WPI graduates in May, so this year's class counts until June. Someone with
        no class year counts, since nothing says they have left (#873). """
        today = timezone.localdate()
        return Q(class_year__gte=today.year if today.month < 6 else today.year + 1) | Q(class_year__isnull=True)

    def apply_filters(self, qs, f):
        if f.get('group') == 'none':
            qs = qs.exclude(with_role(*MEMBER_ROLES))
        elif f.get('group'):
            qs = qs.filter(with_role(self.GROUPS[f['group']]))
        if f.get('student'):
            qs = qs.filter(self.still_students())
        return qs

    def search(self, user, query_words, filters):
        qs = self.apply_filters(self.visible(user), filters).distinct()

        def rows():
            return [(pk, words_of(first, last, nick, username, (email or '').split('@')[0]), None,
                     '%s %s' % (last or '', first or ''))
                    for pk, first, last, nick, username, email in qs.values_list(
                        'pk', 'first_name', 'last_name', 'nickname', 'username', 'email')]
        return _rank(query_words, kept_rows(self, user, filters, rows))

    def quick_row(self, obj):
        return {'label': str(obj), 'meta': obj.group_str.strip() or obj.username,
                'url': reverse('accounts:detail', args=[obj.pk])}

    def objects(self, pks, user):
        qs = self.visible(user).filter(pk__in=pks).prefetch_related('groups')
        return {u.pk: u for u in qs}


class Clients(Kind):
    """ Clients, found by name, short name or the name in their email, and in their address (their internal notes too,
    for those who may read them). Archived clients come after the current ones. """
    key, title, noun, icon = 'clients', 'Clients', 'client', 'building'

    def allowed(self, user):
        return user.has_perm('events.view_org')

    def model(self):
        from events.models import Organization
        return Organization

    def text_fields(self, user):
        fields = [('address', 'Address', '')]
        if user.has_perm('events.view_org_notes'):
            fields.append(('notes', 'Internal notes', ''))
        return fields

    def search(self, user, query_words, filters):
        from events.models import Organization
        qs = Organization.objects.all()

        def rows():
            # Archived clients still turn up, after the current ones.
            return [(pk, words_of(name, short, (email or '').split('@')[0]), None, ('~' if archived else '') + (name or ''))
                    for pk, name, short, email, archived in qs.values_list(
                        'pk', 'name', 'shortname', 'exec_email', 'archived')]
        return self.ranked(user, query_words, kept_rows(self, user, filters, rows), qs)

    def quick_row(self, obj):
        return {'label': obj.name, 'meta': 'Archived client' if obj.archived else 'Client',
                'url': reverse('orgs:detail', args=[obj.pk])}

    def objects(self, pks, user):
        from events.models import Organization
        return {o.pk: o for o in Organization.objects.filter(pk__in=pks)}


class Meetings(Kind):
    """ Meetings, found by type, place, date and the names of their attachments, and in their agenda, minutes and
    emails. Closed minutes and closed attachments are searched only for those who may open them. """
    key, title, noun, icon = 'meetings', 'Meetings', 'meeting', 'people'

    def allowed(self, user):
        return user.has_perm('meetings.view_mtg_attendance')

    def model(self):
        from meetings.models import Meeting
        return Meeting

    @staticmethod
    def sees_closed(user):
        return user.has_perm('meetings.view_mtg_closed')

    def text_fields(self, user):
        fields = [('agenda', 'Agenda', '#agenda'),
                  ('minutes', 'Minutes', '#minutes')]
        if self.sees_closed(user):
            fields.append(('minutes_private', 'Closed minutes', '#closed'))
        fields += [('meetingannounce__subject', 'Emails', '#emails'),
                   ('meetingannounce__message', 'Emails', '#emails'),
                   ('meetingccnotices__addtl_message', 'Emails', '#emails')]
        return fields

    def search(self, user, query_words, filters):
        from meetings.models import Meeting
        qs = Meeting.objects.all()
        return self.ranked(user, query_words, kept_rows(self, user, filters, lambda: self.rows(qs, user)), qs)

    def rows(self, qs, user):
        """ ``(pk, words, when, type)`` of each meeting: its type, place, date and the names of its attachments. """
        from meetings.models import MtgAttachment
        rows = {}
        for pk, kind, when, loc in qs.values_list('pk', 'meeting_type__name', 'datetime', 'location__name'):
            rows[pk] = (pk, words_of(kind, loc, 'meeting') + _years_and_months(when), when, kind or '')
        # Attachments by name; closed ones only for those who may open them.
        files = MtgAttachment.objects.filter(meeting__isnull=False)
        if not self.sees_closed(user):
            files = files.filter(private=False)
        for pk, name in files.values_list('meeting_id', 'name'):
            if pk in rows:
                rows[pk][1].extend(words_of(name))
        return list(rows.values())

    def quick_row(self, obj):
        return {'label': '%s meeting' % obj.meeting_type, 'meta': _short_date(obj.datetime),
                'url': reverse('meetings:detail', args=[obj.pk])}

    def objects(self, pks, user):
        from meetings.models import Meeting
        qs = Meeting.objects.filter(pk__in=pks).select_related('meeting_type', 'location')
        return {m.pk: m for m in qs}


class Reports(Kind):
    """ Crew chief reports, found by their text, their crew chief or their event. """
    key, title, noun, icon = 'reports', 'CC reports', 'CC report', 'file-text'
    always_excerpt = True

    def allowed(self, user):
        return user.has_perm('events.view_events') and user.has_perm('events.view_event_reports')

    def model(self):
        from events.models import CCReport
        return CCReport

    def text_fields(self, user):
        return [('report', 'Report', '#reports')]

    def visible(self, user):
        """ Finished reports on an event this person may see, or on a group holding one. """
        from events.models import CCReport
        events = Events().visible(user)
        return CCReport.objects.filter(
            Q(event__in=events.values('pk')) | Q(group__in=events.filter(group__isnull=False).values('group')),
            draft=False)

    def search(self, user, query_words, filters):
        qs = self.visible(user)

        def rows():
            found = []
            for pk, event, group, start, written, first, last, nick in qs.values_list(
                    'pk', 'event__event_name', 'group__name', 'event__datetime_start', 'created_on',
                    'crew_chief__first_name', 'crew_chief__last_name', 'crew_chief__nickname'):
                about = event or group or ''
                found.append((pk, words_of(about, first, last, nick, 'report'), start or written, about))
            return found
        return self.ranked(user, query_words, kept_rows(self, user, filters, rows), qs)

    def quick_row(self, obj):
        return {'label': str(obj.event.event_name if obj.event_id else obj.group), 'meta': 'Report by %s' % obj.crew_chief,
                'url': reverse('events:detail', args=[obj.event_id]) if obj.event_id else obj.group.get_absolute_url()}

    def objects(self, pks, user):
        qs = self.visible(user).filter(pk__in=pks).select_related('event', 'group', 'crew_chief')
        return {r.pk: r for r in qs}


class Pages(Kind):
    """
    The app's own pages, from the menus (data/navigation.py), so "bills" goes to Billing.

    Each hit carries its page from the start. The kinds are shared by every
    request (``KINDS``), so nothing found for one search may be kept on the
    kind itself: two searches at once would read each other's pages.
    """
    key, title, noun = 'pages', 'Pages', 'page'

    def allowed(self, user):
        return user.is_authenticated

    def search(self, user, query_words, filters):
        from data.navigation import destinations
        found = destinations(user)
        rows = [(i, words_of(d.label, d.area, *d.synonyms), None, '%03d' % i) for i, d in enumerate(found)]
        hits = _rank(query_words, rows)
        for h in hits:
            h.obj = found[h.pk]
        return hits

    def load(self, hits, user):
        """ Nothing to load: :meth:`search` filled each hit in. """
        return hits


KINDS = [Pages(), Events(), People(), Clients(), Meetings(), Reports()]
KINDS_BY_KEY = {k.key: k for k in KINDS}


class Section:
    """ What one kind of record contributed to a search. """

    def __init__(self, kind, hits):
        self.kind = kind
        self.hits = hits
        self.count = len(hits)

    @property
    def key(self):
        return self.kind.key

    @property
    def title(self):
        return self.kind.title

    @property
    def best(self):
        return self.hits[0].sort_key()[:2] if self.hits else (9, 0)


def scopes_for(user):
    """ The kinds this person may search, in the order the scope chips show them. """
    return [k for k in KINDS if k.allowed(user)]


#: Only this many of the words typed are looked for: each one is another look through the long text.
MOST_WORDS = 10


def run(user, q, scope='all', params=None):
    """
    Search for ``q``. With ``scope`` "all", one section per kind that found
    anything, the best-matching kind first (pages always lead when they match
    exactly). With a single kind, that kind's section only, with its filters.
    """
    params = params or {}
    query_words = list(dict.fromkeys(normalize(_DOMAIN.sub('', q)).split()))[:MOST_WORDS]
    if not query_words:
        return []
    kinds = scopes_for(user)
    if scope != 'all':
        kinds = [k for k in kinds if k.key == scope]
    sections = []
    for k in kinds:
        filters = k.filters_from(params) if scope == k.key else {}
        hits = k.search(user, query_words, filters)
        if hits:
            sections.append(Section(k, hits))
    order = {k.key: i for i, k in enumerate(KINDS)}
    sections.sort(key=lambda s: (s.best, order[s.key]))
    return sections


def url(q, scope='all', **params):
    """ The address of the results page for a search. """
    query = {'q': q}
    if scope != 'all':
        query['in'] = scope
    query.update({k: v for k, v in params.items() if v})
    return reverse('search') + '?' + urlencode(query)
