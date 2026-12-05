from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('viagem', '0005_tipo_e_viagem_relacionada')]
    operations = [migrations.AlterField(
        model_name='viagem', name='distancia', field=models.FloatField(default=0),
    )]
