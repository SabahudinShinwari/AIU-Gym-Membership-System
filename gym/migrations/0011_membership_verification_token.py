import uuid

from django.db import migrations, models


def populate_verification_tokens(apps, schema_editor):
	Membership = apps.get_model('gym', 'Membership')
	for membership in Membership.objects.filter(verification_token__isnull=True).iterator():
		membership.verification_token = uuid.uuid4()
		membership.save(update_fields=['verification_token'])


class Migration(migrations.Migration):

	dependencies = [
		('gym', '0010_create_staff_groups'),
	]

	operations = [
		migrations.AddField(
			model_name='membership',
			name='verification_token',
			field=models.UUIDField(blank=True, editable=False, null=True),
		),
		migrations.RunPython(populate_verification_tokens, migrations.RunPython.noop),
		migrations.AlterField(
			model_name='membership',
			name='verification_token',
			field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
		),
	]
