from django.urls import path

from .reports import ReportsView
from .views import (
    CostCenterCreateView,
    CostCenterDeleteView,
    CostCenterListView,
    CostCenterQuickCreateAPIView,
    CostCenterToggleRequestsView,
    CostCenterUpdateView,
    FulfillMaterialRequestView,
    FulfillmentQueueView,
    InventoryCountAddItemView,
    InventoryCountCancelView,
    InventoryCountCreateView,
    InventoryCountDetailView,
    InventoryCountFinalizeView,
    InventoryCountListView,
    InventoryCountPrintView,
    LoanListView,
    MaterialRequestCancelView,
    MaterialRequestCreateView,
    MaterialRequestDetailView,
    MaterialRequestListView,
    MaterialRequestPrintView,
    PendingLoanDetailAPIView,
    PendingPurchaseOrderDetailAPIView,
    PurchaseOrderCancelView,
    PurchaseOrderCreateView,
    PurchaseOrderDetailView,
    PurchaseOrderItemLinkMaterialAPIView,
    PurchaseOrderListView,
    PurchaseOrderPrintView,
    StockBalanceListView,
    StockEntryView,
    StockExitReturnView,
    StockExitView,
    StockMovementCancelView,
    StockMovementDetailView,
    StockMovementListView,
    StockMovementPrintView,
    StockReturnView,
    StockTransferView,
)

app_name = 'inventory'

urlpatterns = [
    # Setores / Centros de Custo
    path('centros-de-custo/', CostCenterListView.as_view(), name='costcenter_list'),
    path('centros-de-custo/novo/', CostCenterCreateView.as_view(), name='costcenter_create'),
    path(
        'centros-de-custo/cadastro-rapido/',
        CostCenterQuickCreateAPIView.as_view(),
        name='costcenter_quick_create',
    ),
    path(
        'centros-de-custo/<int:pk>/editar/',
        CostCenterUpdateView.as_view(),
        name='costcenter_update',
    ),
    path(
        'centros-de-custo/<int:pk>/alternar-pedidos/',
        CostCenterToggleRequestsView.as_view(),
        name='costcenter_toggle_requests',
    ),
    path(
        'centros-de-custo/<int:pk>/excluir/',
        CostCenterDeleteView.as_view(),
        name='costcenter_delete',
    ),
    # Pedidos / Requisições de Material
    path('pedidos/', MaterialRequestListView.as_view(), name='request_list'),
    path('pedidos/novo/', MaterialRequestCreateView.as_view(), name='request_create'),
    path('pedidos/<int:pk>/', MaterialRequestDetailView.as_view(), name='request_detail'),
    path('pedidos/<int:pk>/imprimir/', MaterialRequestPrintView.as_view(), name='request_print'),
    path('pedidos/<int:pk>/cancelar/', MaterialRequestCancelView.as_view(), name='request_cancel'),
    # Atendimento de Pedidos (Almoxarife)
    path('atendimento/', FulfillmentQueueView.as_view(), name='fulfillment_list'),
    path('atendimento/<int:pk>/', FulfillMaterialRequestView.as_view(), name='fulfillment_process'),
    # Pedidos de Compra (Fornecedores)
    path('pedidos-compra/', PurchaseOrderListView.as_view(), name='purchase_order_list'),
    path('pedidos-compra/novo/', PurchaseOrderCreateView.as_view(), name='purchase_order_create'),
    path('pedidos-compra/<int:pk>/', PurchaseOrderDetailView.as_view(), name='purchase_order_detail'),
    path(
        'pedidos-compra/<int:pk>/imprimir/',
        PurchaseOrderPrintView.as_view(),
        name='purchase_order_print',
    ),
    path(
        'pedidos-compra/<int:pk>/cancelar/',
        PurchaseOrderCancelView.as_view(),
        name='purchase_order_cancel',
    ),
    path(
        'pedidos-compra/<int:pk>/json/',
        PendingPurchaseOrderDetailAPIView.as_view(),
        name='purchase_order_detail_api',
    ),
    path(
        'pedidos-compra/itens/<int:pk>/vincular-material/',
        PurchaseOrderItemLinkMaterialAPIView.as_view(),
        name='purchase_order_item_link_api',
    ),
    # Relatórios
    path('relatorios/', ReportsView.as_view(), name='reports'),
    # Estoque e Movimentações
    path('saldos/', StockBalanceListView.as_view(), name='balance_list'),
    # Inventário Físico
    path('inventario/', InventoryCountListView.as_view(), name='inventory_list'),
    path('inventario/novo/', InventoryCountCreateView.as_view(), name='inventory_create'),
    path('inventario/<int:pk>/', InventoryCountDetailView.as_view(), name='inventory_detail'),
    path(
        'inventario/<int:pk>/adicionar-item/',
        InventoryCountAddItemView.as_view(),
        name='inventory_add_item',
    ),
    path(
        'inventario/<int:pk>/finalizar/',
        InventoryCountFinalizeView.as_view(),
        name='inventory_finalize',
    ),
    path(
        'inventario/<int:pk>/cancelar/',
        InventoryCountCancelView.as_view(),
        name='inventory_cancel',
    ),
    path(
        'inventario/<int:pk>/imprimir/',
        InventoryCountPrintView.as_view(),
        name='inventory_print',
    ),
    path('movimentacoes/', StockMovementListView.as_view(), name='movement_list'),
    path('movimentacoes/<int:pk>/', StockMovementDetailView.as_view(), name='movement_detail'),
    path('movimentacoes/<int:pk>/imprimir/', StockMovementPrintView.as_view(), name='movement_print'),
    path('movimentacoes/<int:pk>/cancelar/', StockMovementCancelView.as_view(), name='movement_cancel'),
    path('movimentacoes/<int:pk>/devolver/', StockExitReturnView.as_view(), name='exit_return'),
    path('emprestimos/', LoanListView.as_view(), name='loan_list'),
    path('emprestimos/<int:pk>/json/', PendingLoanDetailAPIView.as_view(), name='loan_detail_api'),
    path('entrada/', StockEntryView.as_view(), name='entry'),
    path('saida/', StockExitView.as_view(), name='exit'),
    path('devolucao/', StockReturnView.as_view(), name='return'),
    path('transferencia/', StockTransferView.as_view(), name='transfer'),
]
