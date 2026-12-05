from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('viagem', '0008_viagem_selected_city_coordinates'),
    ]

    operations = [
        migrations.AddField(
            model_name='viagem',
            name='concluida_em',
            field=models.DateTimeField(blank=True, db_index=True, null=True),
        ),
    ]
