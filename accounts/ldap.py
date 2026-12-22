"""Student IDs, from the server's own accounts when it is tied into the WPI network. (Looking people up is ``graph.py``,
through the Microsoft directory.)"""
import logging
import subprocess

logger = logging.getLogger(__name__)


def get_student_id(username):
    """A user's student ID, from the server's own accounts when it is on the WPI network (``id -u``), or None."""
    try:
        # A list, never a command line: a username is only text
        uid = subprocess.run(['id', '-u', '--', username], capture_output=True, text=True).stdout.strip()
        if uid:
            return uid
    except (OSError, ValueError):  # no id command, or a name it can't be given
        logger.warning('Unable to obtain id for %s', username)
    return None
