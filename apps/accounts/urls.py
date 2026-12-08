from django.urls import path

from .views import (
    GroupCreateView,
    GroupDeleteView,
    GroupListView,
    GroupUpdateView,
    UserAccessScheduleCalendarView,
    UserCreateView,
    UserDeleteView,
    UserListView,
    UserPasswordResetView,
    UserScheduleExportCSVView,
    UserScheduleImportExportView,
    UserScheduleTemplateCSVView,
    UserUpdateView,
)

app_name = 'accounts'

urlpatterns = [
    # Grupos de Acesso
    path('grupos/', GroupListView.as_view(), name='group_list'),
    path('grupos/novo/', GroupCreateView.as_view(), name='group_create'),
    path('grupos/<int:pk>/editar/', GroupUpdateView.as_view(), name='group_update'),
    path('grupos/<int:pk>/excluir/', GroupDeleteView.as_view(), name='group_delete'),
    # Usuários
    path('usuarios/', UserListView.as_view(), name='user_list'),
    path('usuarios/novo/', UserCreateView.as_view(), name='user_create'),
    path('usuarios/escalas/importar/', UserScheduleImportExportView.as_view(), name='schedule_import'),
    path('usuarios/escalas/exportar/', UserScheduleExportCSVView.as_view(), name='schedule_export'),
    path('usuarios/escalas/modelo-csv/', UserScheduleTemplateCSVView.as_view(), name='schedule_template_csv'),
    path('usuarios/<int:pk>/editar/', UserUpdateView.as_view(), name='user_update'),
    path('usuarios/<int:pk>/escala/', UserAccessScheduleCalendarView.as_view(), name='user_schedule'),
    path('usuarios/<int:pk>/senha/', UserPasswordResetView.as_view(), name='user_password'),
    path('usuarios/<int:pk>/excluir/', UserDeleteView.as_view(), name='user_delete'),
]
