from django.contrib import admin

from .models import (
    CostCenter,
    Invoice,
    MaterialRequest,
    MaterialRequestItem,
    StockBalance,
    StockMovement,
    StockMovementItem,
)


@admin.register(CostCenter)
class CostCenterAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'responsible', 'is_active', 'created_at')
    list_filter = ('is_active', 'created_at')
    search_fields = ('name', 'code', 'responsible')


class InvoiceInline(admin.StackedInline):
    model = Invoice
    extra = 0
    readonly_fields = ('entry_date', 'products_total', 'total_amount')


class StockMovementItemInline(admin.TabularInline):
    model = StockMovementItem
    extra = 0
    readonly_fields = (
        'material',
        'quantity',
        'unit_cost',
        'total_cost',
        'batch_number',
        'expiration_date',
    )


@admin.register(StockBalance)
class StockBalanceAdmin(admin.ModelAdmin):
    list_display = (
        'material',
        'warehouse',
        'batch_number',
        'expiration_date',
        'quantity',
        'updated_at',
    )
    list_filter = ('warehouse', 'material__category')
    list_select_related = ('material', 'warehouse')
    search_fields = ('material__name', 'material__sku', 'warehouse__name', 'batch_number')


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'created_at',
        'movement_type',
        'status',
        'document_number',
        'supplier',
        'source_warehouse',
        'destination_warehouse',
        'cost_center',
        'recipient',
        'total_cost',
        'created_by',
    )
    list_filter = (
        'movement_type',
        'status',
        'destination_warehouse',
        'source_warehouse',
        'cost_center',
        'created_at',
    )
    list_select_related = (
        'supplier',
        'source_warehouse',
        'destination_warehouse',
        'cost_center',
        'created_by',
        'cancelled_by',
    )
    search_fields = ('document_number', 'notes', 'items__material__name', 'items__batch_number')
    inlines = [InvoiceInline, StockMovementItemInline]


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = (
        'number',
        'series',
        'issue_date',
        'received_date',
        'due_date',
        'entry_date',
        'products_total',
        'freight',
        'discount',
        'total_amount',
    )
    list_filter = ('issue_date', 'received_date', 'due_date', 'entry_date')
    search_fields = ('number', 'series', 'notes')


class MaterialRequestItemInline(admin.TabularInline):
    model = MaterialRequestItem
    extra = 0


@admin.register(MaterialRequest)
class MaterialRequestAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'created_at',
        'request_type',
        'cost_center',
        'destination_warehouse',
        'warehouse',
        'status',
        'requested_by',
        'fulfilled_by',
    )
    list_filter = ('request_type', 'status', 'warehouse', 'destination_warehouse', 'cost_center', 'created_at')
    list_select_related = (
        'cost_center',
        'destination_warehouse',
        'warehouse',
        'requested_by',
        'fulfilled_by',
    )
    search_fields = ('notes', 'cost_center__name', 'items__material__name')
    inlines = [MaterialRequestItemInline]
