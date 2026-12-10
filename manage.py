#!/usr/bin/env python
"""Django's command-line tool for the LNLDB. It always uses ``lnldb.settings``; see the comment below."""
import os
import sys

if __name__ == "__main__":
    # Forced, not a default: setting DJANGO_SETTINGS_MODULE in the shell does nothing. Use --settings=<module>.
    os.environ['DJANGO_SETTINGS_MODULE'] = 'lnldb.settings'

    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
