# LNLDB
[![Django CI](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml/badge.svg)](https://github.com/WPI-LNL/lnldb/actions/workflows/django-ci.yml) [![Coverage Status](https://coveralls.io/repos/WPI-LNL/lnldb/badge.svg?branch=master&service=github)](https://coveralls.io/github/WPI-LNL/lnldb?branch=master) [![Documentation](https://readthedocs.org/projects/lnldb/badge/?version=latest&style=flat)](https://lnldb.readthedocs.io/en/latest/)

## Intro
LNLDB runs on Python 3.12 and Django 5.2 LTS, and is also tested on Python 3.14.

## To Install (Testing)
##### Install the tools
You need Git, Python 3.12 and [uv](https://docs.astral.sh/uv/), which installs the Python packages at exactly the versions the project is tested with. On Linux and macOS, `curl -LsSf https://astral.sh/uv/install.sh | sh` installs uv; on Windows, `winget install astral-sh.uv`. uv can also install Python 3.12 for you (`uv python install 3.12`).

Invoices are drawn by WeasyPrint, which needs the Cairo and Pango libraries from your system (on Ubuntu, `sudo apt-get install libcairo2 libpango-1.0-0 libpangocairo-1.0-0 libpangoft2-1.0-0`; most Linux desktops and macOS with Homebrew's `pango` already have them). The site loads WeasyPrint when it starts, so without them Django will not start at all. Most Windows machines don't have them.

##### Get the sources
If you're reading this outside of Github, you can skip this.

```
git clone https://github.com/WPI-LNL/lnldb.git
cd lnldb
```

##### Install Python packages
This makes a virtual environment in the `.venv` folder, so nothing is installed into your system's Python, and installs exactly what `requirements.txt` lists.

```
uv venv --python 3.12
uv pip sync requirements.txt
```

Activate it with `source .venv/bin/activate` (Linux and macOS) or `.venv\Scripts\activate` (Windows), in every new terminal. Never edit `requirements.txt` by hand: see "Dependencies" in `docs/develop/contribute.rst` for how to add or upgrade a package.

##### Initialize the database
The first line makes/loads the actual database schema, by walking through all of the previous schemas and making necessary
changes to the database one-by-one so that no data is ever lost regardless of versions. On your machine, the database
will by default be an Sqlite file in the runtime folder, on the server, it's WPI's hosted MySQL server.

The second line will populate any data with a useful initial value. Examples include groups, permissions, locations, etc.
If you have updated these or have existing data, don't run this.  You can also use this method to load a backup from the
production database (`dbbak` on server).

The third will create an account to let you log in once you've started the server.
```
python manage.py migrate
python manage.py loaddata fixtures/*.json
python manage.py createsuperuser
```

##### Run the tests

This app includes a number of self-checks to sanity test new code. All new patches are expected to have
tests included, and will be checked automatically when pushed to Github. `--parallel` runs them on all your cores.

```
python manage.py test --parallel
```

##### Run it!
`python manage.py runserver` or `python manage.py shell_plus`
Note that in future sessions, you must first activate the virtual environment (see above).

## Notes

- All server-specific keys, directories, etc. haven't and won't be included. The app checks for a file at
    `lnldb/local_settings.py`, where those and any platform-specific options can be included.

## Server Notes
- How to deploy, what the server needs, and what to check by hand afterwards: `docs/develop/deploy.rst`.
- To update static files from the apps to the webserver directory, run `python manage.py collectstatic`
-  django-saml2-auth requires the Linux packages `xmlsec1` and `xmlsec1-openssl` to be installed on the host

