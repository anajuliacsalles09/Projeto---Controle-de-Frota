from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('veiculo', '0004_veiculo_status_default')]
    operations = [migrations.AddField(
        model_name='veiculo', name='observacoes',
        field=models.TextField(blank=True, default=''),
    )]
