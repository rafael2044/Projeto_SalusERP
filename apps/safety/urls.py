from django.urls import path

from .views import (
    EpiByMaterialView,
    EpiDeleteView,
    EpiDetailView,
    EpiListView,
    EpiTypeCreateView,
    EpiTypeDeleteView,
    EpiTypeListView,
    EpiTypeQuickCreateAPIView,
    EpiTypeUpdateView,
)

app_name = 'safety'

urlpatterns = [
    path('epis/', EpiListView.as_view(), name='epi_list'),
    path('epis/material/<int:material_pk>/', EpiByMaterialView.as_view(), name='epi_by_material'),
    path('epis/<int:pk>/', EpiDetailView.as_view(), name='epi_detail'),
    path('epis/<int:pk>/excluir/', EpiDeleteView.as_view(), name='epi_delete'),
    path('tipos-epi/', EpiTypeListView.as_view(), name='type_list'),
    path('tipos-epi/novo/', EpiTypeCreateView.as_view(), name='type_create'),
    path('tipos-epi/cadastro-rapido/', EpiTypeQuickCreateAPIView.as_view(), name='type_quick_create'),
    path('tipos-epi/<int:pk>/editar/', EpiTypeUpdateView.as_view(), name='type_update'),
    path('tipos-epi/<int:pk>/excluir/', EpiTypeDeleteView.as_view(), name='type_delete'),
]
