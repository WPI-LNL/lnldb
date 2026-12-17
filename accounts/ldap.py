"""Student IDs, from the server's own accounts when it is tied into the WPI network. (Looking people up is ``graph.py``,
through the Microsoft directory.)"""
import subprocess


def get_student_id(username):
    """
    Obtain a user's Student ID number from the server (if tied into the WPI network).

    :param username: The user's username (WPI network username)
    :return: Student ID number
    """
    try:
        # A list, never a command line: a username is only text
        uid = subprocess.run(['id', '-u', '--', username], capture_output=True, text=True).stdout.strip()
        if uid not in ['', None]:
            return uid
    except:
        print('Unable to obtain id for ' + username)
    return None
