import django.core.validators
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('veiculo', '0005_veiculo_observacoes'),
    ]

    operations = [
        migrations.RenameField(
            model_name='veiculo',
            old_name='quilometragem',
            new_name='quilometragem_inicial',
        ),
        migrations.AlterField(
            model_name='veiculo',
            name='quilometragem_inicial',
            field=models.FloatField(
                validators=[django.core.validators.MinValueValidator(0)],
                verbose_name='Quilometragem inicial (km)',
            ),
        ),
        migrations.CreateModel(
            name='HistoricoQuilometragem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('tipo', models.CharField(choices=[('INICIAL', 'Alteração da quilometragem inicial'), ('CORRECAO', 'Correção da quilometragem atual')], max_length=10)),
                ('valor_anterior', models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ('valor_novo', models.DecimalField(decimal_places=6, max_digits=18)),
                ('criada_em', models.DateTimeField(auto_now_add=True)),
                ('motivo', models.TextField()),
                ('responsavel', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='correcoes_quilometragem', to=settings.AUTH_USER_MODEL)),
                ('veiculo', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='quilometragem_historico', to='veiculo.veiculo')),
            ],
            options={'ordering': ['-criada_em', '-pk']},
        ),
    ]
