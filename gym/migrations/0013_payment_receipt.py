from django.db import migrations, models
class Migration(migrations.Migration):
    dependencies = [('gym', '0012_membershipapplication_one_active_application_per_student')]
    operations = [migrations.AddField(model_name='payment', name='receipt', field=models.BinaryField(null=True, blank=True, editable=False)), migrations.AddField(model_name='payment', name='receipt_type', field=models.CharField(max_length=40, blank=True))]
