# The site's one way of writing dates and times (docs/develop/front-end.rst, "Dates and times"):
# "Jun 9, 2019 · 1:00 PM" for a moment something happened, and, through the lnldb_tags filters
# ``when`` and ``day``, "Sun, Jun 9, 2019 · 1:00 PM" where the day of the week matters (events,
# meetings, schedules).
DATE_FORMAT = 'M j, Y'
DATETIME_FORMAT = 'M j, Y · g:i A'
TIME_FORMAT = 'g:i A'
MONTH_DAY_FORMAT = 'M j'
YEAR_MONTH_FORMAT = 'M Y'
SHORT_DATE_FORMAT = 'M j, Y'
SHORT_DATETIME_FORMAT = 'M j, Y · g:i A'

TIME_INPUT_FORMATS = ['%I:%M %p', '%I:%M:%S.%f %p', '%I:%M %p',
                      '%I:%M%p', '%I:%M:%S.%f%p', '%I:%M%p',
                      '%H:%M:%S', '%H:%M:%S.%f', '%H:%M']
