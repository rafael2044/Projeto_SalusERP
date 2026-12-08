import io
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import Category, Material, UnitOfMeasure

User = get_user_model()


def generate_test_image(filename='produto.png'):
    buffer = io.BytesIO()
    image = Image.new('RGB', (64, 64), color=(50, 115, 220))
    image.save(buffer, format='PNG')
    buffer.seek(0)
    return SimpleUploadedFile(filename, buffer.read(), content_type='image/png')


class CategoryCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_categorias',
            email='cat@exemplo.com',
            password='SenhaForte123!',
        )

    def test_category_list_requires_login(self):
        response = self.client.get(reverse('materials:category_list'))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('materials:category_list')}",
        )

    def test_category_crud_and_protect_when_in_use(self):
        self.client.force_login(self.user)

        create_res = self.client.post(
            reverse('materials:category_create'),
            {
                'name': 'Alimentício',
                'description': 'Itens perecíveis',
                'track_batch': True,
                'track_expiration': True,
                'is_active': True,
            },
        )
        self.assertRedirects(create_res, reverse('materials:category_list'))

        category = Category.objects.get(name='Alimentício')
        self.assertTrue(category.track_batch)
        self.assertTrue(category.track_expiration)

        update_res = self.client.post(
            reverse('materials:category_update', args=[category.pk]),
            {
                'name': 'Alimentos e Bebidas',
                'description': 'Itens alimentícios em geral',
                'track_batch': True,
                'track_expiration': True,
                'is_active': True,
            },
        )
        self.assertRedirects(update_res, reverse('materials:category_list'))
        category.refresh_from_db()
        self.assertEqual(category.name, 'Alimentos e Bebidas')

        # Vincula um material para testar proteção contra exclusão
        material = Material.objects.create(name='Leite Integral', category=category)
        delete_blocked = self.client.post(
            reverse('materials:category_delete', args=[category.pk])
        )
        self.assertRedirects(delete_blocked, reverse('materials:category_list'))
        self.assertTrue(Category.objects.filter(pk=category.pk).exists())

        # Após remover o material, a categoria pode ser excluída
        material.delete()
        delete_ok = self.client.post(
            reverse('materials:category_delete', args=[category.pk])
        )
        self.assertRedirects(delete_ok, reverse('materials:category_list'))
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())


class MaterialCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_materiais',
            email='mat@exemplo.com',
            password='SenhaForte123!',
        )
        self.cat_med = Category.objects.create(
            name='Medicamentos',
            track_batch=True,
            track_expiration=True,
        )
        self.cat_office = Category.objects.create(
            name='Escritório',
            track_batch=False,
            track_expiration=False,
        )
        self.cat_food = Category.objects.create(
            name='Alimentício',
            track_batch=False,
            track_expiration=True,
        )

    def test_material_list_requires_login(self):
        response = self.client.get(reverse('materials:list'))
        self.assertRedirects(
            response,
            f"{reverse('login')}?next={reverse('materials:list')}",
        )

    def test_create_material_with_image_inherits_category_tracking(self):
        self.client.force_login(self.user)

        with tempfile.TemporaryDirectory() as temp_media:
            with override_settings(MEDIA_ROOT=temp_media):
                response = self.client.post(
                    reverse('materials:create'),
                    {
                        'name': 'Dipirona 500mg',
                        'sku': ' med-001 ',
                        'barcode': '7891234567890',
                        'category': self.cat_med.pk,
                        'unit': UnitOfMeasure.objects.get(code='CX').pk,
                        'minimum_stock': '10',
                        'description': 'Caixa com 20 comprimidos',
                        'image': generate_test_image(),
                        'is_active': True,
                    },
                )
                self.assertRedirects(response, reverse('materials:list'))

                material = Material.objects.get(name='Dipirona 500mg')
                self.assertEqual(material.sku, 'MED-001')
                self.assertEqual(material.category, self.cat_med)
                self.assertTrue(material.track_batch)
                self.assertTrue(material.track_expiration)
                self.assertTrue(material.requires_tracking)
                self.assertTrue(bool(material.image))

    def test_create_generic_materials_with_different_categories(self):
        self.client.force_login(self.user)

        response1 = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Caneta Esferográfica Azul',
                'sku': '',
                'category': self.cat_office.pk,
                'unit': UnitOfMeasure.objects.get(code='UN').pk,
                'minimum_stock': '20',
                'is_active': True,
            },
        )
        self.assertRedirects(response1, reverse('materials:list'))

        response2 = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Café em Grãos',
                'sku': '   ',
                'category': self.cat_food.pk,
                'unit': UnitOfMeasure.objects.get(code='KG').pk,
                'minimum_stock': '2.500',
                'is_active': True,
            },
        )
        self.assertRedirects(response2, reverse('materials:list'))

        pen = Material.objects.get(name='Caneta Esferográfica Azul')
        coffee = Material.objects.get(name='Café em Grãos')
        self.assertIsNone(pen.sku)
        self.assertFalse(pen.requires_tracking)
        self.assertIsNone(coffee.sku)
        self.assertFalse(coffee.track_batch)
        self.assertTrue(coffee.track_expiration)

    def test_list_filters_by_category_tracking_and_search(self):
        self.client.force_login(self.user)
        Material.objects.create(
            name='Papel A4',
            sku='ESC-01',
            category=self.cat_office,
        )
        Material.objects.create(
            name='Dipirona',
            sku='MED-01',
            category=self.cat_med,
        )

        res_cat = self.client.get(reverse('materials:list'), {'category': self.cat_med.pk})
        self.assertContains(res_cat, 'Dipirona')
        self.assertNotContains(res_cat, 'Papel A4')

        res_batch = self.client.get(reverse('materials:list'), {'tracking': 'batch'})
        self.assertContains(res_batch, 'Dipirona')
        self.assertNotContains(res_batch, 'Papel A4')

        res_search = self.client.get(reverse('materials:list'), {'q': 'ESC-01'})
        self.assertContains(res_search, 'Papel A4')
        self.assertNotContains(res_search, 'Dipirona')

    def test_detail_update_and_delete_material(self):
        self.client.force_login(self.user)
        unit_liter = UnitOfMeasure.objects.get(code='L')
        material = Material.objects.create(
            name='Álcool 70%',
            category=self.cat_office,
            unit=unit_liter,
        )

        detail_res = self.client.get(reverse('materials:detail', args=[material.pk]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, 'Álcool 70%')
        self.assertContains(detail_res, 'Litro (L)')

        update_res = self.client.post(
            reverse('materials:update', args=[material.pk]),
            {
                'name': 'Álcool 70% Hospitalar',
                'sku': 'MED-70',
                'category': self.cat_med.pk,
                'unit': unit_liter.pk,
                'minimum_stock': '5',
                'is_active': True,
            },
        )
        self.assertRedirects(update_res, reverse('materials:list'))
        material.refresh_from_db()
        self.assertEqual(material.name, 'Álcool 70% Hospitalar')
        self.assertEqual(material.category, self.cat_med)
        self.assertTrue(material.track_batch)

        delete_res = self.client.post(reverse('materials:delete', args=[material.pk]))
        self.assertRedirects(delete_res, reverse('materials:list'))
        self.assertFalse(Material.objects.filter(pk=material.pk).exists())

    def test_dashboard_displays_active_materials_count(self):
        self.client.force_login(self.user)
        Material.objects.create(name='Item Ativo', category=self.cat_office, is_active=True)
        Material.objects.create(name='Item Inativo', category=self.cat_office, is_active=False)

        response = self.client.get(reverse('core:dashboard'))
        self.assertEqual(response.context['materials_count'], 1)

    def test_material_search_api_and_decimal_formatting_without_scientific_notation(self):
        from datetime import date
        from decimal import Decimal

        from apps.core.utils import format_decimal
        from apps.inventory.models import StockBalance
        from apps.warehouses.models import Warehouse

        self.assertEqual(format_decimal(Decimal('10.000')), '10')
        self.assertEqual(format_decimal(Decimal('100.000')), '100')
        self.assertEqual(format_decimal(Decimal('12.500')), '12.5')
        self.assertEqual(format_decimal(Decimal('0.000')), '0')

        self.client.force_login(self.user)
        wh = Warehouse.objects.create(name='Central', is_active=True)
        mat_milk = Material.objects.create(
            name='Leite Integral',
            sku='ALI-10',
            barcode='7890001112223',
            category=self.cat_med,
        )
        mat_pen = Material.objects.create(
            name='Caneta Azul',
            sku='ESC-10',
            category=self.cat_office,
        )

        # Saldo exatamente 10.000 (que .normalize() transformaria em '1E+1')
        StockBalance.objects.create(
            material=mat_milk,
            warehouse=wh,
            batch_number='L10',
            expiration_date=date(2026, 12, 31),
            quantity=Decimal('10.000'),
        )

        # Busca geral por SKU/EAN
        res_ean = self.client.get(reverse('materials:search_api'), {'q': '7890001112223'})
        self.assertEqual(res_ean.status_code, 200)
        results = res_ean.json()['results']
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['id'], mat_milk.pk)

        # Busca filtrada por warehouse traz apenas itens com saldo positivo e formata '10' (não '1E+1')
        res_wh = self.client.get(reverse('materials:search_api'), {'warehouse': wh.pk})
        wh_results = res_wh.json()['results']
        self.assertEqual(len(wh_results), 1)
        self.assertEqual(wh_results[0]['id'], mat_milk.pk)
        self.assertEqual(wh_results[0]['available_stock'], '10')
        self.assertEqual(wh_results[0]['balances'][0]['quantity'], '10')
        self.assertNotIn('E', wh_results[0]['balances'][0]['quantity'])


class UnitOfMeasureCRUDTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_unidades',
            email='unit@exemplo.com',
            password='SenhaForte123!',
        )

    def test_default_units_seeded_and_crud_with_protection(self):
        self.client.force_login(self.user)

        # Unidades padrão já existem pela migração de dados
        self.assertTrue(UnitOfMeasure.objects.filter(code='UN').exists())

        # Cadastra nova unidade dinamicamente (sigla normalizada para maiúsculas)
        create_res = self.client.post(
            reverse('materials:unit_create'),
            {'code': ' gl ', 'name': 'Galão', 'is_active': True},
        )
        self.assertRedirects(create_res, reverse('materials:unit_list'))
        unit = UnitOfMeasure.objects.get(code='GL')
        self.assertEqual(unit.full_label, 'Galão (GL)')

        # Atualiza descrição
        update_res = self.client.post(
            reverse('materials:unit_update', args=[unit.pk]),
            {'code': 'GL', 'name': 'Galão 5L', 'is_active': True},
        )
        self.assertRedirects(update_res, reverse('materials:unit_list'))
        unit.refresh_from_db()
        self.assertEqual(unit.name, 'Galão 5L')

        # Vincula a um material: exclusão deve ser protegida
        cat = Category.objects.create(name='Limpeza')
        mat = Material.objects.create(name='Desinfetante', category=cat, unit=unit)

        del_blocked = self.client.post(reverse('materials:unit_delete', args=[unit.pk]))
        self.assertRedirects(del_blocked, reverse('materials:unit_list'))
        self.assertTrue(UnitOfMeasure.objects.filter(pk=unit.pk).exists())

        # Após remover o material, a unidade pode ser excluída
        mat.delete()
        del_ok = self.client.post(reverse('materials:unit_delete', args=[unit.pk]))
        self.assertRedirects(del_ok, reverse('materials:unit_list'))
        self.assertFalse(UnitOfMeasure.objects.filter(pk=unit.pk).exists())


class QuickCreateModalAPITests(TestCase):
    """Testa todos os 8 endpoints AJAX de cadastro rápido via modal e suas permissões."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_quick',
            email='quick@exemplo.com',
            password='SenhaForte123!',
        )
        self.basic_user = User.objects.create_user(
            username='basico_quick',
            email='basico@exemplo.com',
            password='SenhaForte123!',
        )

    def test_all_quick_create_endpoints_enforce_permissions(self):
        self.client.force_login(self.basic_user)
        endpoints = [
            (reverse('materials:category_quick_create'), {'name': 'Nova Cat'}),
            (reverse('materials:unit_quick_create'), {'code': 'FD', 'name': 'Fardo'}),
            (reverse('suppliers:quick_create'), {'name': 'Fornecedor X'}),
            (reverse('inventory:costcenter_quick_create'), {'name': 'Setor X'}),
            (reverse('pharmacy:group_quick_create'), {'name': 'Analgésicos'}),
            (reverse('pharmacy:form_quick_create'), {'name': 'Comprimido'}),
            (reverse('safety:type_quick_create'), {'name': 'Luvas'}),
            (reverse('it_assets:type_quick_create'), {'name': 'Notebook'}),
        ]
        for url, payload in endpoints:
            res = self.client.post(url, payload)
            self.assertEqual(res.status_code, 403, f'Esperava 403 em {url}')

    def test_category_and_unit_quick_create(self):
        self.client.force_login(self.admin)

        res_cat = self.client.post(
            reverse('materials:category_quick_create'),
            {
                'name': 'Reagentes',
                'track_batch': '1',
                'track_expiration': '1',
                'extra_profile': 'NONE',
            },
        )
        self.assertEqual(res_cat.status_code, 201)
        data_cat = res_cat.json()
        self.assertEqual(data_cat['label'], 'Reagentes')
        self.assertTrue(data_cat['track_batch'])
        self.assertTrue(data_cat['track_expiration'])

        # Duplicada -> 400
        dup_cat = self.client.post(
            reverse('materials:category_quick_create'), {'name': 'reagentes'}
        )
        self.assertEqual(dup_cat.status_code, 400)

        res_unit = self.client.post(
            reverse('materials:unit_quick_create'),
            {'code': 'tub', 'name': 'Tubo'},
        )
        self.assertEqual(res_unit.status_code, 201)
        data_unit = res_unit.json()
        self.assertEqual(data_unit['code'], 'TUB')
        self.assertEqual(data_unit['label'], 'Tubo (TUB)')

        # Duplicada -> 400
        dup_unit = self.client.post(
            reverse('materials:unit_quick_create'),
            {'code': 'TUB', 'name': 'Outro'},
        )
        self.assertEqual(dup_unit.status_code, 400)

    def test_supplier_and_costcenter_quick_create(self):
        self.client.force_login(self.admin)

        res_sup = self.client.post(
            reverse('suppliers:quick_create'),
            {
                'name': 'Parceiro Alpha',
                'document': '12.345.678/0001-99',
                'phone': '(11) 98888-7777',
                'email': 'alpha@teste.com',
            },
        )
        self.assertEqual(res_sup.status_code, 201)
        self.assertEqual(res_sup.json()['label'], 'Parceiro Alpha')

        # Documento duplicado -> 400
        dup_sup = self.client.post(
            reverse('suppliers:quick_create'),
            {'name': 'Outro', 'document': '12.345.678/0001-99'},
        )
        self.assertEqual(dup_sup.status_code, 400)

        res_cc = self.client.post(
            reverse('inventory:costcenter_quick_create'),
            {'name': 'Manutenção Predial', 'code': 'mp-01', 'responsible': 'Carlos'},
        )
        self.assertEqual(res_cc.status_code, 201)
        self.assertIn('MP-01', res_cc.json()['label'])

        # Código duplicado -> 400
        dup_cc = self.client.post(
            reverse('inventory:costcenter_quick_create'),
            {'name': 'Outro Setor', 'code': 'MP-01'},
        )
        self.assertEqual(dup_cc.status_code, 400)

    def test_complementary_quick_create_endpoints(self):
        self.client.force_login(self.admin)

        cases = [
            (reverse('pharmacy:group_quick_create'), 'Antibióticos'),
            (reverse('pharmacy:form_quick_create'), 'Cápsula'),
            (reverse('safety:type_quick_create'), 'Capacete'),
            (reverse('it_assets:type_quick_create'), 'Switch'),
        ]
        for url, name in cases:
            res = self.client.post(url, {'name': name, 'description': 'Teste'})
            self.assertEqual(res.status_code, 201, f'Falha ao criar em {url}')
            self.assertEqual(res.json()['label'], name)
            dup = self.client.post(url, {'name': name.lower()})
            self.assertEqual(dup.status_code, 400, f'Esperava 400 para duplicado em {url}')

    def test_material_form_shows_quick_modal_only_with_permission(self):
        from django.contrib.auth.models import Permission

        self.basic_user.user_permissions.add(
            Permission.objects.get(codename='access_materiais_page'),
            Permission.objects.get(codename='add_material'),
        )
        self.client.force_login(self.basic_user)
        res = self.client.get(reverse('materials:create'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'data-quick-modal="qm-category"')
        self.assertNotContains(res, 'data-quick-modal="qm-unit"')

        self.client.force_login(self.admin)
        res_admin = self.client.get(reverse('materials:create'))
        self.assertEqual(res_admin.status_code, 200)
        self.assertContains(res_admin, 'data-quick-modal="qm-category"')
        self.assertContains(res_admin, 'data-quick-modal="qm-unit"')
