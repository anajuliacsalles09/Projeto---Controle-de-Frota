from decimal import Decimal

from django.db import migrations, models
from django.utils import timezone


def registrar_referencias_existentes(apps, schema_editor):
    Veiculo = apps.get_model('veiculo', 'Veiculo')
    Viagem = apps.get_model('viagem', 'Viagem')
    HistoricoQuilometragem = apps.get_model('veiculo', 'HistoricoQuilometragem')
    banco = schema_editor.connection.alias
    corte = timezone.now()

    for veiculo in Veiculo.objects.using(banco).all().iterator():
        viagens = Viagem.objects.using(banco).filter(
            veiculo_id=veiculo.pk,
            status='Concluída',
            concluida_em__isnull=False,
        )
        correcoes = HistoricoQuilometragem.objects.using(banco).filter(
            veiculo_id=veiculo.pk,
            tipo='CORRECAO',
        ).order_by('-criada_em', '-pk')
        correcao = correcoes.first()
        base = Decimal(str(correcao.valor_novo if correcao else veiculo.quilometragem_inicial))
        if correcao:
            viagens_para_estimar = viagens.filter(concluida_em__gt=correcao.criada_em)
        else:
            viagens_para_estimar = viagens
        acumulada = sum(
            (Decimal(str(valor or 0)) for valor in viagens.values_list('distancia', flat=True)),
            Decimal('0'),
        )
        atual = base + sum(
            (Decimal(str(valor or 0)) for valor in viagens_para_estimar.values_list('distancia', flat=True)),
            Decimal('0'),
        )
        Veiculo.objects.using(banco).filter(pk=veiculo.pk).update(
            quilometragem_base_atual=atual,
            quilometragem_base_em=corte,
            quilometragem_acumulada_base=acumulada,
            quilometragem_acumulada_desde=corte,
        )


class Migration(migrations.Migration):
    dependencies = [
        ('veiculo', '0006_quilometragem_inicial_historico'),
        ('viagem', '0009_viagem_concluida_em'),
    ]

    operations = [
        migrations.AddField(
            model_name='veiculo',
            name='quilometragem_base_atual',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=18, null=True, verbose_name='Referência de quilometragem atual (km)'),
        ),
        migrations.AddField(
            model_name='veiculo',
            name='quilometragem_base_em',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='veiculo',
            name='quilometragem_acumulada_base',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=18, verbose_name='Quilometragem histórica acumulada (km)'),
        ),
        migrations.AddField(
            model_name='veiculo',
            name='quilometragem_acumulada_desde',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.RunPython(registrar_referencias_existentes, migrations.RunPython.noop),
    ]
