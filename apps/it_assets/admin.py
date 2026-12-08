from django.contrib import admin

from .models import ItAssetUnit, ItItemType, ItMaterialProfile


@admin.register(ItItemType)
class ItItemTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('name', 'description')


@admin.register(ItMaterialProfile)
class ItMaterialProfileAdmin(admin.ModelAdmin):
    list_display = ('material', 'item_type', 'brand', 'model_name', 'requires_serial')
    list_filter = ('item_type', 'requires_serial', 'voltage')
    list_select_related = ('material', 'item_type')
    search_fields = ('brand', 'model_name', 'part_number', 'material__name', 'material__sku')


@admin.register(ItAssetUnit)
class ItAssetUnitAdmin(admin.ModelAdmin):
    list_display = ('it_profile', 'asset_tag', 'serial_number', 'status', 'cost_center', 'assigned_to')
    list_filter = ('status', 'cost_center', 'warehouse')
    list_select_related = ('it_profile', 'it_profile__material', 'cost_center', 'warehouse')
    search_fields = ('asset_tag', 'serial_number', 'assigned_to', 'it_profile__material__name')
