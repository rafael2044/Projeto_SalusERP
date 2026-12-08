from django.contrib import admin

from .models import EpiProfile, EpiType


@admin.register(EpiType)
class EpiTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'description')


@admin.register(EpiProfile)
class EpiProfileAdmin(admin.ModelAdmin):
    list_display = ('material', 'ca_number', 'ca_expiration_date', 'epi_type', 'size', 'is_reusable')
    list_filter = ('epi_type', 'is_reusable')
    list_select_related = ('material', 'epi_type')
    search_fields = ('ca_number', 'manufacturer', 'material__name', 'material__sku')
