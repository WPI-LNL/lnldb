"""Model names in sentence case, as the rest of the admin has them. Nothing changes in the database."""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0027_workday_funds'),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='balancecheckpoint',
            options={'ordering': ('account__code', '-as_of'), 'verbose_name': 'Workday balance'},
        ),
        migrations.AlterModelOptions(
            name='bookstransfer',
            options={'ordering': ('-at', '-pk'), 'permissions': (('transfer_books', 'Export the books file, or import one (with superuser)'),), 'verbose_name': 'books transfer', 'verbose_name_plural': 'books exports and imports'},
        ),
        migrations.AlterModelOptions(
            name='budgetcategory',
            options={'ordering': ('sort_order', 'name', 'pk'), 'verbose_name': 'budget category', 'verbose_name_plural': 'budget categories'},
        ),
        migrations.AlterModelOptions(
            name='columnalias',
            options={'ordering': ('canonical', 'alias'), 'verbose_name': 'CSV column alias', 'verbose_name_plural': 'CSV column aliases'},
        ),
        migrations.AlterModelOptions(
            name='financesettings',
            options={'verbose_name': 'finance configuration', 'verbose_name_plural': 'finance configuration'},
        ),
        migrations.AlterModelOptions(
            name='fiscalyearclose',
            options={'ordering': ('-fiscal_year',), 'permissions': (('close_fiscalyear', 'Close a fiscal year and record its year-end transfers'),), 'verbose_name': 'fiscal year close'},
        ),
        migrations.AlterModelOptions(
            name='frlineitem',
            options={'ordering': ('sort_order', 'pk'), 'verbose_name': 'funding request line item'},
        ),
        migrations.AlterModelOptions(
            name='fundingrequest',
            options={'ordering': ('-fiscal_year', 'name'), 'permissions': (('manage_fundingrequest', 'Create and edit funding requests'),), 'verbose_name': 'funding request'},
        ),
        migrations.AlterModelOptions(
            name='fundsource',
            options={'ordering': ('sort_order', 'name'), 'verbose_name': 'fund source'},
        ),
        migrations.AlterModelOptions(
            name='fundtransfer',
            options={'ordering': ('-date', '-pk'), 'verbose_name': 'fund transfer'},
        ),
        migrations.AlterModelOptions(
            name='multibilling',
            options={'ordering': ('-date_billed', 'date_paid'), 'verbose_name': 'multi-bill'},
        ),
        migrations.AlterModelOptions(
            name='multibillingcharge',
            options={'ordering': ('pk',), 'verbose_name': 'multi-bill charge'},
        ),
        migrations.AlterModelOptions(
            name='multibillingemail',
            options={'verbose_name': 'multi-bill email'},
        ),
        migrations.AlterModelOptions(
            name='nobillneeded',
            options={'verbose_name': 'no bill needed', 'verbose_name_plural': 'no bill needed'},
        ),
        migrations.AlterModelOptions(
            name='parsedtransaction',
            options={'ordering': ('-effective_date', '-pk'), 'permissions': (('view_subledger', 'View the financial subledger'), ('edit_subledger', 'Create and edit subledger entries'), ('settle_subledger', 'Settle Workday lines'), ('view_subledger_receipts', 'View uploaded receipts')), 'verbose_name': 'subledger entry', 'verbose_name_plural': 'subledger entries'},
        ),
        migrations.AlterModelOptions(
            name='partitioncode',
            options={'ordering': ('code',), 'verbose_name': 'partition code'},
        ),
        migrations.AlterModelOptions(
            name='projecttag',
            options={'permissions': (('manage_projecttag', 'Create and edit project tags'),), 'verbose_name': 'project tag'},
        ),
        migrations.AlterModelOptions(
            name='purchaseorder',
            options={'ordering': ('-document_date', '-number'), 'verbose_name': 'purchase order'},
        ),
        migrations.AlterModelOptions(
            name='purchaseorderline',
            options={'ordering': ('purchase_order', 'line_number'), 'verbose_name': 'purchase order line'},
        ),
        migrations.AlterModelOptions(
            name='revenuesource',
            options={'ordering': ('sort_order', 'name'), 'verbose_name': 'non-event revenue source'},
        ),
        migrations.AlterModelOptions(
            name='ruleoverride',
            options={'ordering': ('-created_on', '-pk'), 'verbose_name': 'override'},
        ),
        migrations.AlterModelOptions(
            name='servicecolor',
            options={'ordering': ('category__name',), 'verbose_name': 'service color'},
        ),
        migrations.AlterModelOptions(
            name='spendcategory',
            options={'ordering': ('sort_order', 'name'), 'verbose_name': 'LNL spend category', 'verbose_name_plural': 'LNL spend categories'},
        ),
        migrations.AlterModelOptions(
            name='suggestionrule',
            options={'ordering': ('priority', 'pk'), 'verbose_name': 'spend category suggestion rule'},
        ),
        migrations.AlterModelOptions(
            name='workdayfund',
            options={'ordering': ('sort_order', 'number'), 'verbose_name': 'Workday fund'},
        ),
        migrations.AlterModelOptions(
            name='workdaytransaction',
            options={'ordering': ('-accounting_date', '-pk'), 'permissions': (('import_workdaytransaction', 'Import Workday CSV exports'),), 'verbose_name': 'Workday transaction'},
        ),
    ]
