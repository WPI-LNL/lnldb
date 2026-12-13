"""Keeping charge lines classified: a line saved anywhere is classified by the rules, and a copied event's lines keep
what a person decided about the original's."""
from django.db.models.signals import post_save

from analytics.classify import ensure_classified, line_for_stored
from analytics.models import ChargeClassification, ChargeSplit


def classify_saved(sender, instance, created=False, raw=False, **kwargs):
    """Run the rules on a rental, one-off charge or multi-bill charge just saved. A row a person set stays as it is."""
    if raw:
        return
    ensure_classified([line_for_stored(instance)])


def keep_on_copy(sender, original, copy, **kwargs):
    """A copied line keeps what a person decided about the original, splits and all, so a weekly series is classified
    once. A rule's answer needs no copying: the rules have already classified the copy the same way."""
    kept = ChargeClassification.objects.filter(**{_field(original): original}).first()
    if kept is None or not (kept.source == ChargeClassification.HAND or kept.reviewed):
        return
    row = ChargeClassification.objects.filter(**{_field(copy): copy}).first() or \
        ChargeClassification(**{_field(copy): copy})
    for name in ('kind_id', 'equipment_type_id', 'vendor_id', 'source', 'rule_id', 'reviewed', 'split_note',
                 'updated_by_id'):
        setattr(row, name, getattr(kept, name))
    row.save()
    row.splits.all().delete()
    ChargeSplit.objects.bulk_create(ChargeSplit(classification=row, equipment_type_id=split.equipment_type_id,
                                                amount=split.amount, notes=split.notes)
                                    for split in kept.splits.all())


def _field(row):
    from events.models import EventArbitrary, Rental
    if isinstance(row, Rental):
        return ChargeClassification.RENTAL
    if isinstance(row, EventArbitrary):
        return ChargeClassification.ONEOFF
    return ChargeClassification.MULTIBILL


def connect():
    from events.copying import line_copied
    from events.models import EventArbitrary, Rental
    from finance.models import MultiBillingCharge
    for model in (Rental, EventArbitrary, MultiBillingCharge):
        post_save.connect(classify_saved, sender=model, weak=False,
                          dispatch_uid='analytics.classify.%s' % model.__name__)
    line_copied.connect(keep_on_copy, weak=False, dispatch_uid='analytics.keep_on_copy')
