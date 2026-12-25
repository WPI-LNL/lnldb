"""Taking someone's access away before its end date, and undoing that while nothing has gone to WPI
(``docs/plans/access.md``). Access WPI's system has waits for the next bulk request (``bulk.py``); access never sent is
removed at once."""
from .models import Access


def removable(access):
    """Active access WPI's system still has can be taken away, and access waiting to be sent dropped (or, when WPI
    still has it, taken away); not while a request waits for WPI's answer, nor once it has ended."""
    return access.status == Access.TO_REQUEST or (access.status == Access.ACTIVE and access.held_in_wpi)


def remove(access, why):
    """Take it away, with ``why`` on its note: *to remove* on the next request when WPI's system has it, else removed
    now with nothing to send. When it had ended there and a new date was waiting, only the new date is dropped: it is
    ended again, so it can still be renewed."""
    if access.in_wpi and not access.held_in_wpi:
        access.back_to_wpi()
    else:
        access.status = Access.TO_REMOVE if access.in_wpi else Access.REMOVED
    access.add_note(why)
    access.save()


def keep(access):
    """Undo a removal that hasn't been sent: active again, as WPI's system has it. False once it has gone to WPI."""
    if access.status != Access.TO_REMOVE:
        return False
    access.back_to_wpi()
    access.save()
    return True
