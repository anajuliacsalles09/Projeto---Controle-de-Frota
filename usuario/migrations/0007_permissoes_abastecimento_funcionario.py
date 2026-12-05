from django.db import migrations


def allow_employee_fueling(apps, schema_editor):
    alias = schema_editor.connection.alias
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    group, _ = Group.objects.using(alias).get_or_create(name='Funcionario')
    allowed = []
    for app_label, model, codenames in (
        ('veiculo', 'veiculo', ('view_veiculo',)),
        ('viagem', 'viagem', ('view_viagem',)),
        ('abastecimento', 'abastecimento', ('view_abastecimento', 'add_abastecimento')),
    ):
        content_type = ContentType.objects.using(alias).filter(app_label=app_label, model=model).first()
        if content_type:
            allowed.extend(Permission.objects.using(alias).filter(content_type=content_type, codename__in=codenames))
    group.permissions.set(allowed)


class Migration(migrations.Migration):
    dependencies = [('usuario', '0006_usuario_veiculo_and_employee_scope'), ('abastecimento', '0002_abastecimento_viagem_posto')]
    operations = [migrations.RunPython(allow_employee_fueling, migrations.RunPython.noop)]
