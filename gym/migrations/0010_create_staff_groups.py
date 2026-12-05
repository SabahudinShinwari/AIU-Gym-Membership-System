from django.db import migrations


GROUP_NAMES = ('Finance', 'Student Affairs')


def create_staff_groups(apps, schema_editor):
	Group = apps.get_model('auth', 'Group')
	for name in GROUP_NAMES:
		Group.objects.get_or_create(name=name)


class Migration(migrations.Migration):

	dependencies = [
		('gym', '0009_membershipapplication_corrected_full_name_and_more'),
	]

	operations = [
		migrations.RunPython(create_staff_groups, migrations.RunPython.noop),
	]
