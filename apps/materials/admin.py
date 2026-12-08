from django.contrib import admin

from .models import Category, Material, MaterialUnitConversion, UnitOfMeasure


@admin.register(UnitOfMeasure)
class UnitOfMeasureAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'is_active', 'created_at')
    list_filter = ('is_active',)
    search_fields = ('code', 'name')


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'extra_profile', 'track_batch', 'track_expiration', 'is_active', 'created_at')
    list_filter = ('extra_profile', 'track_batch', 'track_expiration', 'is_active')
    search_fields = ('name', 'description')


class MaterialUnitConversionInline(admin.TabularInline):
    model = MaterialUnitConversion
    extra = 1


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    inlines = [MaterialUnitConversionInline]
    list_display = (
        'name',
        'sku',
        'category',
        'unit',
        'average_cost',
        'is_active',
    )
    list_filter = (
        'category',
        'category__track_batch',
        'category__track_expiration',
        'unit',
        'is_active',
    )
    list_select_related = ('category', 'unit')
    search_fields = ('name', 'sku', 'barcode', 'category__name', 'unit__code', 'unit__name')
