"""The site's one way of writing dates and times (docs/develop/front-end.rst, "Dates, times and empty values"):
"Jun 9, 2019 · 1:00 PM" for a moment something happened, and, through the lnldb_tags filters
``when`` and ``day``, "Sun, Jun 9, 2019 · 1:00 PM" where the day of the week matters (events,
meetings, schedules). The space before AM or PM never breaks (\u00a0), so a time stays on one line."""
DATE_FORMAT = 'M j, Y'
DATETIME_FORMAT = 'M j, Y · g:i\u00a0A'
TIME_FORMAT = 'g:i\u00a0A'
MONTH_DAY_FORMAT = 'M j'
YEAR_MONTH_FORMAT = 'M Y'
SHORT_DATE_FORMAT = 'M j, Y'
SHORT_DATETIME_FORMAT = 'M j, Y · g:i\u00a0A'

TIME_INPUT_FORMATS = ['%I:%M %p', '%I:%M:%S.%f %p', '%I:%M %p',
                      '%I:%M%p', '%I:%M:%S.%f%p', '%I:%M%p',
                      '%H:%M:%S', '%H:%M:%S.%f', '%H:%M']
