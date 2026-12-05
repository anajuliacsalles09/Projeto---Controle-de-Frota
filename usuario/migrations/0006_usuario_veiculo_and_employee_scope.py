from django.db import migrations, models
import django.db.models.deletion


def restrict_employee_permissions(apps, schema_editor):
    alias = schema_editor.connection.alias
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    group, _ = Group.objects.using(alias).get_or_create(name='Funcionario')
    allowed = []
    for app_label, model, codename in (
        ('veiculo', 'veiculo', 'view_veiculo'),
        ('viagem', 'viagem', 'view_viagem'),
    ):
        content_type = ContentType.objects.using(alias).filter(
            app_label=app_label, model=model
        ).first()
        if content_type:
            permission = Permission.objects.using(alias).filter(
                content_type=content_type, codename=codename
            ).first()
            if permission:
                allowed.append(permission)
    group.permissions.set(allowed)


class Migration(migrations.Migration):
    dependencies = [
        ('usuario', '0005_permissoes_funcionario'),
        ('veiculo', '0002_veiculo_cor'),
    ]

    operations = [
        migrations.AddField(
            model_name='usuario',
            name='veiculo',
            field=models.OneToOneField(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name='funcionario', to='veiculo.veiculo',
                verbose_name='Veículo',
            ),
        ),
        migrations.RunPython(restrict_employee_permissions, migrations.RunPython.noop),
    ]
