from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from apps.accounts.forms import ScheduledAuthenticationForm

urlpatterns = [
    path('admin/', admin.site.urls),
    path(
        'login/',
        auth_views.LoginView.as_view(
            template_name='registration/login.html',
            authentication_form=ScheduledAuthenticationForm,
            redirect_authenticated_user=True,
        ),
        name='login',
    ),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('acessos/', include('apps.accounts.urls')),
    path('materiais/', include('apps.materials.urls')),
    path('fornecedores/', include('apps.suppliers.urls')),
    path('almoxarifados/', include('apps.warehouses.urls')),
    path('estoque/', include('apps.inventory.urls')),
    path('farmacia/', include('apps.pharmacy.urls')),
    path('seguranca/', include('apps.safety.urls')),
    path('ti/', include('apps.it_assets.urls')),
    path('', include('apps.core.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
