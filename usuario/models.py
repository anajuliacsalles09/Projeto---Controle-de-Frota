from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.models import Group, Permission, User
from django.db.models import Q
from django.db import models
from django.core.exceptions import ValidationError


class Usuario(User):

    veiculo = models.OneToOneField(
        'veiculo.Veiculo',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='funcionario',
        verbose_name='Veículo',
    )

    TIPOS_USUARIO = [
        ('ADMIN', 'Administrador'),
        ('FUNCIONARIO', 'Funcionário'),
    ]

    nome = models.CharField(max_length=100)
    cpf = models.CharField(max_length=14)
    telefone = models.CharField(max_length=20)
    rua = models.CharField(max_length=100)
    bairro = models.CharField(max_length=100)
    cep = models.CharField(max_length=20)
    numero = models.IntegerField()
    logradouro = models.CharField(max_length=100)

    tipo = models.CharField(
        max_length=15,
        choices=TIPOS_USUARIO,
        default='FUNCIONARIO',
        verbose_name='Tipo de usuário'
    )

    def __str__(self):
        return self.nome

    def validar_vinculo_veiculo(self):
        from viagem.models import Viagem
        anterior = Usuario.objects.filter(pk=self.pk).values('veiculo_id', 'tipo').first() if self.pk else None
        if anterior and (anterior['veiculo_id'] != self.veiculo_id or anterior['tipo'] != self.tipo):
            if Viagem.objects.filter(
                Q(usuario_id=self.pk) | Q(veiculo_id=anterior['veiculo_id']),
                status=Viagem.EM_ANDAMENTO,
            ).exists():
                raise ValidationError('Não é possível trocar o veículo ou o perfil do motorista durante uma viagem em andamento.')
        if self.veiculo_id and (anterior is None or anterior['veiculo_id'] != self.veiculo_id):
            if Viagem.objects.filter(veiculo_id=self.veiculo_id, status=Viagem.EM_ANDAMENTO).exists():
                raise ValidationError('O veículo selecionado está em viagem e não pode ser atribuído a outro motorista.')

    def clean(self):
        super().clean()
        self.validar_vinculo_veiculo()

    def save(self, *args, **kwargs):
        self.validar_vinculo_veiculo()
        super().save(*args, **kwargs)


EMPLOYEE_GROUP = 'Funcionario'


def is_administrator(user):
    return user.is_authenticated and (
        user.is_superuser or Usuario.objects.filter(pk=user.pk, tipo='ADMIN').exists()
    )


EMPLOYEE_PERMISSIONS = (
    ('abastecimento', 'add_abastecimento'),
    ('abastecimento', 'view_abastecimento'),
    ('veiculo', 'view_veiculo'),
    ('viagem', 'view_viagem'),
)


def employee_group(using='default'):
    group, created = Group.objects.using(using).get_or_create(name=EMPLOYEE_GROUP)
    if created:
        query = Q()
        for app_label, codename in EMPLOYEE_PERMISSIONS:
            query |= Q(content_type__app_label=app_label, codename=codename)
        group.permissions.set(Permission.objects.using(using).filter(query))
    return group


def sync_employee_group(user, using='default'):
    if user.tipo == 'FUNCIONARIO':
        user.groups.add(employee_group(using))
    else:
        user.groups.remove(*user.groups.filter(name=EMPLOYEE_GROUP))


@receiver(post_save, sender=Usuario, dispatch_uid='usuario.employee_permissions')
def assign_employee_permissions(sender, instance, raw=False, using='default', **kwargs):
    if raw:
        return
    sync_employee_group(instance, using)
