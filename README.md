# LNLDB
[![Django CI](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml/badge.svg)](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml) [![Coverage Status](https://coveralls.io/repos/WPI-LNL/lnldb/badge.svg?branch=master&service=github)](https://coveralls.io/github/WPI-LNL/lnldb?branch=master) [![Documentation](https://readthedocs.org/projects/lnldb/badge/?version=latest&style=flat)](https://lnldb.readthedocs.io/en/latest/)

## Intro
LNLDB runs on Python 3.12 and Django 5.2 LTS, and is also tested on Python 3.14.

## To Install (Testing)
##### Install the tools
You need Git, Python 3.12 and [uv](https://docs.astral.sh/uv/), which installs the Python packages at exactly the versions the project is tested with. On Linux and macOS, `curl -LsSf https://astral.sh/uv/install.sh | sh` installs uv; on Windows, `winget install astral-sh.uv`. uv can also install Python 3.12 for you (`uv python install 3.12`).

Invoices are drawn by WeasyPrint, which needs the Cairo and Pango libraries from your system (on Ubuntu, `sudo apt-get install libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libpangoft2-1.0-0`; most Linux desktops and macOS with Homebrew's `pango` already have them). The site loads WeasyPrint when it starts, so without them Django won't start. Most Windows machines don't have them.

##### Get the sources
Skip this if you already have them.

```
git clone https://github.com/WPI-LNL/lnldb.git
cd lnldb
```

##### Install Python packages
This makes a virtual environment in `.venv`, so nothing goes into your system's Python, and installs exactly what `requirements.txt` lists.

```
uv venv --python 3.12
uv pip sync requirements.txt
```

Activate it in every new terminal: `source .venv/bin/activate` (Linux and macOS) or `.venv\Scripts\activate` (Windows). Never edit `requirements.txt` by hand: see "Dependencies" in `docs/develop/contribute.rst` for adding or upgrading a package.

##### Set up the database
`migrate` builds the database by applying every migration in order. Locally it is a SQLite file in `runtime/`; the server uses WPI's MySQL. `loaddata` adds the starting data (groups, permissions, locations and the like); don't run it on a database that already has them. `createsuperuser` makes an account to log in with.

```
python manage.py migrate
python manage.py loaddata fixtures/*.json
python manage.py createsuperuser
```

For more realistic data to develop on, see `docs/develop/dev-data.rst`.

##### Run the tests
New code comes with tests, and GitHub runs them on every push. `--parallel` runs them on all your cores.

```
python manage.py test --parallel
```

##### Run it
`python manage.py runserver`, or `python manage.py shell_plus` for a shell, with the virtual environment active.

## Notes

- Keys and other server settings aren't in the repository. Settings come from the environment or a `.env` file at the
    repository root; `lnldb/local_settings.py`, if there is one, runs last and can change anything.

## Server Notes
- How to deploy, what the server needs, and what to check by hand afterwards: `docs/develop/deploy.rst`.
- `python manage.py collectstatic` copies the apps' static files to the web server's folder.
- django-saml2-auth needs the Linux packages `xmlsec1` and `xmlsec1-openssl` on the host.
