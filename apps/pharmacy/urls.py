from django.urls import path

from .views import (
    MedicationByMaterialView,
    MedicationDeleteView,
    MedicationDetailView,
    MedicationListView,
    PharmaceuticalFormCreateView,
    PharmaceuticalFormDeleteView,
    PharmaceuticalFormListView,
    PharmaceuticalFormQuickCreateAPIView,
    PharmaceuticalFormUpdateView,
    PharmacologicalGroupCreateView,
    PharmacologicalGroupDeleteView,
    PharmacologicalGroupListView,
    PharmacologicalGroupQuickCreateAPIView,
    PharmacologicalGroupUpdateView,
)

app_name = 'pharmacy'

urlpatterns = [
    # Medicamentos
    path('medicamentos/', MedicationListView.as_view(), name='medication_list'),
    path(
        'medicamentos/material/<int:material_pk>/',
        MedicationByMaterialView.as_view(),
        name='medication_by_material',
    ),
    path('medicamentos/<int:pk>/', MedicationDetailView.as_view(), name='medication_detail'),
    path(
        'medicamentos/<int:pk>/excluir/',
        MedicationDeleteView.as_view(),
        name='medication_delete',
    ),
    # Grupos Farmacológicos
    path(
        'grupos-farmacologicos/',
        PharmacologicalGroupListView.as_view(),
        name='group_list',
    ),
    path(
        'grupos-farmacologicos/novo/',
        PharmacologicalGroupCreateView.as_view(),
        name='group_create',
    ),
    path(
        'grupos-farmacologicos/cadastro-rapido/',
        PharmacologicalGroupQuickCreateAPIView.as_view(),
        name='group_quick_create',
    ),
    path(
        'grupos-farmacologicos/<int:pk>/editar/',
        PharmacologicalGroupUpdateView.as_view(),
        name='group_update',
    ),
    path(
        'grupos-farmacologicos/<int:pk>/excluir/',
        PharmacologicalGroupDeleteView.as_view(),
        name='group_delete',
    ),
    # Formas Farmacêuticas
    path(
        'formas-farmaceuticas/',
        PharmaceuticalFormListView.as_view(),
        name='form_list',
    ),
    path(
        'formas-farmaceuticas/nova/',
        PharmaceuticalFormCreateView.as_view(),
        name='form_create',
    ),
    path(
        'formas-farmaceuticas/cadastro-rapido/',
        PharmaceuticalFormQuickCreateAPIView.as_view(),
        name='form_quick_create',
    ),
    path(
        'formas-farmaceuticas/<int:pk>/editar/',
        PharmaceuticalFormUpdateView.as_view(),
        name='form_update',
    ),
    path(
        'formas-farmaceuticas/<int:pk>/excluir/',
        PharmaceuticalFormDeleteView.as_view(),
        name='form_delete',
    ),
]
