from django.urls import path

from .views import (
    ItAssetUnitCreateView,
    ItAssetUnitDeleteView,
    ItAssetUnitListView,
    ItAssetUnitReturnView,
    ItAssetUnitUpdateView,
    ItItemTypeCreateView,
    ItItemTypeDeleteView,
    ItItemTypeListView,
    ItItemTypeQuickCreateAPIView,
    ItItemTypeUpdateView,
    ItMaterialByMaterialView,
    ItMaterialDeleteView,
    ItMaterialDetailView,
    ItMaterialListView,
)

app_name = 'it_assets'

urlpatterns = [
    # Materiais de T.I.
    path('materiais/', ItMaterialListView.as_view(), name='item_list'),
    path('materiais/material/<int:material_pk>/', ItMaterialByMaterialView.as_view(), name='item_by_material'),
    path('materiais/<int:pk>/', ItMaterialDetailView.as_view(), name='item_detail'),
    path('materiais/<int:pk>/excluir/', ItMaterialDeleteView.as_view(), name='item_delete'),
    # Patrimônio / Nº de Série
    path('patrimonio/', ItAssetUnitListView.as_view(), name='asset_list'),
    path('patrimonio/novo/', ItAssetUnitCreateView.as_view(), name='asset_create'),
    path('patrimonio/<int:pk>/editar/', ItAssetUnitUpdateView.as_view(), name='asset_update'),
    path('patrimonio/<int:pk>/devolver/', ItAssetUnitReturnView.as_view(), name='asset_return'),
    path('patrimonio/<int:pk>/excluir/', ItAssetUnitDeleteView.as_view(), name='asset_delete'),
    # Tipos de Item de T.I.
    path('tipos/', ItItemTypeListView.as_view(), name='type_list'),
    path('tipos/novo/', ItItemTypeCreateView.as_view(), name='type_create'),
    path('tipos/cadastro-rapido/', ItItemTypeQuickCreateAPIView.as_view(), name='type_quick_create'),
    path('tipos/<int:pk>/editar/', ItItemTypeUpdateView.as_view(), name='type_update'),
    path('tipos/<int:pk>/excluir/', ItItemTypeDeleteView.as_view(), name='type_delete'),
]
