import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('veiculo', '0007_referencias_quilometragem'),
        ('viagem', '0009_viagem_concluida_em'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='HistoricoQuilometragemViagem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('AJUSTE', 'Ajuste administrativo da distância'), ('REPROCESSAMENTO', 'Reprocessamento da sequência')], max_length=20)),
                ('distancia_anterior', models.FloatField()),
                ('distancia_nova', models.FloatField()),
                ('km_saida_anterior', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('km_saida_nova', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('km_chegada_anterior', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('km_chegada_nova', models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True)),
                ('motivo', models.TextField()),
                ('criada_em', models.DateTimeField(auto_now_add=True)),
                ('responsavel', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ajustes_quilometragem_viagem', to=settings.AUTH_USER_MODEL)),
                ('viagem', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='historico_quilometragem', to='viagem.viagem')),
            ],
            options={'ordering': ['-criada_em', '-pk']},
        ),
    ]
