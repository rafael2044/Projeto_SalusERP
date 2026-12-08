from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Supplier

User = get_user_model()


class SupplierCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_estoque',
            email='sup@exemplo.com',
            password='SenhaForte123!',
        )

    def test_supplier_list_requires_login(self):
        response = self.client.get(reverse('suppliers:list'))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('suppliers:list')}",
        )

    def test_create_supplier_and_allow_multiple_blank_documents(self):
        self.client.force_login(self.user)

        response1 = self.client.post(
            reverse('suppliers:create'),
            {
                'name': 'Fornecedor Alpha',
                'document': '',
                'email': 'alpha@exemplo.com',
                'phone': '(11) 99999-0001',
                'contact_name': 'Maria',
                'is_active': True,
            },
        )
        self.assertRedirects(response1, reverse('suppliers:list'))

        response2 = self.client.post(
            reverse('suppliers:create'),
            {
                'name': 'Fornecedor Beta',
                'document': '   ',
                'is_active': True,
            },
        )
        self.assertRedirects(response2, reverse('suppliers:list'))
        self.assertEqual(Supplier.objects.count(), 2)
        self.assertIsNone(Supplier.objects.get(name='Fornecedor Alpha').document)
        self.assertIsNone(Supplier.objects.get(name='Fornecedor Beta').document)

    def test_list_search_and_status_filter(self):
        self.client.force_login(self.user)
        Supplier.objects.create(name='Distribuidora Sul', document='11.111.111/0001-11', is_active=True)
        Supplier.objects.create(name='Comercial Norte', document='22.222.222/0001-22', is_active=False)

        response_search = self.client.get(reverse('suppliers:list'), {'q': 'Sul'})
        self.assertContains(response_search, 'Distribuidora Sul')
        self.assertNotContains(response_search, 'Comercial Norte')

        response_inactive = self.client.get(reverse('suppliers:list'), {'status': 'inactive'})
        self.assertContains(response_inactive, 'Comercial Norte')
        self.assertNotContains(response_inactive, 'Distribuidora Sul')

    def test_update_supplier(self):
        self.client.force_login(self.user)
        supplier = Supplier.objects.create(name='Antigo Nome', is_active=True)

        response = self.client.post(
            reverse('suppliers:update', args=[supplier.pk]),
            {
                'name': 'Novo Nome Ltda',
                'document': '33.333.333/0001-33',
                'email': 'novo@exemplo.com',
                'is_active': False,
            },
        )
        self.assertRedirects(response, reverse('suppliers:list'))
        supplier.refresh_from_db()
        self.assertEqual(supplier.name, 'Novo Nome Ltda')
        self.assertEqual(supplier.document, '33.333.333/0001-33')
        self.assertFalse(supplier.is_active)

    def test_delete_supplier(self):
        self.client.force_login(self.user)
        supplier = Supplier.objects.create(name='Fornecedor Removível')

        response = self.client.post(reverse('suppliers:delete', args=[supplier.pk]))
        self.assertRedirects(response, reverse('suppliers:list'))
        self.assertFalse(Supplier.objects.filter(pk=supplier.pk).exists())

    def test_dashboard_displays_active_suppliers_count(self):
        self.client.force_login(self.user)
        Supplier.objects.create(name='Ativo 1', is_active=True)
        Supplier.objects.create(name='Ativo 2', is_active=True)
        Supplier.objects.create(name='Inativo 1', is_active=False)

        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.context['suppliers_count'], 2)
