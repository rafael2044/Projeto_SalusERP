from django.urls import path

from .views import (
    CategoryCreateView,
    CategoryDeleteView,
    CategoryListView,
    CategoryQuickCreateAPIView,
    CategoryUpdateView,
    MaterialCreateView,
    MaterialDeleteView,
    MaterialDetailView,
    MaterialListView,
    MaterialSearchAPIView,
    MaterialUnitConversionCreateView,
    MaterialUnitConversionDeleteView,
    MaterialUnitConversionUpdateView,
    MaterialUpdateView,
    UnitOfMeasureCreateView,
    UnitOfMeasureDeleteView,
    UnitOfMeasureListView,
    UnitOfMeasureUpdateView,
    UnitQuickCreateAPIView,
)

app_name = 'materials'

urlpatterns = [
    # Categorias
    path('categorias/', CategoryListView.as_view(), name='category_list'),
    path('categorias/nova/', CategoryCreateView.as_view(), name='category_create'),
    path('categorias/cadastro-rapido/', CategoryQuickCreateAPIView.as_view(), name='category_quick_create'),
    path('categorias/<int:pk>/editar/', CategoryUpdateView.as_view(), name='category_update'),
    path('categorias/<int:pk>/excluir/', CategoryDeleteView.as_view(), name='category_delete'),
    # Unidades de Medida
    path('unidades/', UnitOfMeasureListView.as_view(), name='unit_list'),
    path('unidades/nova/', UnitOfMeasureCreateView.as_view(), name='unit_create'),
    path('unidades/cadastro-rapido/', UnitQuickCreateAPIView.as_view(), name='unit_quick_create'),
    path('unidades/<int:pk>/editar/', UnitOfMeasureUpdateView.as_view(), name='unit_update'),
    path('unidades/<int:pk>/excluir/', UnitOfMeasureDeleteView.as_view(), name='unit_delete'),
    # API de busca (Autocomplete server-side)
    path('buscar/', MaterialSearchAPIView.as_view(), name='search_api'),
    # Materiais
    path('', MaterialListView.as_view(), name='list'),
    path('novo/', MaterialCreateView.as_view(), name='create'),
    path('<int:pk>/', MaterialDetailView.as_view(), name='detail'),
    path('<int:pk>/editar/', MaterialUpdateView.as_view(), name='update'),
    path('<int:pk>/excluir/', MaterialDeleteView.as_view(), name='delete'),
    # Conversões de Unidade / Embalagens do Material
    path(
        '<int:material_pk>/conversoes/nova/',
        MaterialUnitConversionCreateView.as_view(),
        name='conversion_create',
    ),
    path(
        '<int:material_pk>/conversoes/<int:pk>/editar/',
        MaterialUnitConversionUpdateView.as_view(),
        name='conversion_update',
    ),
    path(
        '<int:material_pk>/conversoes/<int:pk>/excluir/',
        MaterialUnitConversionDeleteView.as_view(),
        name='conversion_delete',
    ),
]
