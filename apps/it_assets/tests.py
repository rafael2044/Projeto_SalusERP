from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.inventory.models import CostCenter
from apps.materials.models import Category, Material, UnitOfMeasure
from apps.warehouses.models import Warehouse

from .apps import IT_MATERIAL_PROFILE_CODE
from .models import ItAssetUnit, ItItemType, ItMaterialProfile

User = get_user_model()


class ItAssetsAndSerialNumbersTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_ti',
            email='ti@exemplo.com',
            password='abcde!',
        )
        self.unit_un = UnitOfMeasure.objects.get(code='UN')
        self.cat_ti = Category.objects.create(
            name='Equipamentos de T.I.',
            extra_profile=IT_MATERIAL_PROFILE_CODE,
        )
        self.wh = Warehouse.objects.create(name='Almoxarifado T.I.')
        self.cc = CostCenter.objects.create(name='Financeiro', code='FIN')

    def test_it_material_and_multiple_serialized_asset_units(self):
        self.client.force_login(self.admin)

        res_type = self.client.post(
            reverse('it_assets:type_create'),
            {'name': 'Notebook', 'description': 'Computadores portáteis', 'is_active': True},
        )
        self.assertRedirects(res_type, reverse('it_assets:type_list'))
        it_type = ItItemType.objects.get(name='Notebook')

        # 1. Cadastra o Material de estoque (modelo único de notebook)
        res_mat = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Notebook Dell Latitude 5440',
                'sku': 'TI-NB-5440',
                'category': self.cat_ti.pk,
                'unit': self.unit_un.pk,
                'minimum_stock': '2',
                'is_active': True,
            },
        )
        mat = Material.objects.get(sku='TI-NB-5440')
        expected_url = reverse('it_assets:item_by_material', args=[mat.pk])
        self.assertRedirects(res_mat, expected_url)

        # 2. Cadastra o perfil técnico de T.I.
        res_prof = self.client.post(
            expected_url,
            {
                'item_type': it_type.pk,
                'brand': 'Dell',
                'model_name': 'Latitude 5440',
                'part_number': 'lat-5440-i7',
                'voltage': ItMaterialProfile.Voltage.BIVOLT,
                'warranty_months': '36',
                'requires_serial': True,
                'technical_specs': 'Core i7, 16GB RAM, SSD 512GB',
            },
        )
        profile = ItMaterialProfile.objects.get(material=mat)
        self.assertRedirects(res_prof, reverse('it_assets:item_detail', args=[profile.pk]))
        self.assertEqual(profile.part_number, 'LAT-5440-I7')

        # 3. Cadastra 2 notebooks iguais com patrimônios e números de série diferentes
        res_u1 = self.client.post(
            f"{reverse('it_assets:asset_create')}?profile={profile.pk}",
            {
                'it_profile': profile.pk,
                'asset_tag': 'pat-001',
                'serial_number': 'sn-aaa111',
                'status': ItAssetUnit.Status.IN_USE,
                'cost_center': self.cc.pk,
                'assigned_to': 'Maria Silva',
            },
        )
        self.assertRedirects(res_u1, reverse('it_assets:item_detail', args=[profile.pk]))

        from decimal import Decimal

        from apps.inventory.models import StockBalance

        StockBalance.objects.create(material=mat, warehouse=self.wh, quantity=Decimal('1'))

        res_u2 = self.client.post(
            f"{reverse('it_assets:asset_create')}?profile={profile.pk}",
            {
                'it_profile': profile.pk,
                'asset_tag': 'pat-002',
                'serial_number': 'sn-bbb222',
                'status': ItAssetUnit.Status.IN_STOCK,
                'warehouse': self.wh.pk,
            },
        )
        self.assertRedirects(res_u2, reverse('it_assets:item_detail', args=[profile.pk]))
        self.assertEqual(profile.asset_units.count(), 2)

        # Busca por patrimônio e por responsável na listagem geral de patrimônio
        res_search = self.client.get(reverse('it_assets:asset_list'), {'q': 'PAT-001'})
        self.assertContains(res_search, 'SN-AAA111')
        self.assertContains(res_search, 'Maria Silva')
        self.assertNotContains(res_search, 'PAT-002')

        # Não permite excluir o perfil de T.I. enquanto houver patrimônios vinculados
        self.client.post(reverse('it_assets:item_delete', args=[profile.pk]))
        self.assertTrue(ItMaterialProfile.objects.filter(pk=profile.pk).exists())

    def test_asset_selection_in_exit_transfer_fulfillment_and_cancel_revert(self):
        from decimal import Decimal

        from apps.inventory.models import MaterialRequest, StockBalance, StockMovement
        from apps.inventory.services import create_material_request

        self.client.force_login(self.admin)
        wh_dest = Warehouse.objects.create(name='Almoxarifado Filial')
        it_type = ItItemType.objects.create(name='Periférico')
        mat = Material.objects.create(
            name='Mouse Logitech M90',
            category=self.cat_ti,
            unit=self.unit_un,
        )
        profile = ItMaterialProfile.objects.create(
            material=mat,
            item_type=it_type,
            brand='Logitech',
            model_name='M90',
            requires_serial=True,
        )
        StockBalance.objects.create(material=mat, warehouse=self.wh, quantity=Decimal('3'))

        a1 = ItAssetUnit.objects.create(
            it_profile=profile, asset_tag='PAT-M1', serial_number='SN-M1',
            status=ItAssetUnit.Status.IN_STOCK, warehouse=self.wh,
        )
        a2 = ItAssetUnit.objects.create(
            it_profile=profile, asset_tag='PAT-M2', serial_number='SN-M2',
            status=ItAssetUnit.Status.IN_STOCK, warehouse=self.wh,
        )
        a3 = ItAssetUnit.objects.create(
            it_profile=profile, asset_tag='PAT-M3', serial_number='SN-M3',
            status=ItAssetUnit.Status.IN_STOCK, warehouse=self.wh,
        )

        # 1. Saída selecionando PAT-M1 -> muda automaticamente para IN_USE no setor
        res_exit = self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh.pk,
                'cost_center': self.cc.pk,
                'recipient': 'Carlos Lima',
                'document_number': 'SAI-TI-1',
                'notes': '',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': mat.pk,
                'items-0-quantity': '1',
                'items-0-batch_number': '',
                'items-0-expiration_date': '',
                'items-0-asset_ids': str(a1.pk),
            },
        )
        mov_exit = StockMovement.objects.get(document_number='SAI-TI-1')
        self.assertRedirects(res_exit, reverse('inventory:movement_detail', args=[mov_exit.pk]))
        a1.refresh_from_db()
        self.assertEqual(a1.status, ItAssetUnit.Status.IN_USE)
        self.assertEqual(a1.cost_center, self.cc)
        self.assertEqual(a1.assigned_to, 'Carlos Lima')
        self.assertIsNone(a1.warehouse)

        # Detalhe da movimentação exibe a tag do patrimônio
        detail = self.client.get(reverse('inventory:movement_detail', args=[mov_exit.pk]))
        self.assertContains(detail, 'PAT-M1')

        # Estorno da saída reverte PAT-M1 automaticamente para IN_STOCK no almoxarifado original
        self.client.post(reverse('inventory:movement_cancel', args=[mov_exit.pk]))
        a1.refresh_from_db()
        self.assertEqual(a1.status, ItAssetUnit.Status.IN_STOCK)
        self.assertEqual(a1.warehouse, self.wh)
        self.assertIsNone(a1.cost_center)
        self.assertEqual(a1.assigned_to, '')

        # 2. Transferência selecionando PAT-M2 -> atualiza warehouse para wh_dest
        self.client.post(
            reverse('inventory:transfer'),
            {
                'source_warehouse': self.wh.pk,
                'destination_warehouse': wh_dest.pk,
                'document_number': 'TRF-TI-1',
                'notes': '',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': mat.pk,
                'items-0-quantity': '1',
                'items-0-batch_number': '',
                'items-0-expiration_date': '',
                'items-0-asset_ids': str(a2.pk),
            },
        )
        a2.refresh_from_db()
        self.assertEqual(a2.status, ItAssetUnit.Status.IN_STOCK)
        self.assertEqual(a2.warehouse, wh_dest)

        # 3. Atendimento de pedido selecionando PAT-M3 + alternativa manual para outra unidade
        req = create_material_request(
            warehouse=self.wh,
            cost_center=self.cc,
            items=[{'material': mat, 'requested_quantity': Decimal('2')}],
            user=self.admin,
        )
        req_item = req.items.get()
        res_fulfill = self.client.post(
            reverse('inventory:fulfillment_process', args=[req.pk]),
            {
                f'fulfilled_{req_item.pk}': '2',
                f'assets_{req_item.pk}': [str(a3.pk)],  # selecionou apenas 1 dos 2 (outro fica manual)
            },
        )
        self.assertRedirects(res_fulfill, reverse('inventory:request_detail', args=[req.pk]))
        a3.refresh_from_db()
        a1.refresh_from_db()
        self.assertEqual(a3.status, ItAssetUnit.Status.IN_USE)
        self.assertEqual(a3.cost_center, self.cc)
        self.assertEqual(a1.status, ItAssetUnit.Status.IN_STOCK)  # não selecionado permanece manual

    def test_stock_validation_and_return_in_use_asset_to_stock(self):
        from decimal import Decimal

        from apps.inventory.models import StockBalance, StockMovement

        self.client.force_login(self.admin)
        it_type = ItItemType.objects.create(name='Notebook')
        mat = Material.objects.create(
            name='Notebook Lenovo ThinkPad',
            category=self.cat_ti,
            unit=self.unit_un,
        )
        profile = ItMaterialProfile.objects.create(
            material=mat,
            item_type=it_type,
            brand='Lenovo',
            model_name='T14',
            requires_serial=True,
        )

        # 1. Sem saldo no almoxarifado: bloqueia cadastro como IN_STOCK
        blocked_res = self.client.post(
            reverse('it_assets:asset_create'),
            {
                'it_profile': profile.pk,
                'asset_tag': 'PAT-BLK',
                'serial_number': 'SN-BLK',
                'status': ItAssetUnit.Status.IN_STOCK,
                'warehouse': self.wh.pk,
            },
        )
        self.assertEqual(blocked_res.status_code, 200)
        self.assertFalse(ItAssetUnit.objects.filter(asset_tag='PAT-BLK').exists())

        # 2. Equipamento legado já em uso: permitido mesmo com saldo 0
        legacy_res = self.client.post(
            reverse('it_assets:asset_create'),
            {
                'it_profile': profile.pk,
                'asset_tag': 'PAT-LEG',
                'serial_number': 'SN-LEG',
                'status': ItAssetUnit.Status.IN_USE,
                'cost_center': self.cc.pk,
                'assigned_to': 'João Pereira',
            },
        )
        self.assertRedirects(legacy_res, reverse('it_assets:asset_list'))
        asset = ItAssetUnit.objects.get(asset_tag='PAT-LEG')
        self.assertEqual(asset.status, ItAssetUnit.Status.IN_USE)

        # 3. Devolver ao estoque: cria movimentação RETURN (+1 UN) e muda status para IN_STOCK
        ret_res = self.client.post(
            reverse('it_assets:asset_return', args=[asset.pk]),
            {
                'destination_warehouse': self.wh.pk,
                'notes': 'Colaborador trocou de equipamento',
            },
        )
        self.assertRedirects(ret_res, reverse('it_assets:item_detail', args=[profile.pk]))
        asset.refresh_from_db()
        self.assertEqual(asset.status, ItAssetUnit.Status.IN_STOCK)
        self.assertEqual(asset.warehouse, self.wh)
        self.assertIsNone(asset.cost_center)
        self.assertEqual(asset.assigned_to, '')
        self.assertEqual(
            StockBalance.objects.get(material=mat, warehouse=self.wh).quantity,
            Decimal('1'),
        )

        # 4. Cancelar a devolução estorna o saldo para 0 e reverte o patrimônio para IN_USE
        mov = StockMovement.objects.get(
            movement_type=StockMovement.MovementType.RETURN,
            document_number='DEV-PAT-PAT-LEG',
        )
        self.client.post(reverse('inventory:movement_cancel', args=[mov.pk]))
        asset.refresh_from_db()
        self.assertEqual(asset.status, ItAssetUnit.Status.IN_USE)
        self.assertEqual(asset.cost_center, self.cc)
        self.assertEqual(asset.assigned_to, 'João Pereira')
        self.assertEqual(
            StockBalance.objects.get(material=mat, warehouse=self.wh).quantity,
            Decimal('0'),
        )
