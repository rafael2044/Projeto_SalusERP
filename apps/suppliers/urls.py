from django.urls import path

from .views import (
    SupplierCreateView,
    SupplierDeleteView,
    SupplierListView,
    SupplierQuickCreateAPIView,
    SupplierUpdateView,
)

app_name = 'suppliers'

urlpatterns = [
    path('', SupplierListView.as_view(), name='list'),
    path('novo/', SupplierCreateView.as_view(), name='create'),
    path('cadastro-rapido/', SupplierQuickCreateAPIView.as_view(), name='quick_create'),
    path('<int:pk>/editar/', SupplierUpdateView.as_view(), name='update'),
    path('<int:pk>/excluir/', SupplierDeleteView.as_view(), name='delete'),
]
