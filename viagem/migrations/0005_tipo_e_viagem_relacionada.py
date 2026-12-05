from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [('viagem', '0004_workflow_status_and_dates')]
    operations = [
        migrations.AddField(
            model_name='viagem', name='tipo',
            field=models.CharField(choices=[('IDA', 'Ida'), ('VOLTA', 'Volta')], default='IDA', max_length=5),
        ),
        migrations.AddField(
            model_name='viagem', name='viagem_relacionada',
            field=models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='viagem_de_volta', to='viagem.viagem', verbose_name='Viagem de ida relacionada'),
        ),
    ]
