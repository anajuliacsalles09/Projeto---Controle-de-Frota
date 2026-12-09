from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('viagem', '0011_alter_viagem_status_alter_viagem_usuario_and_more')]

    operations = [
        migrations.AddField(
            model_name='viagem',
            name='frete_legado',
            field=models.BooleanField(default=True, editable=False),
            preserve_default=False,
        ),
        migrations.AlterField(
            model_name='viagem',
            name='frete_legado',
            field=models.BooleanField(default=False, editable=False),
        ),
        migrations.AlterField(
            model_name='viagem',
            name='valor_frete',
            field=models.FloatField(default=0),
        ),
    ]
