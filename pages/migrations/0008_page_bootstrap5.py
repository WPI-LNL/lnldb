import re

from django.db import migrations

# CMS pages keep their HTML in Page.body, written for Bootstrap 4 and Font Awesome. The site now runs
# Bootstrap 5 and Bootstrap Icons, so their classes are rewritten here, inside class="..." only.

# Whole-class swaps, both ways.
SWAPS = {
    'text-left': 'text-start',
    'text-right': 'text-end',
    'float-left': 'float-start',
    'float-right': 'float-end',
    'btn-large': 'btn-lg',
    'custom-control': 'form-check',
    'custom-control-input': 'form-check-input',
    'custom-control-label': 'form-check-label',
    'badge-pill': 'rounded-pill',
}
# Bootstrap 5's form-check covers both kinds; the old class is kept under a harmless name so the
# reverse can restore it.
RENAMED = {'custom-radio': 'lnl-was-custom-radio', 'custom-checkbox': 'lnl-was-custom-checkbox'}

# Font Awesome style + name -> Bootstrap Icons name.
ICONS = {
    ('far', 'check-circle'): 'check-circle',
    ('fas', 'check-circle'): 'check-circle-fill',
    ('far', 'times-circle'): 'x-circle',
    ('fas', 'times-circle'): 'x-circle-fill',
    ('fas', 'circle'): 'circle-fill',
    ('far', 'circle'): 'circle',
}

# Bootstrap 4's jumbotron: padding 4rem 2rem, a grey background, rounded corners and 2rem below.
# It becomes a marker class, then the grey and the corners, then whichever spacing the element did
# not already set. The marker names that spacing (m, x, y), so the reverse can take exactly it away.
JUMBO_PREFIX = 'lnl-jumbo'
JUMBO_SPACING = (('m', 'mb-4'), ('x', 'px-4'), ('y', 'py-5'))

CLASS_ATTR = re.compile(r'(\bclass=)(["\'])(.*?)\2', re.S)


def _jumbo_spacing_needed(tokens):
    has = {
        'm': any(re.match(r'm[by]?-', t) for t in tokens),
        'x': any(re.match(r'p[xse]?-\d', t) for t in tokens),
        'y': any(re.match(r'p[tby]?-\d', t) for t in tokens),
    }
    return [(flag, cls) for flag, cls in JUMBO_SPACING if not has[flag]]


def _forward_classes(value):
    tokens = value.split()
    style = next((t for t in tokens if t in ('fa', 'fas', 'far', 'fab')), None)
    if style:
        names = [t[3:] for t in tokens if t.startswith('fa-') and not re.match(r'fa-\dx$', t)]
        if names:
            sizes = [t[3:] for t in tokens if re.match(r'fa-\dx$', t)]
            bi = ICONS.get(('far' if style == 'far' else 'fas', names[0]), names[0])
            rest = [t for t in tokens if t != style and not t.startswith('fa-')]
            tokens = ['bi', 'bi-' + bi] + ['lnl-icon-' + s for s in sizes] + rest
    out = []
    for t in tokens:
        if t == 'jumbotron':
            added = _jumbo_spacing_needed(tokens)
            out += [JUMBO_PREFIX + '-' + (''.join(f for f, _ in added) or 'none'), 'bg-body-secondary', 'rounded-3']
            out += [cls for _, cls in added]
            continue
        out.append(RENAMED.get(t, SWAPS.get(t, t)))
    return ' '.join(out)


def _reverse_classes(value):
    tokens = value.split()
    back = {v: k for k, v in SWAPS.items()}
    back.update({v: k for k, v in RENAMED.items()})
    if 'bi' in tokens:
        name = next((t[3:] for t in tokens if t.startswith('bi-')), None)
        if name:
            fa = {v: k for k, v in ICONS.items()}.get(name, ('fas', name))
            sizes = ['fa-' + t[9:] for t in tokens if re.match(r'lnl-icon-\dx$', t)]
            rest = [t for t in tokens if t != 'bi' and not t.startswith('bi-') and not t.startswith('lnl-icon-')]
            tokens = [fa[0], 'fa-' + fa[1]] + sizes + rest
    out, skip = [], []
    for t in tokens:
        if skip and t == skip[0]:
            skip.pop(0)
            continue
        if t.startswith(JUMBO_PREFIX + '-'):
            flags = t[len(JUMBO_PREFIX) + 1:]
            skip = ['bg-body-secondary', 'rounded-3'] + [cls for f, cls in JUMBO_SPACING if f in flags]
            out.append('jumbotron')
            continue
        out.append(back.get(t, t))
    return ' '.join(out)


def _rewrite(body, fix):
    return CLASS_ATTR.sub(lambda m: m.group(1) + m.group(2) + fix(m.group(3)) + m.group(2), body)


def forwards(apps, schema_editor):
    Page = apps.get_model('pages', 'Page')
    for page in Page.objects.all():
        body = _rewrite(page.body or '', _forward_classes)
        if body != (page.body or ''):
            page.body = body
            page.save(update_fields=['body'])


def backwards(apps, schema_editor):
    Page = apps.get_model('pages', 'Page')
    for page in Page.objects.all():
        body = _rewrite(page.body or '', _reverse_classes)
        if body != (page.body or ''):
            page.body = body
            page.save(update_fields=['body'])


class Migration(migrations.Migration):

    dependencies = [
        ('pages', '0007_onboardingscreen_bootstrap_icons'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
