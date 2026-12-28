"""The radio ID (MDC) lists: whose IDs a list or file holds, who is waiting for one, IDs two share, and the Motorola
CPS2 contact file's format. The pages and downloads are in ``views.py``; Home counts from here too."""
from django.contrib.auth import get_user_model
from django.db.models import Q

from helpers.challenges import Role, still_here, with_role

from .models import Radio, mdc_key


def with_mdc(rows):
    """Those of ``rows`` (people or radios) that have a radio ID."""
    return rows.exclude(mdc__isnull=True).exclude(mdc='')


def members_by_mdc():
    """The names of the members who send each MDC, by the part of it the radios use."""
    found = {}
    for first, last, mdc in with_mdc(get_user_model().objects).values_list('first_name', 'last_name', 'mdc'):
        found.setdefault(mdc_key(mdc), []).append(first + " " + last)  # as User.name
    return found


#: Whose radio IDs the page and the two files can be kept to (``?who=``), and the roles each choice keeps (#888).
#: Anything else is everyone. LNL's own radios are always listed.
MDC_WHO = {'active': (Role.ACTIVE, Role.OFFICER), 'alumni': (Role.ALUMNI,)}


def people_with_mdc(who=None):
    """The people with a radio ID, kept to one of ``MDC_WHO`` when ``who`` names it. Everyone takes in deactivated
    accounts, since the ID is still theirs; one of the kinds doesn't."""
    users = with_mdc(get_user_model().objects)
    if who in MDC_WHO:
        users = users.filter(still_here(), pk__in=get_user_model().objects.filter(
            with_role(*MDC_WHO[who])).values('pk'))
    return users


def radios_with_mdc():
    """LNL's own radios that have a radio ID. One saved in the admin may have none yet."""
    return with_mdc(Radio.objects.lnl())


def _members():
    return get_user_model().objects.filter(still_here(), with_role(Role.OFFICER, Role.ACTIVE, Role.AWAY)).distinct()


def waiting_for_mdc():
    """Officers, Active and Away members who agreed to the repeater guidelines and have no radio ID yet: the
    Repeater Manager's to do, on Radio IDs and Home (docs/plans/radios.md, Phase 3)."""
    User = get_user_model()
    return _members().filter(Q(mdc__isnull=True) | Q(mdc=''), repeater_agreement__in=(User.AGREED, User.ON_PAPER))


def not_agreed():
    """Officers, Active and Away members never asked about the repeater guidelines, or who haven't answered. Someone
    who chose Not now isn't listed (R12)."""
    return _members().filter(repeater_agreement='')


def revoked():
    """Everyone whose repeater access the Repeater Manager revoked."""
    return get_user_model().objects.filter(still_here(), repeater_agreement=get_user_model().REVOKED)


def shared_mdcs():
    """Each MDC that more than one member or radio has, as ``(mdc, [names])``. Radios can't tell them apart."""
    holders = members_by_mdc()  # names and MDCs only: this is asked on Home too, and a whole account is 25 columns
    for name, mdc in radios_with_mdc().values_list('name', 'mdc'):
        holders.setdefault(mdc_key(mdc), []).append(name)
    return sorted((mdc, names) for mdc, names in holders.items() if len(names) > 1)


# Motorola CPS2's contact import for XPR radios: every column of its Contacts sheet, as (column key, column label).
# CPS2 wants both header rows, and every column present even when empty.
XPR_CONTACT_COLUMNS = (
    ('ContactName', 'Contact Name'),
    ('Delete_Contact', 'Delete_Contact'),
    ('Rename_Contact', 'Rename_Contact'),
    ('Comments', 'Comments'),
    ('Delete_FiveToneCalls', 'Delete_FiveToneCalls'),
    ('FiveToneCalls-S5CLDLL_5TTELEGRAM', 'Five Tone Calls - Telegram'),
    ('FiveToneCalls-S5CLDLL_5TCALLADD', 'Five Tone Calls - Address'),
    ('Delete_MDCCalls', 'Delete_MDCCalls'),
    ('MDCCalls-AU_CALLLSTID', 'MDC Calls - Call ID (Hex)'),
    ('MDCCalls-AU_MDCSYS', 'MDC Calls - MDC System'),
    ('MDCCalls-AU_RVRTPERS_Zone', 'MDC Calls - Revert Channel Zone'),
    ('MDCCalls-AU_RVRTPERS', 'MDC Calls - Revert Channel'),
    ('MDCCalls-AU_SPTPLDPL', 'MDC Calls - Strip TPL/DPL'),
    ('MDCCalls-AU_CALLTYPE', 'MDC Calls - Call Type'),
    ('Delete_QuikCallIICalls', 'Delete_QuikCallIICalls'),
    ('QuikCallIICalls-QU_QCIISYS', 'Quik CallII Calls - Quik-Call II System'),
    ('QuikCallIICalls-QU_RVRTPERS_Zone', 'Quik CallII Calls - Revert Channel Zone'),
    ('QuikCallIICalls-QU_RVRTPERS', 'Quik CallII Calls - Revert Channel'),
    ('QuikCallIICalls-QU_CALLFORMAT', 'Quik CallII Calls - Call Format'),
    ('QuikCallIICalls-QU_TONEATXFRE', 'Quik CallII Calls - Tone A Freq (Hz)'),
    ('QuikCallIICalls-QU_CODEA', 'Quik CallII Calls - Tone A Code'),
    ('QuikCallIICalls-QU_TONEBTXFRE', 'Quik CallII Calls - Tone B Freq (Hz)'),
    ('QuikCallIICalls-QU_CODEB', 'Quik CallII Calls - Tone B Code'),
    ('QuikCallIICalls-QU_STRIPPLDPL', 'Quik CallII Calls - Strip TPL/DPL'),
    ('Delete_DigitalCalls', 'Delete_DigitalCalls'),
    ('DigitalCalls-DU_CALLLSTID', 'Digital Calls - Call ID'),
    ('DigitalCalls-DU_ROUTETYPE', 'Digital Calls - Route Type'),
    ('DigitalCalls-DU_CALLPRCDTNEN', 'Digital Calls - Call Receive Tone'),
    ('DigitalCalls-DU_RINGTYPE', 'Digital Calls - Ring Style'),
    ('DigitalCalls-DU_TXTMSGALTTNTP', 'Digital Calls - Text Message Alert Tone'),
    ('DigitalCalls-DU_CALLTYPE', 'Digital Calls - Call Type'),
    ('DigitalCalls-DU_OVCMCALL', 'Digital Calls - DU_OVCMCALL'),
    ('Delete_CapacityPlusCalls', 'Delete_CapacityPlusCalls'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLLSTID', 'Capacity Plus Calls - Call ID'),
    ('CapacityPlusCalls-CAPPLUSUCL_ROUTETYPE', 'Capacity Plus Calls - Route Type'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLPRCDTNEN', 'Capacity Plus Calls - Call Receive Tone'),
    ('CapacityPlusCalls-CAPPLUSUCL_RINGTYPE', 'Capacity Plus Calls - Ring Style'),
    ('CapacityPlusCalls-CAPPLUSUCL_TXTMSGALTTNTP', 'Capacity Plus Calls - Text Message Alert Tone'),
    ('CapacityPlusCalls-CAPPLUSUCL_CALLTYPE', 'Capacity Plus Calls - Call Type'),
    ('Delete_PhoneCalls', 'Delete_PhoneCalls'),
    ('PhoneCalls-PHNUCLELL_CALLID', 'Phone Calls - Number'),
    ('PhoneCalls-PHNUCLELL_RINGTYPE', 'Phone Calls - Ring Type'),
)
XPR_CONTACT_NAME_LENGTH = 16  # the longest contact name CPS2 accepts
XPR_MDC_SYSTEM = 'LNL MDC 1200'  # the MDC system's name in the XPR codeplug; contacts must name it exactly


def xpr_contact_row(name, mdc):
    """One row in the CPS2 contact import, for a member or one of LNL's radios: an MDC private call to its radio ID"""
    row = dict.fromkeys((key for key, _ in XPR_CONTACT_COLUMNS), '')
    for key in ('Delete_Contact', 'Delete_FiveToneCalls', 'Delete_MDCCalls', 'MDCCalls-AU_SPTPLDPL',
                'Delete_QuikCallIICalls', 'Delete_DigitalCalls', 'Delete_CapacityPlusCalls', 'Delete_PhoneCalls'):
        row[key] = 'FALSE'
    row.update({
        'ContactName': name.strip()[:XPR_CONTACT_NAME_LENGTH],
        'MDCCalls-AU_CALLLSTID': '0x' + mdc.strip()[:4],
        'MDCCalls-AU_MDCSYS': XPR_MDC_SYSTEM,
        'MDCCalls-AU_RVRTPERS_Zone': 'None',
        'MDCCalls-AU_RVRTPERS': 'Selected',
        'MDCCalls-AU_CALLTYPE': 'Private Call',
    })
    return [row[key] for key, _ in XPR_CONTACT_COLUMNS]
