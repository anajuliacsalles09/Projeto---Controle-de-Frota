
from django.urls import path
from . import views

urlpatterns = [
    path('', views.viagem_list, name='viagem_list'),
    path('sugestoes-cidades/', views.viagem_city_suggestions, name='viagem_city_suggestions'),
    path('previsualizar-rota/', views.viagem_route_preview, name='viagem_route_preview'),
    path('cadastrar/', views.viagem_create, name='viagem_create'),
    path('<int:pk>/', views.viagem_detail, name='viagem_detail'),
    path('<int:pk>/iniciar/', views.viagem_iniciar, name='viagem_iniciar'),
    path('<int:pk>/concluir/', views.viagem_concluir, name='viagem_concluir'),
    path('<int:pk>/cancelar/', views.viagem_cancelar, name='viagem_cancelar'),
    path('<int:pk>/ajustar-quilometragem/', views.viagem_ajustar_quilometragem, name='viagem_ajustar_quilometragem'),
    path('<int:pk>/recalcular-rota/', views.viagem_recalcular_rota, name='viagem_recalcular_rota'),
    path('<int:pk>/editar/', views.viagem_update, name='viagem_update'),
    path('<int:pk>/excluir/', views.viagem_delete, name='viagem_delete'),
]
