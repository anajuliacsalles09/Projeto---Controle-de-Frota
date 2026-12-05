from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('veiculo', '0003_observacaoveiculo')]
    operations = [migrations.AlterField(
        model_name='veiculo', name='status',
        field=models.CharField(blank=True, default='Parado', max_length=50),
    )]
