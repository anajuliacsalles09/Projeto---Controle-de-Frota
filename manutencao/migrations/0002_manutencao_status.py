from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('manutencao', '0001_initial')]
    operations = [
        migrations.AddField(
            model_name='manutencao', name='status',
            field=models.CharField(choices=[('ATIVA', 'Ativa'), ('CONCLUIDA', 'Concluída')], default='CONCLUIDA', max_length=12),
        ),
        migrations.AlterField(
            model_name='manutencao', name='status',
            field=models.CharField(choices=[('ATIVA', 'Ativa'), ('CONCLUIDA', 'Concluída')], default='ATIVA', max_length=12),
        ),
    ]
