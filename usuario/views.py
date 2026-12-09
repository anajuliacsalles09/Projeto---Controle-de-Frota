from django.db import transaction
from django.db.models.deletion import ProtectedError
from .models import is_administrator, Usuario
from django.core.exceptions import PermissionDenied
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404, resolve_url
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_not_required, login_required, permission_required
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.sites.shortcuts import get_current_site
from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import F, Q
from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.urls import reverse
from django.utils.http import urlencode, url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods
from .forms import UsuarioForm, UsuarioUpdateForm


def _proximo_destino(request):
    destino = request.GET.get('next', '') or request.POST.get('next', '')
    return _destino_seguro(request, destino)


def _destino_seguro(request, destino):
    if url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destino
    return ''


def _url_acesso(nome, destino, **kwargs):
    url = reverse(nome, kwargs=kwargs or None)
    return f'{url}?{urlencode({"next": destino})}' if destino else url


@login_not_required
@sensitive_post_parameters()
@csrf_protect
@never_cache
@require_http_methods(['GET', 'HEAD', 'POST'])
def conta_login(request):
    if request.user.is_authenticated:
        return redirect('dashboard')

    dados = request.POST if request.method == 'POST' else None
    form = AuthenticationForm(request, data=dados)
    if request.method == 'POST' and form.is_valid():
        login(request, form.get_user())
        return redirect('dashboard')

    site = get_current_site(request)
    return render(request, 'usuario/login.html', {
        'form': form,
        'next': _destino_seguro(request, request.POST.get('next', request.GET.get('next', ''))),
        'site': site,
        'site_name': site.name,
    })


@csrf_protect
@never_cache
@require_http_methods(['POST', 'OPTIONS'])
def conta_logout(request):
    if request.method == 'OPTIONS':
        response = HttpResponse()
        response.headers['Allow'] = 'POST, OPTIONS'
        return response

    logout(request)
    destino = _destino_seguro(request, request.POST.get('next', request.GET.get('next', '')))
    if not destino:
        destino = resolve_url(settings.LOGOUT_REDIRECT_URL) if settings.LOGOUT_REDIRECT_URL else request.path
    if destino != request.get_full_path():
        return HttpResponseRedirect(destino)

    site = get_current_site(request)
    return render(request, 'registration/logged_out.html', {
        'site': site, 'site_name': site.name, 'title': _('Logged out'), 'subtitle': None,
    })


@require_GET
def escolher_acesso(request, perfil=None):
    # Mantem links antigos funcionando com o formulario unico.
    return redirect(_url_acesso('login', _proximo_destino(request)))


@login_required
@permission_required('usuario.add_usuario', raise_exception=True)
def usuario_register(request):
    if not is_administrator(request.user):
        raise PermissionDenied
    # Compatibilidade com o endereço antigo, agora sem cadastro público.
    return redirect('usuario_create')


@login_required
@permission_required('usuario.view_usuario', raise_exception=True)
def usuario_list(request):
    if not is_administrator(request.user):
        raise PermissionDenied

    objetos = User.objects.annotate(
        nome=F('usuario__nome'),
        cpf=F('usuario__cpf'),
        tipo=F('usuario__tipo'),
        perfil_id=F('usuario__pk'),
    ).order_by('nome', 'username')
    administradores = Q(is_superuser=True) | Q(usuario__tipo='ADMIN')
    quantidade_usuarios = objetos.count()
    quantidade_administradores = objetos.filter(administradores).count()
    quantidade_funcionarios = objetos.exclude(administradores).count()

    return render(
        request,
        'usuario/usuario_list.html',
        {
            'objetos': objetos,
            'quantidade_usuarios': quantidade_usuarios,
            'quantidade_administradores': quantidade_administradores,
            'quantidade_funcionarios': quantidade_funcionarios
        }
    )


@login_required
@permission_required('usuario.add_usuario', raise_exception=True)
def usuario_create(request):
    if not is_administrator(request.user):
        raise PermissionDenied

    if request.method == 'POST':
        form = UsuarioForm(request.POST)

        if form.is_valid():
            form.save()

            messages.success(
                request,
                'Usuário cadastrado com sucesso!'
            )

            return redirect('usuario_list')
        else:
            messages.error(
                request,
                'Não foi possível cadastrar. Verifique os campos.'
            )

    else:
        form = UsuarioForm()

    return render(
        request,
        'usuario/usuario_form.html',
        {'form': form}
    )


@login_required
@permission_required('usuario.view_usuario', raise_exception=True)
def usuario_detail(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied

    objeto = get_object_or_404(Usuario, pk=pk)

    return render(
        request,
        'usuario/usuario_detail.html',
        {'objeto': objeto}
    )


@login_required
@permission_required('usuario.change_usuario', raise_exception=True)
def usuario_update(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied

    objeto = get_object_or_404(Usuario, pk=pk)

    if request.method == 'POST':
        form = UsuarioUpdateForm(request.POST, instance=objeto)

        if form.is_valid():
            form.save()

            messages.success(
                request,
                'Usuário atualizado com sucesso!'
            )

            return redirect('usuario_detail', pk=objeto.pk)
        else:
            messages.error(
                request,
                'Não foi possível atualizar. Verifique os campos.'
            )

    else:
        form = UsuarioUpdateForm(instance=objeto)

    return render(
        request,
        'usuario/usuario_form.html',
        {
            'form': form,
            'objeto': objeto
        }
    )


@login_required
@permission_required('usuario.delete_usuario', raise_exception=True)
def usuario_delete(request, pk):
    if not is_administrator(request.user):
        raise PermissionDenied

    objeto = get_object_or_404(Usuario, pk=pk)

    if request.method == 'POST':
        try:
            with transaction.atomic():
                objeto.delete()
        except ProtectedError:
            messages.error(request, 'Este registro possui vínculos ou histórico operacional e não pode ser excluído.')
            return redirect('usuario_detail', pk=objeto.pk)

        messages.success(
            request,
            'Usuário excluído com sucesso!'
        )

        return redirect('usuario_list')

    return render(
        request,
        'usuario/usuario_confirm_delete.html',
        {'objeto': objeto}
    )


class EmployeeScopeMiddleware:
    """Restringe funcionários às telas de veículo e viagens próprias."""

    allowed_prefixes = ('/veiculos/', '/viagens/', '/abastecimentos/', '/cargas/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated and not is_administrator(user):
            path = request.path_info
            if path not in ('/', '/usuarios/logout/') and not path.startswith(self.allowed_prefixes):
                raise PermissionDenied
        return self.get_response(request)


def account_permissions(request):
    return {
        'can_register_users': is_administrator(request.user)
        and request.user.has_perm('usuario.add_usuario'),
    }
