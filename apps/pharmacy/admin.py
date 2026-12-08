from django.contrib import admin

from .models import Medication, PharmaceuticalForm, PharmacologicalGroup


@admin.register(PharmacologicalGroup)
class PharmacologicalGroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'description')


@admin.register(PharmaceuticalForm)
class PharmaceuticalFormAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'description')


@admin.register(Medication)
class MedicationAdmin(admin.ModelAdmin):
    list_display = (
        'name',
        'material',
        'manufacturer',
        'pharmacological_group',
        'pharmaceutical_form',
        'concentration',
    )
    list_filter = ('pharmacological_group', 'pharmaceutical_form')
    list_select_related = ('material', 'pharmacological_group', 'pharmaceutical_form')
    search_fields = ('name', 'manufacturer', 'composition', 'material__name', 'material__sku')
