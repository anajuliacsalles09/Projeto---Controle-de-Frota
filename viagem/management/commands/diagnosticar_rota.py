from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from viagem.models import PROFILE, TIMEOUT_SECONDS, RouteServiceError, diagnose_route


class Command(BaseCommand):
    help = 'Diagnostica geocodificação e cálculo real de rota sem exibir credenciais.'

    def add_arguments(self, parser):
        parser.add_argument('--origin', default='Guanambi – BA')
        parser.add_argument('--destination', default='Belo Horizonte – MG')

    def handle(self, *args, **options):
        if settings.ROUTE_PROVIDER == 'valhalla':
            self.stdout.write('Diagnóstico da integração Valhalla/FOSSGIS')
            self.stdout.write('Busca de municípios: base local. Rotas sem chave de API.')
            self.stdout.write('Perfil: truck')
        else:
            self.stdout.write('Diagnóstico da integração OpenRouteService/HeiGIT')
            self.stdout.write(
                'Chave disponível no processo Django: '
                + ('sim (valor oculto)' if settings.OPENROUTESERVICE_API_KEY else 'não')
            )
            self.stdout.write('Autenticação: cabeçalho Authorization (valor oculto)')
            self.stdout.write(f'Perfil: {PROFILE}')
        self.stdout.write(f'Timeout por chamada: {TIMEOUT_SECONDS} s')

        try:
            route = diagnose_route(
                options['origin'], options['destination'], diagnostic=self._report,
            )
        except RouteServiceError as error:
            self.stdout.write(self.style.ERROR(f'Resultado: falha ({type(error).__name__}).'))
            raise CommandError('Diagnóstico encerrado com falha; consulte as etapas acima.') from None
        except Exception as error:
            self.stdout.write(self.style.ERROR(
                f'Resultado: falha inesperada ({type(error).__name__}).'
            ))
            raise CommandError('Diagnóstico encerrado com falha inesperada.') from None

        origin = route['origin']
        destination = route['destination']
        self.stdout.write(self.style.SUCCESS('Resultado: rota calculada com sucesso.'))
        self.stdout.write(
            f"Origem: {origin['label']} "
            f"(longitude, latitude: {origin['longitude']}, {origin['latitude']})"
        )
        self.stdout.write(
            f"Destino: {destination['label']} "
            f"(longitude, latitude: {destination['longitude']}, {destination['latitude']})"
        )
        self.stdout.write(f"Distância prevista: {route['distance_km']} km")

    def _report(self, event):
        self.stdout.write(f"\nEtapa: {event['stage']}")
        if event.get('method'):
            self.stdout.write(f"Método: {event['method']}")
        self.stdout.write(f"Endpoint: {event['endpoint']}")
        status = event.get('http_status')
        self.stdout.write(f"HTTP: {status if status is not None else 'sem resposta HTTP'}")
        if event.get('api_message'):
            self.stdout.write(f"Mensagem: {event['api_message']}")
        if event.get('exception_type'):
            self.stdout.write(f"Exceção: {event['exception_type']}")
