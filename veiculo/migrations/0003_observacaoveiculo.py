from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('veiculo', '0002_veiculo_cor'), ('usuario', '0006_usuario_veiculo_and_employee_scope')]
    operations = [migrations.CreateModel(
        name='ObservacaoVeiculo',
        fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('texto', models.TextField(max_length=1000)),
            ('criada_em', models.DateTimeField(auto_now_add=True)),
            ('usuario', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='usuario.usuario')),
            ('veiculo', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='historico_observacoes', to='veiculo.veiculo')),
        ],
        options={'ordering': ['-criada_em', '-pk']},
    )]
