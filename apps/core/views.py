from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce, TruncMonth
from django.utils import timezone
from django.views.generic import TemplateView

from apps.inventory.models import (
    MaterialRequest,
    PurchaseOrder,
    StockBalance,
    StockMovement,
)
from apps.materials.models import Material
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

MONTH_LABELS_PT = {
    1: 'Jan',
    2: 'Fev',
    3: 'Mar',
    4: 'Abr',
    5: 'Mai',
    6: 'Jun',
    7: 'Jul',
    8: 'Ago',
    9: 'Set',
    10: 'Out',
    11: 'Nov',
    12: 'Dez',
}


def _last_n_months(ref_date, n=6):
    """Retorna lista de (year, month) dos últimos N meses em ordem cronológica."""
    months = []
    year, month = ref_date.year, ref_date.month
    for _ in range(n):
        months.append((year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    months.reverse()
    return months


class DashboardView(LoginRequiredMixin, TemplateView):
    template_name = 'core/dashboard.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        today = timezone.localdate()
        in_30_days = today + timedelta(days=30)
        month_start = today.replace(day=1)

        value_expr = ExpressionWrapper(
            F('quantity') * F('material__average_cost'),
            output_field=DecimalField(max_digits=18, decimal_places=4),
        )
        positive_balances = StockBalance.objects.filter(quantity__gt=Decimal('0'))

        # ------------------------------------------------------------------
        # KPIs Gerais
        # ------------------------------------------------------------------
        context['page_title'] = 'Dashboard'
        context['today'] = today
        context['materials_count'] = Material.objects.filter(is_active=True).count()
        context['suppliers_count'] = Supplier.objects.filter(is_active=True).count()
        context['warehouses_count'] = Warehouse.objects.filter(is_active=True).count()
        context['movements_count'] = StockMovement.objects.filter(
            status=StockMovement.Status.CONFIRMED
        ).count()

        total_value = positive_balances.aggregate(total=Sum(value_expr))['total'] or Decimal('0.00')
        context['total_inventory_value'] = total_value.quantize(
            Decimal('0.01'), rounding=ROUND_HALF_UP
        )

        # Movimentações do mês atual
        month_movs = StockMovement.objects.filter(
            status=StockMovement.Status.CONFIRMED,
            created_at__date__gte=month_start,
        )
        month_entries = month_movs.filter(movement_type=StockMovement.MovementType.ENTRY)
        month_exits = month_movs.filter(movement_type=StockMovement.MovementType.EXIT)
        context['month_entries_count'] = month_entries.count()
        context['month_exits_count'] = month_exits.count()
        context['month_entries_value'] = (
            month_entries.aggregate(total=Sum('total_cost'))['total'] or Decimal('0.00')
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        context['month_exits_value'] = (
            month_exits.aggregate(total=Sum('total_cost'))['total'] or Decimal('0.00')
        ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

        # ------------------------------------------------------------------
        # Alertas Operacionais
        # ------------------------------------------------------------------
        context['pending_requests_count'] = MaterialRequest.objects.filter(
            status__in=(
                MaterialRequest.Status.PENDING,
                MaterialRequest.Status.PARTIALLY_FULFILLED,
            )
        ).count()

        context['open_purchase_orders_count'] = PurchaseOrder.objects.filter(
            status__in=(
                PurchaseOrder.Status.PENDING,
                PurchaseOrder.Status.PARTIALLY_FULFILLED,
            )
        ).count()

        # Empréstimos em aberto e em atraso
        confirmed_loans = list(
            StockMovement.objects.filter(
                movement_type=StockMovement.MovementType.EXIT,
                exit_type=StockMovement.ExitType.LOAN,
                status=StockMovement.Status.CONFIRMED,
            ).prefetch_related('items', 'return_movements__items')
        )
        context['open_loans_count'] = sum(
            1 for m in confirmed_loans if m.return_status in ('PENDING', 'PARTIAL')
        )
        context['overdue_loans_count'] = sum(1 for m in confirmed_loans if m.is_loan_overdue)

        # Validades: vencidos e a vencer em 30 dias
        context['expired_batches_count'] = positive_balances.filter(
            expiration_date__lt=today
        ).count()
        context['expiring_30_count'] = positive_balances.filter(
            expiration_date__gte=today,
            expiration_date__lte=in_30_days,
        ).count()

        context['expiring_batches'] = list(
            positive_balances.filter(expiration_date__lte=in_30_days)
            .select_related('material', 'material__unit', 'warehouse')
            .order_by('expiration_date', 'material__name')[:5]
        )

        # Materiais abaixo do estoque mínimo
        low_stock_qs = (
            Material.objects.filter(is_active=True, minimum_stock__gt=Decimal('0'))
            .select_related('category', 'unit')
            .annotate(
                current_stock=Coalesce(
                    Sum('stock_balances__quantity'),
                    Value(Decimal('0')),
                    output_field=DecimalField(max_digits=14, decimal_places=3),
                )
            )
            .filter(current_stock__lt=F('minimum_stock'))
            .order_by('current_stock', 'name')
        )
        low_stock_list = list(low_stock_qs)
        context['low_stock_count'] = len(low_stock_list)
        low_stock_top = []
        for mat in low_stock_list[:5]:
            pct = int((mat.current_stock / mat.minimum_stock) * 100) if mat.minimum_stock > 0 else 0
            low_stock_top.append(
                {
                    'material': mat,
                    'current_stock': mat.current_stock,
                    'minimum_stock': mat.minimum_stock,
                    'pct': max(0, min(100, pct)),
                }
            )
        context['low_stock_items'] = low_stock_top

        context['has_alerts'] = any(
            [
                context['expired_batches_count'],
                context['expiring_30_count'],
                context['low_stock_count'],
                context['overdue_loans_count'],
                context['pending_requests_count'],
                context['open_purchase_orders_count'],
            ]
        )

        # ------------------------------------------------------------------
        # Dados dos Gráficos (Chart.js)
        # ------------------------------------------------------------------
        months_window = _last_n_months(today, 6)
        first_y, first_m = months_window[0]
        six_months_ago = date(first_y, first_m, 1)

        monthly_agg = (
            StockMovement.objects.filter(
                status=StockMovement.Status.CONFIRMED,
                movement_type__in=(
                    StockMovement.MovementType.ENTRY,
                    StockMovement.MovementType.EXIT,
                ),
                created_at__date__gte=six_months_ago,
            )
            .annotate(month=TruncMonth('created_at'))
            .values('month', 'movement_type')
            .annotate(total=Sum('total_cost'))
        )
        monthly_map = {}
        for row in monthly_agg:
            m_dt = row['month']
            if m_dt:
                monthly_map[(m_dt.year, m_dt.month, row['movement_type'])] = float(
                    (row['total'] or Decimal('0')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                )

        monthly_labels = [f'{MONTH_LABELS_PT[m]}/{str(y)[-2:]}' for y, m in months_window]
        monthly_entries = [
            monthly_map.get((y, m, StockMovement.MovementType.ENTRY), 0.0)
            for y, m in months_window
        ]
        monthly_exits = [
            monthly_map.get((y, m, StockMovement.MovementType.EXIT), 0.0)
            for y, m in months_window
        ]

        # Valor em estoque por categoria (Top 6 + Outras)
        cat_rows = list(
            positive_balances.values('material__category__name')
            .annotate(total=Sum(value_expr))
            .order_by('-total')
        )
        cat_labels = []
        cat_values = []
        others_total = Decimal('0')
        for idx, row in enumerate(cat_rows):
            val = (row['total'] or Decimal('0')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            if val <= 0:
                continue
            if idx < 6:
                cat_labels.append(row['material__category__name'] or 'Sem categoria')
                cat_values.append(float(val))
            else:
                others_total += val
        if others_total > 0:
            cat_labels.append('Outras')
            cat_values.append(float(others_total))

        # Valor em estoque por almoxarifado (Top 8)
        wh_rows = list(
            positive_balances.values('warehouse__name')
            .annotate(total=Sum(value_expr))
            .order_by('-total')[:8]
        )
        wh_labels = [row['warehouse__name'] for row in wh_rows if (row['total'] or 0) > 0]
        wh_values = [
            float((row['total'] or Decimal('0')).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
            for row in wh_rows
            if (row['total'] or 0) > 0
        ]

        context['dashboard_charts'] = {
            'monthly_flow': {
                'labels': monthly_labels,
                'entries': monthly_entries,
                'exits': monthly_exits,
            },
            'by_category': {
                'labels': cat_labels,
                'values': cat_values,
            },
            'by_warehouse': {
                'labels': wh_labels,
                'values': wh_values,
            },
        }

        # ------------------------------------------------------------------
        # Últimas Movimentações
        # ------------------------------------------------------------------
        context['recent_movements'] = (
            StockMovement.objects.select_related(
                'supplier',
                'collaborator',
                'source_warehouse',
                'destination_warehouse',
                'cost_center',
            )
            .prefetch_related('items__material')[:7]
        )
        return context
