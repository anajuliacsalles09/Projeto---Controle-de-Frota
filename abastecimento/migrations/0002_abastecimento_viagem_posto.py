from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('abastecimento', '0001_initial'),
        ('viagem', '0006_viagem_distancia_default'),
    ]
    operations = [
        migrations.AddField(
            model_name='abastecimento', name='viagem',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='abastecimentos', to='viagem.viagem'),
        ),
        migrations.AddField(
            model_name='abastecimento', name='nome_posto',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Nome do posto'),
        ),
    ]
