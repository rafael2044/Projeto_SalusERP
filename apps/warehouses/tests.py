from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Warehouse

User = get_user_model()


class WarehouseCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_almox',
            email='almox@exemplo.com',
            password='SenhaForte123!',
        )

    def test_warehouse_list_requires_login(self):
        response = self.client.get(reverse('warehouses:list'))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('warehouses:list')}",
        )

    def test_create_warehouse_normalizes_code_and_allows_blank_codes(self):
        self.client.force_login(self.user)

        response1 = self.client.post(
            reverse('warehouses:create'),
            {
                'name': 'Almoxarifado Central',
                'code': ' alm-01 ',
                'location': 'Bloco A - Térreo',
                'is_active': True,
            },
        )
        self.assertRedirects(response1, reverse('warehouses:list'))

        response2 = self.client.post(
            reverse('warehouses:create'),
            {
                'name': 'Depósito Anexo',
                'code': '',
                'is_active': True,
            },
        )
        self.assertRedirects(response2, reverse('warehouses:list'))

        response3 = self.client.post(
            reverse('warehouses:create'),
            {
                'name': 'Sala de Apoio',
                'code': '   ',
                'is_active': True,
            },
        )
        self.assertRedirects(response3, reverse('warehouses:list'))

        central = Warehouse.objects.get(name='Almoxarifado Central')
        self.assertEqual(central.code, 'ALM-01')
        self.assertIsNone(Warehouse.objects.get(name='Depósito Anexo').code)
        self.assertIsNone(Warehouse.objects.get(name='Sala de Apoio').code)

    def test_list_search_and_status_filter(self):
        self.client.force_login(self.user)
        Warehouse.objects.create(name='Depósito Norte', code='DEP-N', location='Galpão 1', is_active=True)
        Warehouse.objects.create(name='Depósito Sul', code='DEP-S', location='Galpão 2', is_active=False)

        response_search = self.client.get(reverse('warehouses:list'), {'q': 'DEP-N'})
        self.assertContains(response_search, 'Depósito Norte')
        self.assertNotContains(response_search, 'Depósito Sul')

        response_inactive = self.client.get(reverse('warehouses:list'), {'status': 'inactive'})
        self.assertContains(response_inactive, 'Depósito Sul')
        self.assertNotContains(response_inactive, 'Depósito Norte')

    def test_update_warehouse(self):
        self.client.force_login(self.user)
        warehouse = Warehouse.objects.create(name='Sala 1', code='S1', is_active=True)

        response = self.client.post(
            reverse('warehouses:update', args=[warehouse.pk]),
            {
                'name': 'Sala 1 - Climatizada',
                'code': 's1-clim',
                'location': 'Andar 2',
                'is_active': False,
            },
        )
        self.assertRedirects(response, reverse('warehouses:list'))
        warehouse.refresh_from_db()
        self.assertEqual(warehouse.name, 'Sala 1 - Climatizada')
        self.assertEqual(warehouse.code, 'S1-CLIM')
        self.assertFalse(warehouse.is_active)

    def test_delete_warehouse(self):
        self.client.force_login(self.user)
        warehouse = Warehouse.objects.create(name='Depósito Temporário')

        response = self.client.post(reverse('warehouses:delete', args=[warehouse.pk]))
        self.assertRedirects(response, reverse('warehouses:list'))
        self.assertFalse(Warehouse.objects.filter(pk=warehouse.pk).exists())

    def test_dashboard_displays_active_warehouses_count(self):
        self.client.force_login(self.user)
        Warehouse.objects.create(name='Ativo 1', is_active=True)
        Warehouse.objects.create(name='Inativo 1', is_active=False)

        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.context['warehouses_count'], 1)
