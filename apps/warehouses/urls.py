from django.urls import path

from .views import (
    WarehouseCreateView,
    WarehouseDeleteView,
    WarehouseListView,
    WarehouseUpdateView,
)

app_name = 'warehouses'

urlpatterns = [
    path('', WarehouseListView.as_view(), name='list'),
    path('novo/', WarehouseCreateView.as_view(), name='create'),
    path('<int:pk>/editar/', WarehouseUpdateView.as_view(), name='update'),
    path('<int:pk>/excluir/', WarehouseDeleteView.as_view(), name='delete'),
]
