from django.core.exceptions import PermissionDenied

from .permissions import is_administrator


class EmployeeScopeMiddleware:
    """Restringe funcionários às telas de veículo e viagens próprias."""

    allowed_prefixes = ('/veiculos/', '/viagens/', '/abastecimentos/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated and not is_administrator(user):
            path = request.path_info
            if path not in ('/', '/usuarios/logout/') and not path.startswith(self.allowed_prefixes):
                raise PermissionDenied
        return self.get_response(request)
