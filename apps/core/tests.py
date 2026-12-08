from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

User = get_user_model()


class AuthenticationFlowTests(TestCase):
    def setUp(self):
        self.username = 'operador'
        self.password = 'SenhaForte123!'
        self.user = User.objects.create_user(
            username=self.username,
            password=self.password,
        )

    def test_dashboard_requires_login(self):
        response = self.client.get(reverse('core:dashboard'))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('core:dashboard')}",
        )

    def test_login_page_renders_without_navbar(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SalusERP')
        self.assertNotContains(response, 'id="app-sidebar"')

    def test_login_redirects_to_dashboard(self):
        response = self.client.post(
            reverse('login'),
            {'username': self.username, 'password': self.password},
        )
        self.assertRedirects(response, reverse('core:dashboard'))

        dashboard = self.client.get(reverse('core:dashboard'))
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, 'id="app-sidebar"')
        self.assertContains(dashboard, 'id="sidebar-collapse-btn"')
        self.assertContains(dashboard, 'id="sidebar-expand-btn"')
        self.assertContains(dashboard, self.username)

    def test_authenticated_user_redirected_from_login(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('login'))
        self.assertRedirects(response, reverse('core:dashboard'))

    def test_logout_via_post_redirects_to_login(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('logout'))
        self.assertRedirects(response, reverse('login'))

        dashboard = self.client.get(reverse('core:dashboard'))
        self.assertEqual(dashboard.status_code, 302)


class ServerSidePaginationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='paginador',
            email='pag@exemplo.com',
            password='SenhaForte123!',
        )
        self.client.force_login(self.user)

    def test_pagination_limits_queryset_and_preserves_filters(self):
        from apps.suppliers.models import Supplier

        Supplier.objects.bulk_create(
            [Supplier(name=f'Fornecedor {i:02d}', is_active=True) for i in range(1, 26)]
        )

        # Página 1 com per_page=10 traz apenas 10 registros do banco
        res_p1 = self.client.get(reverse('suppliers:list'), {'per_page': 10, 'q': 'Fornecedor'})
        self.assertEqual(res_p1.status_code, 200)
        self.assertEqual(len(res_p1.context['suppliers']), 10)
        self.assertEqual(res_p1.context['page_obj'].paginator.count, 25)
        self.assertEqual(res_p1.context['page_obj'].paginator.num_pages, 3)
        self.assertContains(res_p1, 'q=Fornecedor')
        self.assertContains(res_p1, 'page=2')

        # Página 3 traz exatamente os 5 restantes
        res_p3 = self.client.get(
            reverse('suppliers:list'), {'per_page': 10, 'q': 'Fornecedor', 'page': 3}
        )
        self.assertEqual(len(res_p3.context['suppliers']), 5)

        # Valor inválido em per_page cai de volta no padrão seguro (15)
        res_invalid = self.client.get(reverse('suppliers:list'), {'per_page': 9999})
        self.assertEqual(len(res_invalid.context['suppliers']), 15)


class DashboardMetricsAndChartsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_dash',
            email='dash@exemplo.com',
            password='SenhaForte123!',
        )
        self.client.force_login(self.admin)

    def test_dashboard_calculates_kpis_alerts_and_chart_data(self):
        from datetime import timedelta
        from decimal import Decimal

        from django.utils import timezone

        from apps.inventory.services import register_entry
        from apps.materials.models import Category, Material, UnitOfMeasure
        from apps.suppliers.models import Supplier
        from apps.warehouses.models import Warehouse

        wh = Warehouse.objects.create(name='Central Dash', code='CD')
        sup = Supplier.objects.create(name='Fornecedor Dash')
        cat = Category.objects.create(name='Fármacos', track_batch=True, track_expiration=True)
        unit = UnitOfMeasure.objects.get(code='UN')
        mat = Material.objects.create(
            name='Paracetamol',
            sku='PARA-1',
            category=cat,
            unit=unit,
            minimum_stock=Decimal('20'),
        )
        today = timezone.localdate()

        register_entry(
            destination_warehouse=wh,
            supplier=sup,
            user=self.admin,
            items=[
                {
                    'material': mat,
                    'quantity': Decimal('10'),
                    'unit_cost': Decimal('5.00'),
                    'batch_number': 'L1',
                    'expiration_date': today + timedelta(days=10),
                }
            ],
        )

        res = self.client.get(reverse('core:dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['total_inventory_value'], Decimal('50.00'))
        self.assertEqual(res.context['low_stock_count'], 1)
        self.assertEqual(res.context['expiring_30_count'], 1)
        self.assertEqual(res.context['month_entries_count'], 1)

        charts = res.context['dashboard_charts']
        self.assertEqual(len(charts['monthly_flow']['labels']), 6)
        self.assertEqual(charts['monthly_flow']['entries'][-1], 50.0)
        self.assertEqual(charts['by_category']['labels'], ['Fármacos'])
        self.assertEqual(charts['by_category']['values'], [50.0])
        self.assertEqual(charts['by_warehouse']['labels'], ['Central Dash'])
        self.assertEqual(charts['by_warehouse']['values'], [50.0])
        self.assertContains(res, 'chart-monthly-flow')
        self.assertContains(res, 'chart-by-category')
        self.assertContains(res, 'chart-by-warehouse')
