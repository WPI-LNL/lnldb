"""Make the exec copy: production's dump, migrated and cleaned as on deploy day, as a SQLite file for exec to develop on
(``docs/develop/dev-data.rst``, "A copy of production").

    uv run --no-project --python <your virtualenv's python> --with mysqlclient tools/devdata/exec_copy.py \\
        runtime/lnldb2012_<date>.sql runtime/exec-copy.db --mysql mysql://root@127.0.0.1:3307

Run it from the top of the repository, at the code the copy is for. It

1. loads the dump into a database of its own on the MariaDB in the address (``lnldb_exec_copy``, dropped and made
   again), with the ``mysql`` client, which must be on your ``PATH``;
2. runs ``migrate``, ``load_reference`` and ``clean_production --apply`` there, as the deploy does;
3. makes the SQLite file with ``migrate`` and copies every table into it, row for row with the same ids;
4. empties what exec never needs, in the file: sessions, API tokens, laptop passwords, every password (each account
   gets an unusable one, so exec signs in with an account they make with ``createsuperuser``) and any history of
   accounts or laptops.

The file holds members' personal details. It stays in ``runtime/``, which git ignores, is handed on privately and is
deleted when done. The script refuses a file outside ``runtime/`` or one that is already there.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[2]
DATABASE = 'lnldb_exec_copy'
#: Tables left empty in the copy: sessions and API tokens.
NOT_COPIED = ('django_session', 'authtoken_token')


def manage(url, *arguments):
    """Run a manage.py command on the database at ``url``."""
    env = {**os.environ, 'DATABASE_URL': url}
    subprocess.run([sys.executable, 'manage.py', *arguments], cwd=ROOT, env=env, check=True)


def load_dump(server, dump):
    """Drop and make the copy's database on the MariaDB, and load the dump into it."""
    parts = urlsplit(server)
    client = ['mysql', '--host=%s' % (parts.hostname or '127.0.0.1'), '--port=%s' % (parts.port or 3306),
              '--user=%s' % unquote(parts.username or 'root')]
    # In the environment, not on the command line, where anyone on the machine could read it.
    env = {**os.environ, 'MYSQL_PWD': unquote(parts.password)} if parts.password else None
    subprocess.run(client + ['-e', 'DROP DATABASE IF EXISTS %s; CREATE DATABASE %s CHARACTER SET utf8mb4' % (
        DATABASE, DATABASE)], env=env, check=True)
    with open(dump, 'rb') as handle:
        subprocess.run(client + [DATABASE], stdin=handle, env=env, check=True)


def copy(source_url, target):
    """Copy every table from the MariaDB into the migrated SQLite file, then empty the secrets. Runs in its own process,
    with both databases set up."""
    os.environ['DATABASE_URL'] = source_url
    sys.path.insert(0, str(ROOT))
    os.environ['DJANGO_SETTINGS_MODULE'] = 'lnldb.settings'
    from django.conf import settings
    settings.DATABASES['copy'] = {**settings.DATABASES['default'], 'ENGINE': 'django.db.backends.sqlite3',
                                  'NAME': str(target), 'OPTIONS': {}, 'TEST': {}}
    import django
    django.setup()
    from django.apps import apps
    from django.contrib.auth.hashers import make_password
    from django.db import connections, transaction

    into = connections['copy']
    quote = into.ops.quote_name
    models = [model for model in apps.get_models(include_auto_created=True)
              if model._meta.managed and not model._meta.proxy]
    with into.cursor() as cursor:
        cursor.execute('PRAGMA foreign_keys = OFF')
    with transaction.atomic(using='copy'), into.cursor() as cursor:
        for model in models:
            cursor.execute('DELETE FROM %s' % quote(model._meta.db_table))
        for model in models:
            table = model._meta.db_table
            if table in NOT_COPIED:
                continue
            fields = model._meta.local_concrete_fields
            rows = model._base_manager.using('default').order_by().values_list(*[field.attname for field in fields])
            sql = 'INSERT INTO %s (%s) VALUES (%s)' % (quote(table), ', '.join(quote(field.column) for field in fields),
                                                       ', '.join(['%s'] * len(fields)))
            values = [[field.get_db_prep_save(value, connection=into) for field, value in zip(fields, row)]
                      for row in rows.iterator(chunk_size=2000)]
            cursor.executemany(sql, values)
            print('%-50s %d' % (table, len(values)))
        cursor.execute('PRAGMA foreign_key_check')
        broken = cursor.fetchall()
        if broken:
            raise SystemExit('%d rows of the copy point at rows that are not there, the first in %s.' % (
                len(broken), broken[0][0]))
        empty_secrets(apps, make_password)
    with into.cursor() as cursor:
        cursor.execute('PRAGMA foreign_keys = ON')


def empty_secrets(apps, make_password):
    """Laptop passwords, every account's password and the history of accounts and laptops, in the copy."""
    from django.contrib.contenttypes.models import ContentType
    from reversion.models import Version

    apps.get_model('devices', 'Laptop').objects.using('copy').update(user_password='', admin_password='')
    apps.get_model('accounts', 'User').objects.using('copy').update(password=make_password(None))
    secret = ContentType.objects.using('copy').filter(app_label__in=('accounts', 'devices'),
                                                      model__in=('user', 'laptop'))
    Version.objects.using('copy').filter(content_type__in=secret).delete()
    print('Emptied sessions, API tokens, laptop passwords and passwords.')


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('dump', type=Path, help="production's mysqldump")
    parser.add_argument('out', type=Path, help='the SQLite file to make, in runtime/')
    parser.add_argument('--mysql', required=True, metavar='URL', help='the MariaDB to load the dump on, with no database')
    parser.add_argument('--copy-only', action='store_true', help=argparse.SUPPRESS)
    options = parser.parse_args()
    out = options.out.resolve()
    source = '%s/%s' % (options.mysql.rstrip('/'), DATABASE)
    if options.copy_only:
        return copy(source, out)
    if (ROOT / 'runtime').resolve() not in out.parents:
        raise SystemExit('The copy holds personal details, so it goes in runtime/, which git ignores.')
    if out.exists():
        raise SystemExit('%s is already there. Delete it first, or name another file.' % out)
    load_dump(options.mysql, options.dump)
    manage(source, 'migrate', '--noinput')
    manage(source, 'load_reference')
    manage(source, 'clean_production', '--apply')
    manage('sqlite:///%s' % out, 'migrate', '--noinput')
    # Its own process: Django is set up once, with both databases.
    subprocess.run([sys.executable, __file__, str(options.dump), str(out), '--mysql', options.mysql, '--copy-only'],
                   cwd=ROOT, check=True)
    print('The exec copy is %s. Hand it on privately, and delete it when done.' % out)


if __name__ == '__main__':
    main()
