"""Who may see another person's profile (``accounts.view_user`` on that person), beyond officers.

People who share an event see each other (crew chiefs, contacts, submitters and the LNL contact), and so do people
of the same client, or of a client associated with it (one step only). The rules work like those in
``events/perms.py``.
"""
from events.perms import AssocUsersCustomPermissionLogic


class EventUserPermLogic(AssocUsersCustomPermissionLogic):
    """People tied to the same event."""
    field_name = ['submitter__contact', 'submitter__crew_chief', 'submitter__ccinstances__crew_chief',
                  'event__submitted_by', 'event__lnl_contact', 'event__crew_chief', 'event__ccinstances__crew_chief',
                  'ccinstances__event__submitted_by', 'ccinstances__event__contact', 'ccinstances__event__crew_chief',
                  'crewchiefx__contact', 'crewchiefx__submitted_by', 'crewchiefx__ccinstances__crew_chief',
                  'contact__ccinstances__crew_chief', 'contact__crew_chief', 'contact__submitted_by']
    perms = ('accounts.view_user',)


class IntraOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of the same client."""
    field_name = ['orgusers__associated_users', 'orgowner__associated_users',
                  'orgusers__user_in_charge']
    perms = ('accounts.view_user',)


class AssocOrgPermLogic(AssocUsersCustomPermissionLogic):
    """People of a client associated with one of the person's clients. One step only, on purpose."""
    field_name = ['orgusers__associated_orgs__associated_users',
                  'orgowner__associated_orgs__associated_users',
                  'orgusers__associated_orgs__user_in_charge',
                  'orgowner__associated_orgs__user_in_charge']
    perms = ('accounts.view_user',)


PERMISSION_LOGICS = (
    ('accounts.User', EventUserPermLogic()),
    ('accounts.User', IntraOrgPermLogic()),
    ('accounts.User', AssocOrgPermLogic()),
)
