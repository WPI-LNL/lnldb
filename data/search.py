"""
Search across the database: events, people, clients, meetings and the app's own pages.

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

Close matches are offered for a kind of record only when nothing of that kind
matched exactly, as Typesense and Algolia do: someone who typed "alden" and has
Alden Hall wants it, not every Allen.

Names and titles (event name, location, client, crew chiefs; a person's names,
username and email; a client's names; a meeting's type and date) are scored
word by word with RapidFuzz in memory. LNL's tables are small (thousands of
rows), so this takes milliseconds and works the same on SQLite and MySQL.
Long text (an event's description, a meeting's agenda and open minutes) is
matched exactly, by the database, since a typo-tolerant pass over paragraphs
finds nonsense.

How results are ordered
-----------------------
Exact name matches first, then matches found only in long text, then close
matches, which the page marks as such. Within each, the newer event or meeting
comes first, then the name.

Who sees what
-------------
A kind of record is searched only for someone who could open its page, with the
same check the page itself makes, and sensitive or test events only for those
allowed to see them. Pages are offered only if the menus would offer them.
"""
import datetime
import functools
import re
import unicodedata

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from rapidfuzz import process
from rapidfuzz.distance import OSA

#: Word lengths that may carry one typo, and two (the Typesense defaults).
ONE_TYPO_FROM = 4
TWO_TYPOS_FROM = 7
#: A word scores at least this when it is exact (whole, start, or inside a word).
EXACT = 90
#: Score of a record found only in its long text.
TEXT_ONLY = 89
#: Score of a word one typo away; each further typo costs this much more.
TYPO = 80
TYPO_STEP = 10

#: The groups that make someone an LNL member, as accounts.models.User.is_lnl has them.
MEMBER_GROUPS = ('Alumni', 'Active', 'Officer', 'Associate', 'Away', 'Inactive')

_SPLIT = re.compile(r"[^0-9a-z]+")


@functools.lru_cache(maxsize=65536)
def _normalise(text):
    if not text.isascii():
        text = unicodedata.normalize('NFKD', text)
        text = ''.join(c for c in text if not unicodedata.combining(c))
    return _SPLIT.sub(' ', text.lower()).strip()


def normalise(text):
    """ Lower case, accents dropped, punctuation turned into spaces. """
    return _normalise(str(text)) if text else ''


@functools.lru_cache(maxsize=65536)
def _words(text):
    return tuple(_normalise(text).split())


def words_of(*texts):
    out = []
    for t in texts:
        if t:
            out.extend(_words(str(t)))
    return out


def typos_allowed(word):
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
    rather than once per record, which keeps a search to milliseconds.
    """
    found = {}
    for t in vocabulary:
        if t == word:
            found[t] = 100
        elif t.startswith(word):
            found[t] = 98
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
    """ How well one typed word is found among one record's words, 0-100 (0: not found). """
    scores = word_scores(word, set(tokens))
    return max(scores.values()) if scores else 0


def _score_rows(query_words, rows):
    """ ``(pk, score)`` for each row whose words hold every typed word. """
    vocabulary = set()
    for row in rows:
        vocabulary.update(row[1])
    per_word = [word_scores(w, vocabulary) for w in query_words]
    out = []
    for row in rows:
        tokens = row[1]
        total = 0
        for scores in per_word:
            best = 0
            for t in tokens:
                v = scores.get(t, 0)
                if v > best:
                    best = v
            if not best:
                total = None
                break
            total += best
        if total is not None:
            out.append((row, total / len(per_word)))
    return out


def record_score(query_words, tokens):
    """ ``None`` if some word is not found; else the mean word score. """
    scored = _score_rows(query_words, [(None, tokens)])
    return scored[0][1] if scored else None


def text_matches(qs, query_words, fields):
    """ Records whose long text holds every word exactly (each word in some field). """
    if not fields:
        return qs.none()
    for w in query_words:
        cond = Q()
        for f in fields:
            cond |= Q(**{f + '__icontains': w})
        qs = qs.filter(cond)
    return qs


class Hit(object):
    """ One record found: the record (filled in later), how well it matched, and how to sort it. """

    def __init__(self, pk, score, when=None, name=''):
        self.pk = pk
        self.score = score
        self.when = when
        self.name = name
        self.obj = None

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


# -- Kinds of record -----------------------------------------------------------

class Kind(object):
    key = ''
    title = ''
    noun = ''        # "event", for "3 events"

    def allowed(self, user):
        raise NotImplementedError

    def search(self, user, query_words, filters):
        """ Hits, best first, without their records. """
        raise NotImplementedError

    def load(self, hits):
        """ Fill in ``hit.obj`` for the hits about to be shown. """
        objs = self.objects([h.pk for h in hits])
        for h in hits:
            h.obj = objs.get(h.pk)

    def objects(self, pks):
        raise NotImplementedError

    def filters_from(self, params):
        return {}

    def filter_choices(self):
        return []


def _years_and_months(dt):
    """ Words that let "gbm march 2024" find a meeting by its date. """
    if not dt:
        return []
    local = timezone.localtime(dt) if timezone.is_aware(dt) else dt
    return [str(local.year), local.strftime('%B').lower(), local.strftime('%b').lower()]


class Events(Kind):
    key, title, noun = 'events', 'Events', 'event'

    #: Service filter: category name -> the old (pre-2019) event's field for it.
    OLD_SERVICE_FIELD = {'Lighting': 'Event___lighting', 'Sound': 'Event___sound',
                         'Projection': 'Event___projection'}

    def allowed(self, user):
        return user.has_perm('events.view_events')

    def visible(self, user):
        from events.models import BaseEvent
        qs = BaseEvent.objects.all()
        if not user.has_perm('events.view_hidden_event'):
            qs = qs.exclude(sensitive=True)
        if not user.has_perm('events.view_test_event'):
            qs = qs.exclude(test_event=True)
        return qs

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
        return f

    def filter_choices(self):
        from events.models import Category
        return list(Category.objects.order_by('name').values_list('name', flat=True))

    def apply_filters(self, qs, f):
        if 'from' in f:
            qs = qs.filter(datetime_start__date__gte=f['from'])
        if 'to' in f:
            qs = qs.filter(datetime_start__date__lte=f['to'])
        if f.get('when') == 'upcoming':
            qs = qs.filter(datetime_end__gte=timezone.now())
        elif f.get('when') == 'past':
            qs = qs.filter(datetime_end__lt=timezone.now())
        if f.get('service'):
            cond = Q(serviceinstance__service__category__name=f['service'])
            old = self.OLD_SERVICE_FIELD.get(f['service'])
            if old:
                cond |= Q(**{old + '__isnull': False})
            qs = qs.filter(cond).distinct()
        return qs

    def search(self, user, query_words, filters):
        from events.models import EventCCInstance
        qs = self.apply_filters(self.visible(user), filters)
        rows = {}
        for pk, name, start, loc, building in qs.values_list(
                'pk', 'event_name', 'datetime_start', 'location__name', 'location__building__name'):
            rows[pk] = [words_of(name, loc, building), start, name or '']
        for pk, org, short in qs.filter(org__isnull=False).values_list('pk', 'org__name', 'org__shortname'):
            if pk in rows:
                rows[pk][0].extend(words_of(org, short))
        chiefs = EventCCInstance.objects.filter(event__in=qs.values('pk')).values_list(
            'event_id', 'crew_chief__first_name', 'crew_chief__last_name', 'crew_chief__nickname')
        for pk, first, last, nick in chiefs:
            if pk in rows:
                rows[pk][0].extend(words_of(first, last, nick))
        text_ids = text_matches(qs, query_words, ('description',)).values_list('pk', flat=True)
        return _rank(query_words, ((pk, r[0], r[1], r[2]) for pk, r in rows.items()), text_ids)

    def objects(self, pks):
        from events.models import BaseEvent
        qs = BaseEvent.objects.filter(pk__in=pks).select_related('location__building').prefetch_related('org')
        return {e.pk: e for e in qs}


class People(Kind):
    key, title, noun = 'people', 'People', 'person'

    GROUPS = ('Active', 'Officer', 'Associate', 'Away', 'Inactive', 'Alumni')

    def allowed(self, user):
        return user.has_perm('accounts.view_member') or user.has_perm('accounts.view_user')

    def visible(self, user):
        qs = get_user_model().objects.all()
        members = Q(groups__name__in=MEMBER_GROUPS)
        if not user.has_perm('accounts.view_user'):
            # Members may look each other up; anyone else's record needs View user.
            qs = qs.filter(pk__in=get_user_model().objects.filter(members).values('pk'))
        elif not user.has_perm('accounts.view_member'):
            qs = qs.exclude(pk__in=get_user_model().objects.filter(members).values('pk'))
        return qs

    def filters_from(self, params):
        f = {}
        if params.get('group') in self.GROUPS + ('none',):
            f['group'] = params['group']
        if params.get('student') == '1':
            f['student'] = True
        return f

    def filter_choices(self):
        return list(self.GROUPS)

    @staticmethod
    def still_students():
        """ Class years not yet graduated: WPI graduates in May, so this year's class counts until June. """
        today = timezone.localdate()
        return Q(class_year__gte=today.year if today.month < 6 else today.year + 1)

    def apply_filters(self, qs, f):
        if f.get('group') == 'none':
            qs = qs.exclude(groups__name__in=MEMBER_GROUPS)
        elif f.get('group'):
            qs = qs.filter(groups__name=f['group'])
        if f.get('student'):
            qs = qs.filter(self.still_students())
        return qs

    def search(self, user, query_words, filters):
        qs = self.apply_filters(self.visible(user), filters).distinct()
        rows = []
        for pk, first, last, nick, username, email in qs.values_list(
                'pk', 'first_name', 'last_name', 'nickname', 'username', 'email'):
            local = (email or '').split('@')[0]
            rows.append((pk, words_of(first, last, nick, username, local), None,
                         '%s %s' % (last or '', first or '')))
        return _rank(query_words, rows)

    def objects(self, pks):
        qs = get_user_model().objects.filter(pk__in=pks).prefetch_related('groups')
        return {u.pk: u for u in qs}


class Clients(Kind):
    key, title, noun = 'clients', 'Clients', 'client'

    def allowed(self, user):
        return user.has_perm('events.view_org')

    def search(self, user, query_words, filters):
        from events.models import Organization
        rows = []
        for pk, name, short, email, archived in Organization.objects.values_list(
                'pk', 'name', 'shortname', 'exec_email', 'archived'):
            # Archived clients still turn up, after the current ones.
            rows.append((pk, words_of(name, short, (email or '').split('@')[0]), None,
                         ('~' if archived else '') + (name or '')))
        return _rank(query_words, rows)

    def objects(self, pks):
        from events.models import Organization
        return {o.pk: o for o in Organization.objects.filter(pk__in=pks)}


class Meetings(Kind):
    key, title, noun = 'meetings', 'Meetings', 'meeting'

    def allowed(self, user):
        return user.has_perm('meetings.view_mtg_attendance')

    def search(self, user, query_words, filters):
        from meetings.models import Meeting
        qs = Meeting.objects.all()
        rows = []
        for pk, kind, when, loc in qs.values_list('pk', 'meeting_type__name', 'datetime', 'location__name'):
            rows.append((pk, words_of(kind, loc, 'meeting') + _years_and_months(when), when, kind or ''))
        text_ids = text_matches(qs, query_words, ('agenda', 'minutes')).values_list('pk', flat=True)
        return _rank(query_words, rows, text_ids)

    def objects(self, pks):
        from meetings.models import Meeting
        qs = Meeting.objects.filter(pk__in=pks).select_related('meeting_type', 'location')
        return {m.pk: m for m in qs}


class Pages(Kind):
    """ The app's own pages, from the menus (data/navigation.py), so "bills" goes to Billing. """
    key, title, noun = 'pages', 'Pages', 'page'

    def allowed(self, user):
        return user.is_authenticated

    def search(self, user, query_words, filters):
        from data.navigation import destinations
        self._found = {}
        rows = []
        for i, d in enumerate(destinations(user)):
            self._found[i] = d
            rows.append((i, words_of(d.label, d.area, *d.synonyms), None, '%03d' % i))
        return _rank(query_words, rows)

    def objects(self, pks):
        return {pk: self._found[pk] for pk in pks}


KINDS = [Pages(), Events(), People(), Clients(), Meetings()]
KINDS_BY_KEY = {k.key: k for k in KINDS}


class Section(object):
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


def run(user, q, scope='all', params=None):
    """
    Search for ``q``. With ``scope`` "all", one section per kind that found
    anything, the best-matching kind first (pages always lead when they match
    exactly). With a single kind, that kind's section only, with its filters.
    """
    params = params or {}
    query_words = normalise(q).split()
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
    query = {'q': q}
    if scope != 'all':
        query['in'] = scope
    query.update({k: v for k, v in params.items() if v})
    return reverse('search') + '?' + urlencode(query)
