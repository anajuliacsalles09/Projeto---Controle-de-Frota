from django.db import migrations, models


def normalize_statuses(apps, schema_editor):
    Viagem = apps.get_model('viagem', 'Viagem')
    alias = schema_editor.connection.alias
    rows = list(Viagem.objects.using(alias).order_by('-pk'))
    active_users, active_vehicles = set(), set()
    for row in rows:
        old = (row.status or '').strip().lower()
        if old in ('concluída', 'concluida', 'concluido', 'finalizada', 'finalizado') or row.data_retorno:
            row.status = 'Concluída'
        elif old in ('em andamento', 'andamento', 'iniciada', 'iniciado') and row.data_saida:
            if row.usuario_id in active_users or row.veiculo_id in active_vehicles:
                row.status = 'Pendente'
            else:
                row.status = 'Em andamento'
                active_users.add(row.usuario_id)
                active_vehicles.add(row.veiculo_id)
        else:
            row.status = 'Pendente'
        row.save(update_fields=['status'], using=alias)


class Migration(migrations.Migration):
    dependencies = [
        ('viagem', '0003_alter_viagem_valor_resultado'),
        ('usuario', '0006_usuario_veiculo_and_employee_scope'),
        ('veiculo', '0003_observacaoveiculo'),
    ]
    operations = [
        migrations.AlterField(model_name='viagem', name='data_saida', field=models.DateField(blank=True, null=True)),
        migrations.AlterField(model_name='viagem', name='data_retorno', field=models.DateField(blank=True, null=True, verbose_name='Data de chegada')),
        migrations.RunPython(normalize_statuses, migrations.RunPython.noop),
        migrations.AlterField(model_name='viagem', name='status', field=models.CharField(choices=[('Pendente', 'Pendente'), ('Em andamento', 'Em andamento'), ('Concluída', 'Concluída')], default='Pendente', max_length=20)),
        migrations.AddConstraint(model_name='viagem', constraint=models.UniqueConstraint(condition=models.Q(('status', 'Em andamento')), fields=('usuario',), name='viagem_funcionario_uma_em_andamento')),
        migrations.AddConstraint(model_name='viagem', constraint=models.UniqueConstraint(condition=models.Q(('status', 'Em andamento')), fields=('veiculo',), name='viagem_veiculo_uma_em_andamento')),
    ]
