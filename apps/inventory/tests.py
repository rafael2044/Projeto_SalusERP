from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.materials.models import Category, Material, UnitOfMeasure
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

from .models import CostCenter, MaterialRequest, StockBalance, StockMovement

User = get_user_model()


class InventoryMovementsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='operador_estoque',
            email='inv@exemplo.com',
            password='SenhaForte123!',
        )
        self.supplier = Supplier.objects.create(name='Distribuidora Alfa', is_active=True)
        self.wh_central = Warehouse.objects.create(name='Almoxarifado Central', is_active=True)
        self.wh_filial = Warehouse.objects.create(name='Depósito Filial', is_active=True)
        self.cost_center = CostCenter.objects.create(
            name='Administrativo', code='ADM', is_active=True
        )
        from datetime import time as dt_time

        from .models import CostCenterRequestWindow

        for day in range(7):
            CostCenterRequestWindow.objects.create(
                cost_center=self.cost_center,
                weekday=day,
                start_time=dt_time(0, 0),
                end_time=dt_time(23, 59),
            )

        self.cat_office = Category.objects.create(
            name='Escritório',
            track_batch=False,
            track_expiration=False,
        )
        self.cat_food = Category.objects.create(
            name='Alimentício',
            track_batch=True,
            track_expiration=True,
        )

        self.unit_un = UnitOfMeasure.objects.get(code='UN')
        self.unit_l = UnitOfMeasure.objects.get(code='L')

        self.pen = Material.objects.create(
            name='Caneta Azul',
            category=self.cat_office,
            unit=self.unit_un,
        )
        self.milk = Material.objects.create(
            name='Leite Integral',
            category=self.cat_food,
            unit=self.unit_l,
        )

    def _entry_payload(self, items, **header):
        data = {
            'supplier': header.get('supplier', self.supplier.pk),
            'destination_warehouse': header.get('destination_warehouse', self.wh_central.pk),
            'invoice_number': header.get('invoice_number', header.get('document_number', 'NF-100')),
            'invoice_series': header.get('invoice_series', ''),
            'issue_date': header.get('issue_date', '2026-12-01'),
            'due_date': header.get('due_date', ''),
            'received_date': header.get('received_date', '2026-12-03'),
            'discount': header.get('discount', '0.00'),
            'freight': header.get('freight', '0.00'),
            'notes': header.get('notes', ''),
            'items-TOTAL_FORMS': str(len(items)),
            'items-INITIAL_FORMS': '0',
            'items-MIN_NUM_FORMS': '0',
            'items-MAX_NUM_FORMS': '1000',
        }
        for idx, item in enumerate(items):
            data[f'items-{idx}-material'] = item['material']
            data[f'items-{idx}-quantity'] = item['quantity']
            data[f'items-{idx}-unit_cost'] = item.get('unit_cost', '10.00')
            data[f'items-{idx}-batch_number'] = item.get('batch_number', '')
            data[f'items-{idx}-expiration_date'] = item.get('expiration_date', '')
            if 'entry_unit' in item:
                data[f'items-{idx}-entry_unit'] = item['entry_unit']
            if 'conversion_factor' in item:
                data[f'items-{idx}-conversion_factor'] = item['conversion_factor']
        return data

    def _transfer_payload(self, items, **header):
        data = {
            'source_warehouse': header.get('source_warehouse', self.wh_central.pk),
            'destination_warehouse': header.get('destination_warehouse', self.wh_filial.pk),
            'document_number': header.get('document_number', 'TRF-01'),
            'notes': header.get('notes', ''),
            'items-TOTAL_FORMS': str(len(items)),
            'items-INITIAL_FORMS': '0',
            'items-MIN_NUM_FORMS': '0',
            'items-MAX_NUM_FORMS': '1000',
        }
        for idx, item in enumerate(items):
            data[f'items-{idx}-material'] = item['material']
            data[f'items-{idx}-quantity'] = item['quantity']
            data[f'items-{idx}-unit_cost'] = item.get('unit_cost', '10.00')
            data[f'items-{idx}-batch_number'] = item.get('batch_number', '')
            data[f'items-{idx}-expiration_date'] = item.get('expiration_date', '')
            if 'entry_unit' in item:
                data[f'items-{idx}-entry_unit'] = item['entry_unit']
            if 'conversion_factor' in item:
                data[f'items-{idx}-conversion_factor'] = item['conversion_factor']
        return data

    def test_inventory_routes_require_login(self):
        for url_name in (
            'inventory:costcenter_list',
            'inventory:balance_list',
            'inventory:movement_list',
            'inventory:entry',
            'inventory:exit',
            'inventory:transfer',
        ):
            url = reverse(url_name)
            response = self.client.get(url)
            self.assertRedirects(response, f"{reverse('login')}?next={url}")

    def test_multi_item_entry_and_cancel_restores_all_balances(self):
        self.client.force_login(self.user)

        payload = self._entry_payload(
            [
                {'material': self.pen.pk, 'quantity': '15'},
                {
                    'material': self.milk.pk,
                    'quantity': '20',
                    'batch_number': ' lt-01 ',
                    'expiration_date': '2026-12-31',
                },
            ],
            document_number='NF-999',
        )
        res = self.client.post(reverse('inventory:entry'), payload)
        movement = StockMovement.objects.get()
        self.assertRedirects(res, reverse('inventory:movement_detail', args=[movement.pk]))
        self.assertEqual(movement.items.count(), 2)
        self.assertEqual(movement.document_number, 'NF-999')

        pen_bal = StockBalance.objects.get(material=self.pen, warehouse=self.wh_central)
        milk_bal = StockBalance.objects.get(
            material=self.milk,
            warehouse=self.wh_central,
            batch_number='LT-01',
            expiration_date=date(2026, 12, 31),
        )
        self.assertEqual(pen_bal.quantity, Decimal('15'))
        self.assertEqual(milk_bal.quantity, Decimal('20'))

        # Cancela a entrada inteira e verifica o estorno de ambos os materiais
        cancel_res = self.client.post(
            reverse('inventory:movement_cancel', args=[movement.pk]),
            {'cancellation_reason': 'NF lançada em duplicidade'},
        )
        self.assertRedirects(
            cancel_res, reverse('inventory:movement_detail', args=[movement.pk])
        )
        movement.refresh_from_db()
        pen_bal.refresh_from_db()
        milk_bal.refresh_from_db()

        self.assertTrue(movement.is_cancelled)
        self.assertEqual(movement.cancelled_by, self.user)
        self.assertEqual(movement.cancellation_reason, 'NF lançada em duplicidade')
        self.assertEqual(pen_bal.quantity, Decimal('0'))
        self.assertEqual(milk_bal.quantity, Decimal('0'))

        # Dashboard não conta movimentações canceladas
        dash = self.client.get(reverse('core:dashboard'))
        self.assertEqual(dash.context['movements_count'], 0)

    def test_multi_item_transfer_atomic_rollback_and_cancel(self):
        self.client.force_login(self.user)

        # Entrada inicial com 2 materiais no Central
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [
                    {'material': self.pen.pk, 'quantity': '10'},
                    {
                        'material': self.milk.pk,
                        'quantity': '10',
                        'batch_number': 'L1',
                        'expiration_date': '2026-12-31',
                    },
                ]
            ),
        )
        entry_mov = StockMovement.objects.get(movement_type='ENTRY')

        # Transferência onde o 2º item estoura o saldo: 1º item NÃO pode ser debitado (atomicidade)
        bad_transfer = self.client.post(
            reverse('inventory:transfer'),
            self._transfer_payload(
                [
                    {'material': self.pen.pk, 'quantity': '4'},
                    {
                        'material': self.milk.pk,
                        'quantity': '99',
                        'batch_number': 'L1',
                        'expiration_date': '2026-12-31',
                    },
                ]
            ),
        )
        self.assertEqual(bad_transfer.status_code, 200)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )
        self.assertEqual(StockMovement.objects.filter(movement_type='TRANSFER').count(), 0)

        # Transferência válida com 2 itens
        ok_transfer = self.client.post(
            reverse('inventory:transfer'),
            self._transfer_payload(
                [
                    {'material': self.pen.pk, 'quantity': '4'},
                    {
                        'material': self.milk.pk,
                        'quantity': '6',
                        'batch_number': 'L1',
                        'expiration_date': '2026-12-31',
                    },
                ]
            ),
        )
        transfer_mov = StockMovement.objects.get(movement_type='TRANSFER')
        self.assertRedirects(
            ok_transfer, reverse('inventory:movement_detail', args=[transfer_mov.pk])
        )

        # Tentar cancelar a ENTRADA original agora deve falhar (pois parte já foi transferida!)
        self.client.post(reverse('inventory:movement_cancel', args=[entry_mov.pk]))
        entry_mov.refresh_from_db()
        self.assertFalse(entry_mov.is_cancelled)

        # Cancelar a TRANSFERÊNCIA devolve ambos os itens da Filial para o Central
        self.client.post(reverse('inventory:movement_cancel', args=[transfer_mov.pk]))
        transfer_mov.refresh_from_db()
        self.assertTrue(transfer_mov.is_cancelled)

        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_filial).quantity,
            Decimal('0'),
        )
        self.assertEqual(
            StockBalance.objects.get(
                material=self.milk,
                warehouse=self.wh_central,
                batch_number='L1',
                expiration_date=date(2026, 12, 31),
            ).quantity,
            Decimal('10'),
        )
        self.assertEqual(
            StockBalance.objects.get(
                material=self.milk,
                warehouse=self.wh_filial,
                batch_number='L1',
                expiration_date=date(2026, 12, 31),
            ).quantity,
            Decimal('0'),
        )

        # Agora sim, a ENTRADA original pode ser cancelada com sucesso!
        self.client.post(reverse('inventory:movement_cancel', args=[entry_mov.pk]))
        entry_mov.refresh_from_db()
        self.assertTrue(entry_mov.is_cancelled)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('0'),
        )

    def test_multi_item_exit_atomic_rollback_and_cancel(self):
        self.client.force_login(self.user)

        # Entrada inicial de 2 materiais no Central
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [
                    {'material': self.pen.pk, 'quantity': '10'},
                    {
                        'material': self.milk.pk,
                        'quantity': '15',
                        'batch_number': 'L2',
                        'expiration_date': '2026-12-31',
                    },
                ]
            ),
        )

        # Saída onde o 2º item excede o saldo: rollback completo (1º item permanece 10)
        bad_exit = self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh_central.pk,
                'cost_center': self.cost_center.pk,
                'recipient': 'João Silva',
                'document_number': 'REQ-01',
                'items-TOTAL_FORMS': '2',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '3',
                'items-1-material': self.milk.pk,
                'items-1-quantity': '50',
                'items-1-batch_number': 'L2',
                'items-1-expiration_date': '2026-12-31',
            },
        )
        self.assertEqual(bad_exit.status_code, 200)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )
        self.assertEqual(StockMovement.objects.filter(movement_type='EXIT').count(), 0)

        # Saída válida com 2 itens
        ok_exit = self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh_central.pk,
                'cost_center': self.cost_center.pk,
                'recipient': 'João Silva',
                'document_number': 'REQ-02',
                'notes': 'Consumo mensal',
                'items-TOTAL_FORMS': '2',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '4',
                'items-1-material': self.milk.pk,
                'items-1-quantity': '5',
                'items-1-batch_number': 'L2',
                'items-1-expiration_date': '2026-12-31',
            },
        )
        exit_mov = StockMovement.objects.get(movement_type='EXIT')
        self.assertRedirects(
            ok_exit, reverse('inventory:movement_detail', args=[exit_mov.pk])
        )
        self.assertEqual(exit_mov.cost_center, self.cost_center)
        self.assertEqual(exit_mov.recipient, 'João Silva')
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('6'),
        )
        self.assertEqual(
            StockBalance.objects.get(
                material=self.milk,
                warehouse=self.wh_central,
                batch_number='L2',
                expiration_date=date(2026, 12, 31),
            ).quantity,
            Decimal('10'),
        )

        # Filtro por tipo EXIT e por cost_center funciona na listagem
        list_res = self.client.get(
            reverse('inventory:movement_list'),
            {'type': 'EXIT', 'cost_center': self.cost_center.pk},
        )
        self.assertContains(list_res, 'REQ-02')
        self.assertContains(list_res, 'Administrativo')

        # Cancelar a SAÍDA devolve os saldos à origem
        self.client.post(
            reverse('inventory:movement_cancel', args=[exit_mov.pk]),
            {'cancellation_reason': 'Requisição cancelada'},
        )
        exit_mov.refresh_from_db()
        self.assertTrue(exit_mov.is_cancelled)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )
        self.assertEqual(
            StockBalance.objects.get(
                material=self.milk,
                warehouse=self.wh_central,
                batch_number='L2',
                expiration_date=date(2026, 12, 31),
            ).quantity,
            Decimal('15'),
        )

    def test_weighted_average_cost_and_immutable_exit_snapshot(self):
        self.client.force_login(self.user)

        # 1. Estoque inicial zerado: entrada de 10 UN a R$ 10,00 no Central -> CMP = 10,0000
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '10.00'}],
                destination_warehouse=self.wh_central.pk,
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('10.0000'))

        # 2. Segunda entrada em OUTRO almoxarifado (Filial): 10 UN a R$ 20,00
        # Saldo global = 10 + 10 = 20; CMP = (10*10 + 10*20) / 20 = 15,0000
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '20.00'}],
                destination_warehouse=self.wh_filial.pk,
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('15.0000'))

        # 3. Transferência de 5 UN do Central para Filial NÃO altera o CMP
        self.client.post(
            reverse('inventory:transfer'),
            self._transfer_payload(
                [{'material': self.pen.pk, 'quantity': '5'}],
                source_warehouse=self.wh_central.pk,
                destination_warehouse=self.wh_filial.pk,
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('15.0000'))
        transfer_mov = StockMovement.objects.get(movement_type='TRANSFER')
        self.assertEqual(transfer_mov.total_cost, Decimal('75.00'))

        # 4. Saída de 4 UN da Filial captura snapshot do CMP atual (R$ 15,00 -> total R$ 60,00)
        self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh_filial.pk,
                'cost_center': self.cost_center.pk,
                'recipient': 'Uso Interno',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '4',
            },
        )
        exit_mov = StockMovement.objects.get(movement_type='EXIT')
        exit_item = exit_mov.items.get()
        self.assertEqual(exit_item.unit_cost, Decimal('15.0000'))
        self.assertEqual(exit_item.total_cost, Decimal('60.00'))
        self.assertEqual(exit_mov.total_cost, Decimal('60.00'))

        # 5. Nova entrada de 4 UN a R$ 35,00 no Central:
        # Saldo global antes = 16 a 15,00 (240,00) + 4 a 35,00 (140,00) = 380,00 / 20 = 19,0000
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '4', 'unit_cost': '35.00'}],
                destination_warehouse=self.wh_central.pk,
            ),
        )
        third_entry = StockMovement.objects.filter(movement_type='ENTRY').first()
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('19.0000'))

        # Snapshot da saída passada permanece intacto!
        exit_item.refresh_from_db()
        self.assertEqual(exit_item.unit_cost, Decimal('15.0000'))
        self.assertEqual(exit_item.total_cost, Decimal('60.00'))

        # 6. Cancelar a 3ª entrada restaura o CMP para R$ 15,0000 exatos
        self.client.post(reverse('inventory:movement_cancel', args=[third_entry.pk]))
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('15.0000'))

    def test_invoice_fields_freight_discount_proration_and_validation(self):
        self.client.force_login(self.user)

        # Desconto maior que produtos + frete deve ser bloqueado
        bad_res = self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '10.00'}],
                invoice_number='12345',
                freight='10.00',
                discount='200.00',
            ),
        )
        self.assertEqual(bad_res.status_code, 200)
        self.assertIn('discount', bad_res.context['form'].errors)
        self.assertEqual(StockMovement.objects.count(), 0)

        # Entrada com 2 itens + frete (60) - desconto (20) = ajuste líquido +40
        # Caneta: 10 * 10 = 100 (25% -> +10 = 110 -> CMP 11,0000)
        # Leite:  10 * 30 = 300 (75% -> +30 = 330 -> CMP 33,0000)
        ok_res = self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [
                    {'material': self.pen.pk, 'quantity': '10', 'unit_cost': '10.00'},
                    {
                        'material': self.milk.pk,
                        'quantity': '10',
                        'unit_cost': '30.00',
                        'batch_number': 'L-NF',
                        'expiration_date': '2026-12-31',
                    },
                ],
                invoice_number='004567',
                invoice_series='2',
                issue_date='2026-12-01',
                due_date='2027-01-05',
                received_date='2026-12-03',
                freight='60.00',
                discount='20.00',
                notes='Entrega completa conferida',
            ),
        )
        movement = StockMovement.objects.get()
        self.assertRedirects(
            ok_res, reverse('inventory:movement_detail', args=[movement.pk])
        )
        self.assertEqual(movement.document_number, '004567/2')
        self.assertEqual(movement.total_cost, Decimal('440.00'))

        invoice = movement.invoice
        self.assertEqual(invoice.number, '004567')
        self.assertEqual(invoice.series, '2')
        self.assertEqual(invoice.issue_date, date(2026, 12, 1))
        self.assertEqual(invoice.due_date, date(2027, 1, 5))
        self.assertEqual(invoice.received_date, date(2026, 12, 3))
        self.assertIsNotNone(invoice.entry_date)
        self.assertEqual(invoice.products_total, Decimal('400.00'))
        self.assertEqual(invoice.freight, Decimal('60.00'))
        self.assertEqual(invoice.discount, Decimal('20.00'))
        self.assertEqual(invoice.total_amount, Decimal('440.00'))
        self.assertEqual(invoice.notes, 'Entrega completa conferida')

        self.pen.refresh_from_db()
        self.milk.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('11.0000'))
        self.assertEqual(self.milk.average_cost, Decimal('33.0000'))

        detail_res = self.client.get(reverse('inventory:movement_detail', args=[movement.pk]))
        self.assertContains(detail_res, '004567')
        self.assertContains(detail_res, 'Dados da Nota Fiscal')

    def test_cost_center_crud_and_protect_when_linked_to_exit(self):
        self.client.force_login(self.user)

        create_res = self.client.post(
            reverse('inventory:costcenter_create'),
            {
                'name': 'Manutenção Predial',
                'code': ' man-01 ',
                'responsible': 'Carlos',
                'allow_requests': True,
                'is_active': True,
                'windows-TOTAL_FORMS': '0',
                'windows-INITIAL_FORMS': '0',
                'windows-MIN_NUM_FORMS': '0',
                'windows-MAX_NUM_FORMS': '1000',
            },
        )
        self.assertRedirects(create_res, reverse('inventory:costcenter_list'))
        cc = CostCenter.objects.get(name='Manutenção Predial')
        self.assertEqual(cc.code, 'MAN-01')

        # Edição
        update_res = self.client.post(
            reverse('inventory:costcenter_update', args=[cc.pk]),
            {
                'name': 'Manutenção Geral',
                'code': 'man-02',
                'responsible': 'Carlos Lima',
                'allow_requests': True,
                'is_active': True,
                'windows-TOTAL_FORMS': '0',
                'windows-INITIAL_FORMS': '0',
                'windows-MIN_NUM_FORMS': '0',
                'windows-MAX_NUM_FORMS': '1000',
            },
        )
        self.assertRedirects(update_res, reverse('inventory:costcenter_list'))
        cc.refresh_from_db()
        self.assertEqual(cc.name, 'Manutenção Geral')
        self.assertEqual(cc.code, 'MAN-02')

        # Entrada + Saída vinculada ao centro de custo para testar ProtectedError na exclusão
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '5', 'unit_cost': '2.00'}]
            ),
        )
        self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh_central.pk,
                'cost_center': cc.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '2',
            },
        )

        # Exclusão deve ser bloqueada enquanto houver saída vinculada
        del_blocked = self.client.post(
            reverse('inventory:costcenter_delete', args=[cc.pk])
        )
        self.assertRedirects(del_blocked, reverse('inventory:costcenter_list'))
        self.assertTrue(CostCenter.objects.filter(pk=cc.pk).exists())

        # Novo setor sem vínculo pode ser excluído normalmente
        temp_cc = CostCenter.objects.create(name='Setor Temporário')
        del_ok = self.client.post(
            reverse('inventory:costcenter_delete', args=[temp_cc.pk])
        )
        self.assertRedirects(del_ok, reverse('inventory:costcenter_list'))
        self.assertFalse(CostCenter.objects.filter(pk=temp_cc.pk).exists())

    def test_material_request_partial_and_full_fulfillment_and_return(self):
        from django.contrib.auth.models import Group, Permission

        # 1. Entrada inicial no Central (10 Canetas a R$ 5,00 e 10 Leites a R$ 8,00)
        self.client.force_login(self.user)
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [
                    {'material': self.pen.pk, 'quantity': '10', 'unit_cost': '5.00'},
                    {
                        'material': self.milk.pk,
                        'quantity': '10',
                        'unit_cost': '8.00',
                        'batch_number': 'LP1',
                        'expiration_date': '2026-12-31',
                    },
                ]
            ),
        )

        # 2. Usuário Solicitante tem APENAS access_pedidos_page
        solicitante = User.objects.create_user(username='solicitante_setor', password='SenhaForte123!')
        grp_sol = Group.objects.create(name='Solicitantes')
        grp_sol.permissions.add(
            Permission.objects.get(content_type__app_label='core', codename='access_pedidos_page')
        )
        solicitante.groups.add(grp_sol)
        self.client.force_login(solicitante)

        # Não pode acessar tela de atendimento (403)
        self.assertEqual(self.client.get(reverse('inventory:fulfillment_list')).status_code, 403)

        # Cria pedido multi-itens (6 canetas + 4 leites)
        req_res = self.client.post(
            reverse('inventory:request_create'),
            {
                'request_type': MaterialRequest.RequestType.SECTOR,
                'cost_center': self.cost_center.pk,
                'warehouse': self.wh_central.pk,
                'notes': 'Material para reunião',
                'items-TOTAL_FORMS': '2',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-requested_quantity': '6',
                'items-1-material': self.milk.pk,
                'items-1-requested_quantity': '4',
            },
        )
        mat_req = MaterialRequest.objects.get()
        self.assertRedirects(req_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        self.assertEqual(mat_req.status, MaterialRequest.Status.PENDING)
        pen_req_item = mat_req.items.get(material=self.pen)
        milk_req_item = mat_req.items.get(material=self.milk)

        # 3. Almoxarife atende o pedido
        self.client.force_login(self.user)

        # Bloqueia se liberada > solicitada
        over_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {
                f'fulfilled_{pen_req_item.pk}': '8',
                f'fulfilled_{milk_req_item.pk}': '4',
                f'batch_{milk_req_item.pk}': 'LP1',
                f'expiration_{milk_req_item.pk}': '2026-12-31',
            },
        )
        self.assertEqual(over_res.status_code, 200)
        mat_req.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PENDING)

        # Atendimento PARCIAL: 4 canetas (de 6) e 4 leites (de 4)
        partial_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {
                f'fulfilled_{pen_req_item.pk}': '4',
                f'fulfilled_{milk_req_item.pk}': '4',
                f'batch_{milk_req_item.pk}': 'LP1',
                f'expiration_{milk_req_item.pk}': '2026-12-31',
                'fulfillment_notes': 'Entregues 4 canetas por reserva mínima',
            },
        )
        self.assertRedirects(partial_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        mat_req.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PARTIALLY_FULFILLED)
        self.assertIsNotNone(mat_req.movement)
        self.assertEqual(mat_req.movement.movement_type, StockMovement.MovementType.EXIT)
        self.assertEqual(mat_req.movement.cost_center, self.cost_center)
        self.assertEqual(mat_req.movement.total_cost, Decimal('52.00'))  # 4*5 + 4*8

        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('6'),
        )

        # 4. Devolução vinculada ao pedido (/estoque/devolucao/?request=<id>)
        get_ret = self.client.get(reverse('inventory:return'), {'request': mat_req.pk})
        self.assertEqual(get_ret.status_code, 200)
        self.assertContains(get_ret, 'Caneta Azul')
        self.assertContains(get_ret, 'Leite Integral')
        self.assertContains(get_ret, 'LP1')

        pen_mov_item = mat_req.movement.items.get(material=self.pen)
        milk_mov_item = mat_req.movement.items.get(material=self.milk)

        # Tentativa de devolver mais do que foi liberado (5 > 4) deve ser bloqueada
        over_ret = self.client.post(
            reverse('inventory:return'),
            {
                'source_request_id': mat_req.pk,
                f'return_{pen_mov_item.pk}': '5',
                f'return_{milk_mov_item.pk}': '0',
                'recipient': 'Solicitante',
            },
        )
        self.assertEqual(over_ret.status_code, 200)
        self.assertEqual(
            StockMovement.objects.filter(movement_type=StockMovement.MovementType.RETURN).count(),
            0,
        )

        # Devolução válida de 2 canetas vinculada ao pedido (sem alterar CMP)
        ret_res = self.client.post(
            reverse('inventory:return'),
            {
                'source_request_id': mat_req.pk,
                f'return_{pen_mov_item.pk}': '2',
                f'return_{milk_mov_item.pk}': '0',
                'recipient': 'Solicitante',
                'notes': 'Sobrou da reunião',
            },
        )
        ret_mov = StockMovement.objects.get(movement_type=StockMovement.MovementType.RETURN)
        self.assertRedirects(ret_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        self.assertEqual(ret_mov.source_request, mat_req)
        self.assertEqual(ret_mov.total_cost, Decimal('10.00'))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('8'),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('5.0000'))

        # Segunda tentativa tentando devolver mais 3 canetas (já devolveu 2 de 4 -> máx. 2) é bloqueada
        over_ret2 = self.client.post(
            reverse('inventory:return'),
            {
                'source_request_id': mat_req.pk,
                f'return_{pen_mov_item.pk}': '3',
                f'return_{milk_mov_item.pk}': '0',
            },
        )
        self.assertEqual(over_ret2.status_code, 200)
        self.assertEqual(
            StockMovement.objects.filter(movement_type=StockMovement.MovementType.RETURN).count(),
            1,
        )

        # Cancelar a devolução estorna as 2 canetas
        self.client.post(reverse('inventory:movement_cancel', args=[ret_mov.pk]))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('6'),
        )

        # 5. Cancelar a saída do pedido reabre o pedido para PENDING e devolve saldos
        exit_mov = mat_req.movement
        self.client.post(reverse('inventory:movement_cancel', args=[exit_mov.pk]))
        mat_req.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PENDING)
        self.assertIsNone(mat_req.movement)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )

    def test_reports_tabs_filters_csv_export_and_permission(self):
        # Usuário sem permissão recebe 403
        no_perm_user = User.objects.create_user(username='sem_relatorio', password='SenhaForte123!')
        self.client.force_login(no_perm_user)
        self.assertEqual(self.client.get(reverse('inventory:reports')).status_code, 403)

        # Popula dados (Entrada com NF, Saída e Devolução)
        self.client.force_login(self.user)
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '10.00'}],
                invoice_number='NF-REL-1',
                freight='10.00',
                discount='0.00',
            ),
        )
        self.client.post(
            reverse('inventory:exit'),
            {
                'source_warehouse': self.wh_central.pk,
                'cost_center': self.cost_center.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '4',
            },
        )
        self.client.post(
            reverse('inventory:return'),
            {
                'cost_center': self.cost_center.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '1',
            },
        )

        # 1. Aba Posição de Estoque + CSV
        res_stock = self.client.get(reverse('inventory:reports'), {'report': 'stock'})
        self.assertEqual(res_stock.status_code, 200)
        self.assertEqual(res_stock.context['kpis']['total_value'], Decimal('77.00'))  # 7 * 11,00

        csv_stock = self.client.get(
            reverse('inventory:reports'), {'report': 'stock', 'export': 'csv'}
        )
        self.assertEqual(csv_stock['Content-Type'], 'text/csv; charset=utf-8')
        self.assertIn('Caneta Azul', csv_stock.content.decode('utf-8-sig'))

        # 2. Aba Movimentações + filtro por tipo + CSV
        res_mov = self.client.get(
            reverse('inventory:reports'), {'report': 'movements', 'type': 'EXIT'}
        )
        self.assertEqual(res_mov.status_code, 200)
        self.assertEqual(res_mov.context['kpis']['exit_total'], Decimal('44.00'))

        # 3. Aba Consumo por Setor (Saídas 44 - Devoluções 11 = Líquido 33)
        res_cc = self.client.get(reverse('inventory:reports'), {'report': 'cost_centers'})
        self.assertEqual(res_cc.status_code, 200)
        self.assertEqual(res_cc.context['kpis']['grand_net'], Decimal('33.00'))

        # 4. Aba Notas Fiscais
        res_inv = self.client.get(reverse('inventory:reports'), {'report': 'invoices'})
        self.assertEqual(res_inv.status_code, 200)
        self.assertEqual(res_inv.context['kpis']['total_sum'], Decimal('110.00'))
        self.assertContains(res_inv, 'NF-REL-1')

    def test_warehouse_to_warehouse_request_fulfillment_and_cancel(self):
        self.client.force_login(self.user)

        # Entrada inicial de 10 canetas no Almoxarifado Central
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '5.00'}],
                destination_warehouse=self.wh_central.pk,
            ),
        )

        # Bloqueia se destino == origem
        same_res = self.client.post(
            reverse('inventory:request_create'),
            {
                'request_type': MaterialRequest.RequestType.TRANSFER,
                'warehouse': self.wh_central.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-requested_quantity': '4',
            },
        )
        self.assertEqual(same_res.status_code, 200)
        self.assertIn('destination_warehouse', same_res.context['form'].errors)

        # Cria pedido entre almoxarifados: Filial pede 6 canetas ao Central
        req_res = self.client.post(
            reverse('inventory:request_create'),
            {
                'request_type': MaterialRequest.RequestType.TRANSFER,
                'warehouse': self.wh_central.pk,
                'destination_warehouse': self.wh_filial.pk,
                'notes': 'Reposição semanal da filial',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-requested_quantity': '6',
            },
        )
        mat_req = MaterialRequest.objects.get()
        self.assertRedirects(req_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        self.assertTrue(mat_req.is_transfer_request)
        self.assertIsNone(mat_req.cost_center)
        self.assertEqual(mat_req.destination_warehouse, self.wh_filial)

        # Fila de atendimento exibe o informativo "Entre Almoxarifados"
        queue_res = self.client.get(reverse('inventory:fulfillment_list'))
        self.assertContains(queue_res, 'Entre Almoxarifados')

        # Atende liberando 5 de 6 (Parcial) -> gera TRANSFER de Central para Filial
        pen_item = mat_req.items.get()
        fulfill_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {f'fulfilled_{pen_item.pk}': '5'},
        )
        self.assertRedirects(fulfill_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        mat_req.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PARTIALLY_FULFILLED)
        self.assertEqual(mat_req.movement.movement_type, StockMovement.MovementType.TRANSFER)
        self.assertEqual(mat_req.movement.source_warehouse, self.wh_central)
        self.assertEqual(mat_req.movement.destination_warehouse, self.wh_filial)

        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('5'),
        )
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_filial).quantity,
            Decimal('5'),
        )

        # Cancelar a transferência devolve saldos e reabre o pedido para Pendente
        self.client.post(reverse('inventory:movement_cancel', args=[mat_req.movement.pk]))
        mat_req.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PENDING)
        self.assertIsNone(mat_req.movement)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('10'),
        )
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_filial).quantity,
            Decimal('0'),
        )

    def test_multi_batch_split_fulfillment_fefo_and_return_per_batch(self):
        self.client.force_login(self.user)

        # Estoque com 3 L do Lote A (vence antes) e 2 L do Lote B (vence depois)
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [
                    {
                        'material': self.milk.pk,
                        'quantity': '3',
                        'unit_cost': '6.00',
                        'batch_number': 'LOTE-A',
                        'expiration_date': '2026-12-15',
                    },
                    {
                        'material': self.milk.pk,
                        'quantity': '2',
                        'unit_cost': '6.00',
                        'batch_number': 'LOTE-B',
                        'expiration_date': '2027-01-30',
                    },
                ]
            ),
        )
        bal_a = StockBalance.objects.get(material=self.milk, batch_number='LOTE-A')
        bal_b = StockBalance.objects.get(material=self.milk, batch_number='LOTE-B')

        # Pedido solicitando 5 L
        self.client.post(
            reverse('inventory:request_create'),
            {
                'request_type': MaterialRequest.RequestType.SECTOR,
                'cost_center': self.cost_center.pk,
                'warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.milk.pk,
                'items-0-requested_quantity': '5',
            },
        )
        mat_req = MaterialRequest.objects.get()
        req_item = mat_req.items.get()

        # GET verifica sugestão automática FEFO: 3 do Lote A e 2 do Lote B
        get_res = self.client.get(reverse('inventory:fulfillment_process', args=[mat_req.pk]))
        self.assertEqual(get_res.status_code, 200)
        balances_ctx = get_res.context['rows'][0]['balances']
        self.assertEqual(balances_ctx[0]['batch_number'], 'LOTE-A')
        self.assertEqual(balances_ctx[0]['alloc_val'], '3')
        self.assertEqual(balances_ctx[1]['batch_number'], 'LOTE-B')
        self.assertEqual(balances_ctx[1]['alloc_val'], '2')

        # POST liberando 3 do Lote A + 2 do Lote B = 5 (Atendido integralmente!)
        post_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {
                f'alloc_{req_item.pk}_{bal_a.pk}': '3',
                f'alloc_{req_item.pk}_{bal_b.pk}': '2',
            },
        )
        self.assertRedirects(post_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        mat_req.refresh_from_db()
        req_item.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.FULFILLED)
        self.assertEqual(req_item.fulfilled_quantity, Decimal('5'))
        self.assertEqual(mat_req.movement.items.count(), 2)
        self.assertEqual(mat_req.movement.total_cost, Decimal('30.00'))

        bal_a.refresh_from_db()
        bal_b.refresh_from_db()
        self.assertEqual(bal_a.quantity, Decimal('0'))
        self.assertEqual(bal_b.quantity, Decimal('0'))

        # Devolução de 1 L especificamente do Lote B
        mov_item_b = mat_req.movement.items.get(batch_number='LOTE-B')
        ret_res = self.client.post(
            reverse('inventory:return'),
            {
                'source_request_id': mat_req.pk,
                f'return_{mov_item_b.pk}': '1',
            },
        )
        self.assertRedirects(ret_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        bal_b.refresh_from_db()
        self.assertEqual(bal_b.quantity, Decimal('1'))

    def test_partial_request_can_be_fulfilled_again_up_to_remaining_quantity(self):
        self.client.force_login(self.user)

        # Entrada de 10 canetas
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '4.00'}]
            ),
        )

        # Pedido de 6 canetas
        self.client.post(
            reverse('inventory:request_create'),
            {
                'request_type': MaterialRequest.RequestType.SECTOR,
                'cost_center': self.cost_center.pk,
                'warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-requested_quantity': '6',
            },
        )
        mat_req = MaterialRequest.objects.get()
        req_item = mat_req.items.get()

        # 1º atendimento parcial: libera 4 de 6 -> PARTIALLY_FULFILLED
        self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {f'fulfilled_{req_item.pk}': '4'},
        )
        mat_req.refresh_from_db()
        req_item.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PARTIALLY_FULFILLED)
        self.assertEqual(req_item.fulfilled_quantity, Decimal('4'))
        self.assertEqual(req_item.remaining_quantity, Decimal('2'))

        # Aparece na fila de atendimento padrão com "Atender restante"
        queue_res = self.client.get(reverse('inventory:fulfillment_list'))
        self.assertContains(queue_res, 'Atender restante')

        # Tentativa de liberar 3 (quando só faltam 2) é bloqueada!
        over_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {f'fulfilled_{req_item.pk}': '3'},
        )
        self.assertEqual(over_res.status_code, 200)
        self.assertEqual(mat_req.fulfillment_movements.count(), 1)

        # 2º atendimento complementar: libera exatamente os 2 restantes -> FULFILLED
        ok_res = self.client.post(
            reverse('inventory:fulfillment_process', args=[mat_req.pk]),
            {f'fulfilled_{req_item.pk}': '2'},
        )
        self.assertRedirects(ok_res, reverse('inventory:request_detail', args=[mat_req.pk]))
        mat_req.refresh_from_db()
        req_item.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.FULFILLED)
        self.assertEqual(req_item.fulfilled_quantity, Decimal('6'))
        self.assertEqual(mat_req.fulfillment_movements.count(), 2)
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('4'),
        )

        # Cancelar a 2ª movimentação volta o pedido para PARTIALLY_FULFILLED (4 de 6)
        second_mov = mat_req.movement
        self.client.post(reverse('inventory:movement_cancel', args=[second_mov.pk]))
        mat_req.refresh_from_db()
        req_item.refresh_from_db()
        self.assertEqual(mat_req.status, MaterialRequest.Status.PARTIALLY_FULFILLED)
        self.assertEqual(req_item.fulfilled_quantity, Decimal('4'))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('6'),
        )

    def test_entry_with_unit_conversion_and_freight_proration(self):
        from apps.materials.models import MaterialUnitConversion

        self.client.force_login(self.user)
        unit_cx = UnitOfMeasure.objects.get(code='CX')

        # Cadastra embalagem: 1 CX = 20 UN (padrão na entrada)
        res_conv = self.client.post(
            reverse('materials:conversion_create', args=[self.pen.pk]),
            {
                'unit': unit_cx.pk,
                'conversion_factor': '20',
                'description': 'Caixa c/ 20',
                'is_default': True,
                'is_active': True,
            },
        )
        self.assertRedirects(res_conv, reverse('materials:detail', args=[self.pen.pk]))
        conv = MaterialUnitConversion.objects.get(material=self.pen, unit=unit_cx)
        self.assertTrue(conv.is_default)

        # Autocomplete retorna a conversão cadastrada
        api_res = self.client.get(reverse('materials:search_api'), {'id': self.pen.pk})
        api_data = api_res.json()['results'][0]
        self.assertEqual(len(api_data['conversions']), 1)
        self.assertEqual(api_data['conversions'][0]['factor'], '20')

        # Entrada de 10 CX a R$ 20,00 cada (= R$ 200,00) + R$ 20,00 frete = R$ 220,00 total
        # Convertido: 200 UN -> custo unitário base = 220 / 200 = R$ 1,1000 / UN
        payload = self._entry_payload(
            [
                {
                    'material': self.pen.pk,
                    'quantity': '10',
                    'unit_cost': '20.00',
                    'entry_unit': unit_cx.pk,
                    'conversion_factor': '20',
                }
            ],
            invoice_number='NF-CONV-01',
            freight='20.00',
        )
        res_entry = self.client.post(reverse('inventory:entry'), payload)
        mov = StockMovement.objects.get(document_number='NF-CONV-01')
        self.assertRedirects(res_entry, reverse('inventory:movement_detail', args=[mov.pk]))

        item = mov.items.get()
        self.assertEqual(item.quantity, Decimal('200.000'))
        self.assertEqual(item.unit_cost, Decimal('1.1000'))
        self.assertEqual(item.total_cost, Decimal('220.00'))
        self.assertEqual(item.entry_unit, unit_cx)
        self.assertEqual(item.entry_quantity, Decimal('10.000'))
        self.assertEqual(item.conversion_factor, Decimal('20.000'))
        self.assertEqual(item.entry_unit_cost, Decimal('20.0000'))
        self.assertTrue(item.has_unit_conversion)

        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('1.1000'))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('200.000'),
        )

        # Detalhe exibe tanto a quantidade convertida quanto a referência da NF
        detail_res = self.client.get(reverse('inventory:movement_detail', args=[mov.pk]))
        self.assertContains(detail_res, 'NF: 10 CX')

        # Cancelamento estorna os 200 UN corretamente
        self.client.post(reverse('inventory:movement_cancel', args=[mov.pk]))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('0.000'),
        )

    def test_exit_types_conditional_validation_and_linked_return_with_cmp(self):
        self.client.force_login(self.user)
        colab = User.objects.create_user(
            username='joao.colab',
            first_name='João',
            last_name='Silva',
            password='abcde!',
        )

        # Entrada inicial: 10 UN a R$ 10,00 (CMP = 10,00)
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '10', 'unit_cost': '10.00'}],
                invoice_number='NF-EXIT-TYPES',
            ),
        )

        # 1. Saída por Colaborador sem informar collaborator -> bloqueia
        res_bad_colab = self.client.post(
            reverse('inventory:exit'),
            {
                'exit_type': StockMovement.ExitType.COLLABORATOR,
                'source_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '2',
            },
        )
        self.assertEqual(res_bad_colab.status_code, 200)

        # 2. Saída por Doação (exige apenas empresa beneficiada, sem centro de custo)
        res_don = self.client.post(
            reverse('inventory:exit'),
            {
                'exit_type': StockMovement.ExitType.DONATION,
                'source_warehouse': self.wh_central.pk,
                'supplier': self.supplier.pk,
                'document_number': 'DOA-01',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '2',
            },
        )
        mov_don = StockMovement.objects.get(document_number='DOA-01')
        self.assertRedirects(res_don, reverse('inventory:movement_detail', args=[mov_don.pk]))
        self.assertEqual(mov_don.exit_type, StockMovement.ExitType.DONATION)
        self.assertIsNone(mov_don.cost_center)
        self.assertEqual(mov_don.supplier, self.supplier)
        self.assertFalse(mov_don.can_receive_return)

        # 3. Empréstimo para Colaborador com data prevista -> status inicial PENDING
        res_loan = self.client.post(
            reverse('inventory:exit'),
            {
                'exit_type': StockMovement.ExitType.LOAN,
                'source_warehouse': self.wh_central.pk,
                'collaborator': colab.pk,
                'expected_return_date': '2026-12-20',
                'document_number': 'EMP-01',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '4',
            },
        )
        mov_loan = StockMovement.objects.get(document_number='EMP-01')
        self.assertRedirects(res_loan, reverse('inventory:movement_detail', args=[mov_loan.pk]))
        self.assertEqual(mov_loan.return_status, 'PENDING')

        # Agora entra nova compra mais cara: 4 UN a R$ 20,00 -> saldo era 4@10 + 4@20 = 8 UN @ R$ 15,00
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '4', 'unit_cost': '20.00'}],
                invoice_number='NF-CMP-2',
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('15.0000'))

        # 4. Devolução parcial de 2 UN do empréstimo (custo original da saída = R$ 10,00):
        #    CMP esperado = (8 * 15 + 2 * 10) / 10 = 140 / 10 = R$ 14,0000
        loan_item = mov_loan.items.get()
        res_ret1 = self.client.post(
            reverse('inventory:exit_return', args=[mov_loan.pk]),
            {
                'destination_warehouse': self.wh_central.pk,
                f'return_{loan_item.pk}': '2',
            },
        )
        self.assertRedirects(res_ret1, reverse('inventory:movement_detail', args=[mov_loan.pk]))
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('14.0000'))
        self.assertEqual(mov_loan.return_status, 'PARTIAL')

        # 5. Tentar devolver 3 UN quando só faltam 2 -> bloqueia
        res_over = self.client.post(
            reverse('inventory:exit_return', args=[mov_loan.pk]),
            {
                'destination_warehouse': self.wh_central.pk,
                f'return_{loan_item.pk}': '3',
            },
        )
        self.assertEqual(res_over.status_code, 200)
        self.assertEqual(mov_loan.return_movements.count(), 1)

        # 6. Devolver os 2 UN restantes -> status RETURNED
        res_ret2 = self.client.post(
            reverse('inventory:exit_return', args=[mov_loan.pk]),
            {
                'destination_warehouse': self.wh_central.pk,
                f'return_{loan_item.pk}': '2',
            },
        )
        self.assertRedirects(res_ret2, reverse('inventory:movement_detail', args=[mov_loan.pk]))
        self.assertEqual(mov_loan.return_status, 'RETURNED')
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('12.000'),
        )

        # 7. Página dedicada de Empréstimos exibe contadores e filtra por situação
        loans_res = self.client.get(reverse('inventory:loan_list'), {'loan_status': 'RETURNED'})
        self.assertEqual(loans_res.status_code, 200)
        self.assertEqual(loans_res.context['returned_count'], 1)
        self.assertContains(loans_res, 'EMP-01')

        # Atalho ?exit_type=LOAN pré-seleciona Empréstimo no form de saída
        shortcut_res = self.client.get(reverse('inventory:exit'), {'exit_type': 'LOAN'})
        self.assertEqual(shortcut_res.status_code, 200)
        self.assertEqual(shortcut_res.context['form'].initial.get('exit_type'), 'LOAN')

    def test_entry_types_donation_and_loan_return_via_entry_with_cmp(self):
        self.client.force_login(self.user)

        # 1. Entrada por Doação sem NF e sem valor unitário (padrão 0,00 — sem divisão por zero)
        res_don = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.DONATION,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '5',
                'items-0-unit_cost': '',
            },
        )
        mov_don = StockMovement.objects.filter(
            movement_type=StockMovement.MovementType.ENTRY,
            entry_type=StockMovement.EntryType.DONATION,
        ).first()
        self.assertIsNotNone(mov_don)
        self.assertRedirects(res_don, reverse('inventory:movement_detail', args=[mov_don.pk]))
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('0.0000'))

        # Compra de 5 UN a R$ 20,00 -> CMP = (5*0 + 5*20) / 10 = R$ 10,00
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '5', 'unit_cost': '20.00'}],
                invoice_number='NF-LOAN-BASE',
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('10.0000'))

        # 2. Empréstimo de saída de 4 UN para empresa parceira (custo snapshot = R$ 10,00)
        self.client.post(
            reverse('inventory:exit'),
            {
                'exit_type': StockMovement.ExitType.LOAN,
                'source_warehouse': self.wh_central.pk,
                'supplier': self.supplier.pk,
                'document_number': 'EMP-PARC-01',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '4',
            },
        )
        loan_out = StockMovement.objects.get(document_number='EMP-PARC-01')
        self.assertEqual(loan_out.return_status, 'PENDING')

        # Endpoint JSON de empréstimo pendente retorna os 4 UN restantes e o custo original
        api_res = self.client.get(reverse('inventory:loan_detail_api', args=[loan_out.pk]))
        self.assertEqual(api_res.status_code, 200)
        api_data = api_res.json()
        self.assertEqual(api_data['supplier_id'], self.supplier.pk)
        self.assertEqual(len(api_data['items']), 1)
        self.assertEqual(api_data['items'][0]['remaining'], '4')
        self.assertEqual(api_data['items'][0]['original_unit_cost'], '10.0000')

        # Nova compra altera o CMP atual: 6@10 + 4@35 = 10 UN @ R$ 20,00
        self.client.post(
            reverse('inventory:entry'),
            self._entry_payload(
                [{'material': self.pen.pk, 'quantity': '4', 'unit_cost': '35.00'}],
                invoice_number='NF-CMP-UP',
            ),
        )
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('20.0000'))

        # 3. Devolução parcial via Entrada por Empréstimo (2 UN, custo vazio -> usa R$ 10,00 original)
        #    CMP esperado = (10*20 + 2*10) / 12 = 220 / 12 = R$ 18,3333
        res_in1 = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.LOAN,
                'source_movement': loan_out.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '2',
                'items-0-unit_cost': '',
            },
        )
        self.assertEqual(res_in1.status_code, 302)
        self.pen.refresh_from_db()
        self.assertEqual(self.pen.average_cost, Decimal('18.3333'))
        self.assertEqual(loan_out.return_status, 'PARTIAL')

        # 4. Bloqueia devolução via entrada acima do pendente (3 > 2)
        res_over = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.LOAN,
                'source_movement': loan_out.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '3',
                'items-0-unit_cost': '',
            },
        )
        self.assertEqual(res_over.status_code, 200)

        # 5. Devolve os 2 UN restantes via Entrada por Empréstimo -> RETURNED
        res_in2 = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.LOAN,
                'source_movement': loan_out.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-quantity': '2',
                'items-0-unit_cost': '',
            },
        )
        self.assertEqual(res_in2.status_code, 302)
        self.assertEqual(loan_out.return_status, 'RETURNED')

    def test_purchase_order_unregistered_item_quick_create_entry_and_print(self):
        from .models import PurchaseOrder

        self.client.force_login(self.user)

        # 1. Cria Pedido de Compra com 1 material cadastrado (5 UN) + 1 item não cadastrado (3 UN)
        res_po = self.client.post(
            reverse('inventory:purchase_order_create'),
            {
                'supplier': self.supplier.pk,
                'issue_date': '2026-12-05',
                'notes': 'Entregar no almoxarifado central.',
                'items-TOTAL_FORMS': '2',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-custom_description': '',
                'items-0-requested_quantity': '5',
                'items-1-material': '',
                'items-1-custom_description': 'Furadeira Bosch 650W',
                'items-1-requested_quantity': '3',
            },
        )
        po = PurchaseOrder.objects.get(supplier=self.supplier)
        self.assertRedirects(res_po, reverse('inventory:purchase_order_detail', args=[po.pk]))
        self.assertEqual(po.status, PurchaseOrder.Status.PENDING)
        self.assertEqual(po.items.count(), 2)

        po_item_reg = po.items.get(material=self.pen)
        po_item_new = po.items.get(material__isnull=True)
        self.assertTrue(po_item_new.is_unregistered)

        # 2. Página de impressão renderiza corretamente
        print_res = self.client.get(reverse('inventory:purchase_order_print', args=[po.pk]))
        self.assertEqual(print_res.status_code, 200)
        self.assertContains(print_res, f'PEDIDO DE COMPRA #{po.pk}')
        self.assertContains(print_res, 'Furadeira Bosch 650W')

        # 3. Endpoint JSON retorna os 2 itens pendentes
        api_res = self.client.get(reverse('inventory:purchase_order_detail_api', args=[po.pk]))
        self.assertEqual(api_res.status_code, 200)
        api_data = api_res.json()
        self.assertEqual(len(api_data['items']), 2)
        self.assertTrue(api_data['items'][1]['is_unregistered'])

        # 4. Cadastro rápido do item não cadastrado via modal/endpoint JSON
        link_res = self.client.post(
            reverse('inventory:purchase_order_item_link_api', args=[po_item_new.pk]),
            {
                'mode': 'create',
                'name': 'Furadeira Bosch 650W',
                'category_id': self.cat_office.pk,
                'unit_id': self.unit_un.pk,
                'sku': 'FER-650',
                'minimum_stock': '1',
            },
        )
        self.assertEqual(link_res.status_code, 200)
        po_item_new.refresh_from_db()
        self.assertFalse(po_item_new.is_unregistered)
        new_mat = po_item_new.material
        self.assertEqual(new_mat.sku, 'FER-650')

        # 5. Entrada parcial Por Pedido: recebe 3/5 da Caneta e 3/3 da Furadeira -> PARTIALLY_FULFILLED
        res_entry1 = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.BY_ORDER,
                'purchase_order': po.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'invoice_number': 'NF-PC-01',
                'issue_date': '2026-12-05',
                'received_date': '2026-12-05',
                'discount': '0.00',
                'freight': '0.00',
                'items-TOTAL_FORMS': '2',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-purchase_order_item': po_item_reg.pk,
                'items-0-quantity': '3',
                'items-0-unit_cost': '5.00',
                'items-1-material': new_mat.pk,
                'items-1-purchase_order_item': po_item_new.pk,
                'items-1-quantity': '3',
                'items-1-unit_cost': '300.00',
            },
        )
        mov1 = StockMovement.objects.get(document_number='NF-PC-01')
        self.assertRedirects(res_entry1, reverse('inventory:movement_detail', args=[mov1.pk]))
        po.refresh_from_db()
        po_item_reg.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.PARTIALLY_FULFILLED)
        self.assertEqual(po_item_reg.fulfilled_quantity, Decimal('3'))
        new_mat.refresh_from_db()
        self.assertEqual(new_mat.average_cost, Decimal('300.0000'))

        # 6. Tenta receber 4 UN da Caneta quando só faltam 2 -> bloqueia
        res_over = self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.BY_ORDER,
                'purchase_order': po.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'invoice_number': 'NF-PC-OVER',
                'issue_date': '2026-12-05',
                'received_date': '2026-12-05',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-purchase_order_item': po_item_reg.pk,
                'items-0-quantity': '4',
                'items-0-unit_cost': '5.00',
            },
        )
        self.assertEqual(res_over.status_code, 200)

        # 7. Recebe os 2 UN restantes da Caneta -> FULFILLED
        self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.BY_ORDER,
                'purchase_order': po.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'invoice_number': 'NF-PC-02',
                'issue_date': '2026-12-05',
                'received_date': '2026-12-05',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-purchase_order_item': po_item_reg.pk,
                'items-0-quantity': '2',
                'items-0-unit_cost': '5.00',
            },
        )
        po.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.FULFILLED)

        # 8. Cancelar a 2ª entrada reverte o Pedido de Compra para PARTIALLY_FULFILLED
        mov2 = StockMovement.objects.get(document_number='NF-PC-02')
        self.client.post(reverse('inventory:movement_cancel', args=[mov2.pk]))
        po.refresh_from_db()
        po_item_reg.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.PARTIALLY_FULFILLED)
        self.assertEqual(po_item_reg.fulfilled_quantity, Decimal('3'))

    def test_purchase_order_with_packaging_conversion_and_entry_sync(self):
        from apps.materials.models import MaterialUnitConversion

        from .models import PurchaseOrder

        self.client.force_login(self.user)
        unit_cx = UnitOfMeasure.objects.get(code='CX')
        MaterialUnitConversion.objects.create(
            material=self.pen,
            unit=unit_cx,
            conversion_factor=Decimal('50'),
            description='Caixa c/ 50',
            is_default=True,
            is_active=True,
        )

        # Pedido de Compra de 2 CX (fator 50 -> 100 UN base)
        self.client.post(
            reverse('inventory:purchase_order_create'),
            {
                'supplier': self.supplier.pk,
                'issue_date': '2026-12-05',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-requested_quantity': '2',
                'items-0-order_unit': unit_cx.pk,
                'items-0-conversion_factor': '50',
            },
        )
        po = PurchaseOrder.objects.latest('id')
        po_item = po.items.get()
        self.assertEqual(po_item.order_quantity, Decimal('2'))
        self.assertEqual(po_item.requested_quantity, Decimal('100'))
        self.assertEqual(po_item.order_unit, unit_cx)

        # Impressão mostra 2 CX (equiv. 100 UN)
        print_res = self.client.get(reverse('inventory:purchase_order_print', args=[po.pk]))
        self.assertContains(print_res, 'CX')
        self.assertContains(print_res, 'equiv. 100 UN')

        # API JSON sugere exatamente 2 CX (fator 50), e não 100 CX!
        api_res = self.client.get(reverse('inventory:purchase_order_detail_api', args=[po.pk]))
        item_json = api_res.json()['items'][0]
        self.assertEqual(item_json['suggested_quantity'], '2')
        self.assertEqual(item_json['suggested_unit_code'], 'CX')
        self.assertEqual(item_json['suggested_factor'], '50')

        # Entrada Por Pedido de 2 CX a R$ 50,00/CX -> 100 UN @ R$ 1,00/UN e pedido FULFILLED
        self.client.post(
            reverse('inventory:entry'),
            {
                'entry_type': StockMovement.EntryType.BY_ORDER,
                'purchase_order': po.pk,
                'supplier': self.supplier.pk,
                'destination_warehouse': self.wh_central.pk,
                'invoice_number': 'NF-CX-50',
                'issue_date': '2026-12-05',
                'received_date': '2026-12-05',
                'items-TOTAL_FORMS': '1',
                'items-INITIAL_FORMS': '0',
                'items-MIN_NUM_FORMS': '0',
                'items-MAX_NUM_FORMS': '1000',
                'items-0-material': self.pen.pk,
                'items-0-purchase_order_item': po_item.pk,
                'items-0-quantity': '2',
                'items-0-entry_unit': unit_cx.pk,
                'items-0-conversion_factor': '50',
                'items-0-unit_cost': '50.00',
            },
        )
        po.refresh_from_db()
        self.pen.refresh_from_db()
        self.assertEqual(po.status, PurchaseOrder.Status.FULFILLED)
        self.assertEqual(self.pen.average_cost, Decimal('1.0000'))
        self.assertEqual(
            StockBalance.objects.get(material=self.pen, warehouse=self.wh_central).quantity,
            Decimal('100.000'),
        )


class InventoryCountTests(TestCase):
    """Testes completos do módulo de Inventário (por almoxarifado, categoria, geral, bloqueios e ajustes)."""

    def setUp(self):
        from .services import register_entry

        self.user = User.objects.create_superuser(
            username='admin_inv',
            email='inv@exemplo.com',
            password='SenhaForte123!',
        )
        self.wh_a = Warehouse.objects.create(name='Almoxarifado A', code='ALM-A')
        self.wh_b = Warehouse.objects.create(name='Almoxarifado B', code='ALM-B')
        self.supplier = Supplier.objects.create(name='Fornecedor Inv')
        self.cost_center = CostCenter.objects.create(name='Setor Inv', code='INV')
        from datetime import time as dt_time

        from .models import CostCenterRequestWindow

        for day in range(7):
            CostCenterRequestWindow.objects.create(
                cost_center=self.cost_center,
                weekday=day,
                start_time=dt_time(0, 0),
                end_time=dt_time(23, 59),
            )
        self.unit_un = UnitOfMeasure.objects.get(code='UN')

        self.cat_office = Category.objects.create(name='Escritório')
        self.cat_clean = Category.objects.create(name='Limpeza')

        self.mat_pen = Material.objects.create(
            name='Caneta Azul',
            sku='PEN-INV',
            category=self.cat_office,
            unit=self.unit_un,
        )
        self.mat_soap = Material.objects.create(
            name='Sabonete Líquido',
            sku='SOAP-INV',
            category=self.cat_clean,
            unit=self.unit_un,
        )

        # Popula saldos iniciais via register_entry para ter CMP real
        register_entry(
            destination_warehouse=self.wh_a,
            supplier=self.supplier,
            user=self.user,
            items=[
                {'material': self.mat_pen, 'quantity': Decimal('10'), 'unit_cost': Decimal('2.00')},
                {'material': self.mat_soap, 'quantity': Decimal('5'), 'unit_cost': Decimal('10.00')},
            ],
        )
        register_entry(
            destination_warehouse=self.wh_b,
            supplier=self.supplier,
            user=self.user,
            items=[
                {'material': self.mat_pen, 'quantity': Decimal('4'), 'unit_cost': Decimal('2.00')},
            ],
        )

    def test_warehouse_inventory_locks_only_target_warehouse_and_adjusts_stock(self):
        from django.core.exceptions import ValidationError

        from .models import InventoryCount
        from .services import (
            add_inventory_count_item,
            cancel_movement,
            create_material_request,
            finalize_inventory_count,
            register_entry,
            register_exit,
            register_transfer,
            save_inventory_counts,
            start_inventory_count,
        )

        inv = start_inventory_count(
            scope=InventoryCount.Scope.WAREHOUSE,
            warehouse=self.wh_a,
            blind_count=True,
            user=self.user,
        )
        # Snapshot deve conter apenas os 2 itens do Almoxarifado A
        self.assertEqual(inv.items.count(), 2)

        # Entrada, saída, transferência e pedido envolvendo wh_a devem ser bloqueados
        with self.assertRaises(ValidationError):
            register_entry(
                destination_warehouse=self.wh_a,
                supplier=self.supplier,
                user=self.user,
                items=[{'material': self.mat_pen, 'quantity': Decimal('1'), 'unit_cost': Decimal('2.00')}],
            )
        with self.assertRaises(ValidationError):
            register_exit(
                source_warehouse=self.wh_a,
                cost_center=self.cost_center,
                user=self.user,
                items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
            )
        with self.assertRaises(ValidationError):
            register_transfer(
                source_warehouse=self.wh_b,
                destination_warehouse=self.wh_a,
                user=self.user,
                items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
            )
        with self.assertRaises(ValidationError):
            create_material_request(
                warehouse=self.wh_a,
                cost_center=self.cost_center,
                user=self.user,
                items=[{'material': self.mat_pen, 'requested_quantity': Decimal('1')}],
            )

        # Operação no Almoxarifado B (não está em inventário) deve funcionar normalmente!
        register_exit(
            source_warehouse=self.wh_b,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
        )

        # Banner de aviso deve aparecer na tela de entrada e na lista de almoxarifados
        self.client.force_login(self.user)
        entry_res = self.client.get(reverse('inventory:entry'))
        self.assertContains(entry_res, 'Almoxarifado A')
        self.assertContains(entry_res, 'Processo de Inventário em andamento')

        wh_res = self.client.get(reverse('warehouses:list'))
        self.assertContains(wh_res, 'Em Inventário')

        # Contagem cega: detail e print não devem exibir "Saldo Sistema" enquanto aberto
        det_res = self.client.get(reverse('inventory:inventory_detail', args=[inv.pk]))
        self.assertNotContains(det_res, 'Saldo Sistema')
        print_res = self.client.get(reverse('inventory:inventory_print', args=[inv.pk]))
        self.assertNotContains(print_res, 'Saldo Sistema')

        # Salvar contagem: Caneta (sistema 10 -> contado 12 = +2 sobra), Sabonete (sistema 5 -> contado 3 = -2 falta)
        item_pen = inv.items.get(material=self.mat_pen)
        item_soap = inv.items.get(material=self.mat_soap)
        save_inventory_counts(
            inventory=inv,
            counts_data={
                item_pen.pk: {'counted_quantity': Decimal('12'), 'notes': 'Sobra encontrada'},
                item_soap.pk: {'counted_quantity': Decimal('3'), 'notes': 'Avaria'},
            },
            user=self.user,
        )

        # Finaliza inventário
        inv, adj_movements = finalize_inventory_count(inventory=inv, user=self.user)
        self.assertEqual(inv.status, InventoryCount.Status.COMPLETED)
        self.assertEqual(len(adj_movements), 2)  # 1 de sobra + 1 de falta

        # Saldos ajustados corretamente
        self.assertEqual(
            StockBalance.objects.get(warehouse=self.wh_a, material=self.mat_pen).quantity,
            Decimal('12.000'),
        )
        self.assertEqual(
            StockBalance.objects.get(warehouse=self.wh_a, material=self.mat_soap).quantity,
            Decimal('3.000'),
        )

        # Movimentação de ajuste não pode ser cancelada diretamente
        with self.assertRaises(ValidationError):
            cancel_movement(movement=adj_movements[0], user=self.user)

        # Após finalizar, detalhe exibe Saldo Sistema e movimentações em wh_a estão desbloqueadas
        det_done = self.client.get(reverse('inventory:inventory_detail', args=[inv.pk]))
        self.assertContains(det_done, 'Saldo Sistema')
        register_exit(
            source_warehouse=self.wh_a,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
        )

    def test_category_inventory_locks_material_across_all_warehouses(self):
        from django.core.exceptions import ValidationError

        from .models import InventoryCount
        from .services import (
            cancel_inventory_count,
            create_purchase_order,
            register_exit,
            start_inventory_count,
        )

        inv = start_inventory_count(
            scope=InventoryCount.Scope.CATEGORY,
            category=self.cat_office,
            blind_count=False,
            user=self.user,
        )
        # Caneta está em wh_a e wh_b -> ambos devem aparecer no snapshot
        self.assertEqual(inv.items.count(), 2)

        # Bloqueia Caneta (Escritório) no Almoxarifado A e no Almoxarifado B
        for wh in (self.wh_a, self.wh_b):
            with self.assertRaises(ValidationError):
                register_exit(
                    source_warehouse=wh,
                    cost_center=self.cost_center,
                    user=self.user,
                    items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
                )

        # Bloqueia Pedido de Compra da categoria em inventário
        with self.assertRaises(ValidationError):
            create_purchase_order(
                supplier=self.supplier,
                user=self.user,
                items=[{'material': self.mat_pen, 'requested_quantity': Decimal('5')}],
            )

        # Sabonete (Limpeza) continua liberado!
        register_exit(
            source_warehouse=self.wh_a,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_soap, 'quantity': Decimal('1')}],
        )

        # Cancelar inventário libera bloqueios sem alterar saldos
        cancel_inventory_count(inventory=inv, user=self.user, reason='Teste cancelamento')
        register_exit(
            source_warehouse=self.wh_b,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
        )

    def test_general_inventory_locks_everything_and_prevents_overlap(self):
        from django.core.exceptions import ValidationError

        from .models import InventoryCount
        from .services import create_purchase_order, register_exit, start_inventory_count

        inv = start_inventory_count(
            scope=InventoryCount.Scope.GENERAL,
            blind_count=True,
            user=self.user,
        )
        self.assertEqual(inv.items.count(), 3)

        # Não permite abrir outro inventário simultâneo
        with self.assertRaises(ValidationError):
            start_inventory_count(
                scope=InventoryCount.Scope.WAREHOUSE,
                warehouse=self.wh_a,
                user=self.user,
            )

        # Bloqueia qualquer movimentação e qualquer pedido de compra
        with self.assertRaises(ValidationError):
            register_exit(
                source_warehouse=self.wh_b,
                cost_center=self.cost_center,
                user=self.user,
                items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
            )
        with self.assertRaises(ValidationError):
            create_purchase_order(
                supplier=self.supplier,
                user=self.user,
                items=[{'material': self.mat_soap, 'requested_quantity': Decimal('2')}],
            )

    def test_revert_completed_inventory_restores_balances_and_validates_stock(self):
        from django.core.exceptions import ValidationError

        from .models import InventoryCount
        from .services import (
            cancel_inventory_count,
            finalize_inventory_count,
            register_exit,
            save_inventory_counts,
            start_inventory_count,
        )

        # 1) Finaliza inventário com sobra (+2 Caneta: 10->12) e falta (-2 Sabonete: 5->3)
        inv = start_inventory_count(
            scope=InventoryCount.Scope.WAREHOUSE,
            warehouse=self.wh_a,
            blind_count=False,
            user=self.user,
        )
        item_pen = inv.items.get(material=self.mat_pen)
        item_soap = inv.items.get(material=self.mat_soap)
        save_inventory_counts(
            inventory=inv,
            counts_data={
                item_pen.pk: {'counted_quantity': Decimal('12'), 'notes': ''},
                item_soap.pk: {'counted_quantity': Decimal('3'), 'notes': ''},
            },
            user=self.user,
        )
        inv, adj_movs = finalize_inventory_count(inventory=inv, user=self.user)
        self.assertEqual(len(adj_movs), 2)

        # Reverte via POST na view de cancelamento
        self.client.force_login(self.user)
        res = self.client.post(
            reverse('inventory:inventory_cancel', args=[inv.pk]),
            {'reason': 'Contagem feita incorretamente'},
        )
        self.assertRedirects(res, reverse('inventory:inventory_detail', args=[inv.pk]))

        inv.refresh_from_db()
        self.assertEqual(inv.status, InventoryCount.Status.CANCELLED)
        self.assertEqual(inv.cancellation_reason, 'Contagem feita incorretamente')

        # Ambas movimentações de ajuste devem estar canceladas e saldos restaurados (10 e 5)
        for mov in adj_movs:
            mov.refresh_from_db()
            self.assertEqual(mov.status, StockMovement.Status.CANCELLED)

        self.assertEqual(
            StockBalance.objects.get(warehouse=self.wh_a, material=self.mat_pen).quantity,
            Decimal('10.000'),
        )
        self.assertEqual(
            StockBalance.objects.get(warehouse=self.wh_a, material=self.mat_soap).quantity,
            Decimal('5.000'),
        )

        # 2) Se após sobra (+5 -> 15) o usuário consumir 12 (sobrando 3 < 5), não permite reverter com saldo negativo
        inv2 = start_inventory_count(
            scope=InventoryCount.Scope.WAREHOUSE,
            warehouse=self.wh_a,
            blind_count=False,
            user=self.user,
        )
        save_inventory_counts(
            inventory=inv2,
            counts_data={
                inv2.items.get(material=self.mat_pen).pk: {'counted_quantity': Decimal('15'), 'notes': ''},
                inv2.items.get(material=self.mat_soap).pk: {'counted_quantity': Decimal('5'), 'notes': ''},
            },
            user=self.user,
        )
        inv2, _ = finalize_inventory_count(inventory=inv2, user=self.user)
        register_exit(
            source_warehouse=self.wh_a,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('12')}],
        )
        with self.assertRaises(ValidationError):
            cancel_inventory_count(inventory=inv2, user=self.user, reason='Tentativa sem saldo')
        inv2.refresh_from_db()
        self.assertEqual(inv2.status, InventoryCount.Status.COMPLETED)

    def test_balance_list_no_action_buttons_expiration_filter_and_column_sorting(self):
        from datetime import timedelta

        from django.utils import timezone

        from .services import register_entry

        cat_med = Category.objects.create(
            name='Medicamentos Teste', track_batch=True, track_expiration=True
        )
        mat_med = Material.objects.create(
            name='Dipirona', sku='DIP-1', category=cat_med, unit=self.unit_un
        )
        today = timezone.localdate()

        register_entry(
            destination_warehouse=self.wh_a,
            supplier=self.supplier,
            user=self.user,
            items=[
                {
                    'material': mat_med,
                    'quantity': Decimal('5'),
                    'unit_cost': Decimal('10.00'),
                    'batch_number': 'LOTE-B',
                    'expiration_date': today - timedelta(days=5),  # Vencido
                },
                {
                    'material': mat_med,
                    'quantity': Decimal('20'),
                    'unit_cost': Decimal('10.00'),
                    'batch_number': 'LOTE-A',
                    'expiration_date': today + timedelta(days=15),  # A vencer em 30d
                },
            ],
        )

        self.client.force_login(self.user)
        url = reverse('inventory:balance_list')

        # 1) Não deve exibir os botões de ação (+ Nova entrada, - Nova saída, Transferir estoque)
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, '+ Nova entrada')
        self.assertNotContains(res, '- Nova saída')
        self.assertNotContains(res, 'Transferir estoque')

        # 2) Filtro por validade: vencidos vs a vencer em 30 dias vs sem validade
        res_exp = self.client.get(url, {'expiration': 'expired'})
        self.assertEqual([b.batch_number for b in res_exp.context['balances']], ['LOTE-B'])

        res_30 = self.client.get(url, {'expiration': 'expiring_30'})
        self.assertEqual([b.batch_number for b in res_30.context['balances']], ['LOTE-A'])

        res_no_exp = self.client.get(url, {'expiration': 'no_expiration'})
        self.assertTrue(all(b.expiration_date is None for b in res_no_exp.context['balances']))

        # 3) Ordenação por coluna (lote asc/desc e valor total desc)
        res_batch_desc = self.client.get(url, {'category': cat_med.pk, 'sort': 'batch', 'dir': 'desc'})
        self.assertEqual(
            [b.batch_number for b in res_batch_desc.context['balances']],
            ['LOTE-B', 'LOTE-A'],
        )
        res_batch_asc = self.client.get(url, {'category': cat_med.pk, 'sort': 'batch', 'dir': 'asc'})
        self.assertEqual(
            [b.batch_number for b in res_batch_asc.context['balances']],
            ['LOTE-A', 'LOTE-B'],
        )
        res_val_desc = self.client.get(url, {'sort': 'total_value', 'dir': 'desc'})
        values = [b.estimated_value for b in res_val_desc.context['balances']]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_sortable_columns_across_all_list_pages(self):
        self.client.force_login(self.user)
        pages = [
            ('materials:list', 'name'),
            ('materials:category_list', 'name'),
            ('materials:unit_list', 'code'),
            ('suppliers:list', 'name'),
            ('warehouses:list', 'name'),
            ('inventory:costcenter_list', 'name'),
            ('inventory:balance_list', 'batch'),
            ('inventory:movement_list', 'date'),
            ('inventory:loan_list', 'expected_return'),
            ('inventory:request_list', 'date'),
            ('inventory:fulfillment_list', 'status'),
            ('inventory:purchase_order_list', 'supplier'),
            ('inventory:inventory_list', 'started_at'),
            ('pharmacy:group_list', 'name'),
            ('pharmacy:form_list', 'name'),
            ('pharmacy:medication_list', 'name'),
            ('safety:type_list', 'name'),
            ('safety:epi_list', 'material'),
            ('it_assets:type_list', 'name'),
            ('it_assets:item_list', 'material'),
            ('it_assets:asset_list', 'asset_tag'),
            ('accounts:group_list', 'name'),
            ('accounts:user_list', 'username'),
        ]
        for url_name, sort_col in pages:
            url = reverse(url_name)
            for direction in ('asc', 'desc'):
                res = self.client.get(url, {'sort': sort_col, 'dir': direction})
                self.assertEqual(
                    res.status_code,
                    200,
                    f'Erro ao ordenar {url_name} por {sort_col} ({direction})',
                )
                self.assertIn(sort_col, res.context['sort_urls'])
                self.assertEqual(res.context['current_sort'], sort_col)
                self.assertEqual(res.context['current_dir'], direction)
                if res.context.get('object_list'):
                    self.assertContains(res, 'sort-header-link')

    def test_print_views_for_request_entry_exit_and_transfer(self):
        from datetime import timedelta

        from django.utils import timezone

        from .services import (
            create_material_request,
            register_entry,
            register_exit,
            register_transfer,
        )

        # 1) Pedido Interno
        req = create_material_request(
            warehouse=self.wh_a,
            cost_center=self.cost_center,
            user=self.user,
            items=[{'material': self.mat_pen, 'requested_quantity': Decimal('3')}],
            notes='Urgente para sala 2',
        )

        # 2) Entrada (Doação)
        entry_mov = register_entry(
            destination_warehouse=self.wh_a,
            supplier=self.supplier,
            entry_type=StockMovement.EntryType.DONATION,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('5'), 'unit_cost': Decimal('0.00')}],
        )

        # 3) Saída (Empréstimo com previsão de devolução)
        loan_mov = register_exit(
            source_warehouse=self.wh_a,
            exit_type=StockMovement.ExitType.LOAN,
            collaborator=self.user,
            expected_return_date=timezone.localdate() + timedelta(days=7),
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('2')}],
        )

        # 4) Transferência
        transf_mov = register_transfer(
            source_warehouse=self.wh_a,
            destination_warehouse=self.wh_b,
            user=self.user,
            items=[{'material': self.mat_pen, 'quantity': Decimal('1')}],
        )

        self.client.force_login(self.user)

        res_req = self.client.get(reverse('inventory:request_print', args=[req.pk]))
        self.assertEqual(res_req.status_code, 200)
        self.assertContains(res_req, f'PEDIDO INTERNO #{req.pk}')
        self.assertContains(res_req, 'Urgente para sala 2')

        res_entry = self.client.get(reverse('inventory:movement_print', args=[entry_mov.pk]))
        self.assertEqual(res_entry.status_code, 200)
        self.assertContains(res_entry, f'COMPROVANTE DE ENTRADA DE MATERIAIS #{entry_mov.pk}')
        self.assertContains(res_entry, 'Doação')

        res_loan = self.client.get(reverse('inventory:movement_print', args=[loan_mov.pk]))
        self.assertEqual(res_loan.status_code, 200)
        self.assertContains(res_loan, f'COMPROVANTE DE SAÍDA DE MATERIAIS #{loan_mov.pk}')
        self.assertContains(res_loan, 'empréstimo')

        res_transf = self.client.get(reverse('inventory:movement_print', args=[transf_mov.pk]))
        self.assertEqual(res_transf.status_code, 200)
        self.assertContains(res_transf, f'COMPROVANTE DE TRANSFERÊNCIA DE MATERIAIS #{transf_mov.pk}')

        # Usuário sem permissão recebe 403
        no_perm_user = User.objects.create_user(username='sem_perm_print', password='SenhaForte123!')
        self.client.force_login(no_perm_user)
        self.assertEqual(
            self.client.get(reverse('inventory:request_print', args=[req.pk])).status_code, 403
        )
        self.assertEqual(
            self.client.get(reverse('inventory:movement_print', args=[entry_mov.pk])).status_code, 403
        )

    def test_cost_center_request_windows_and_block_toggle(self):
        from datetime import datetime, time as dt_time

        from django.core.exceptions import ValidationError
        from django.utils import timezone

        from .models import CostCenterRequestWindow
        from .services import create_material_request

        # 1) Setor recém-criado SEM horários não pode fazer pedidos
        cc_empty = CostCenter.objects.create(name='Setor Sem Horário', code='SH-01')
        with self.assertRaises(ValidationError):
            create_material_request(
                warehouse=self.wh_a,
                cost_center=cc_empty,
                user=self.user,
                items=[{'material': self.mat_pen, 'requested_quantity': Decimal('1')}],
            )

        # 2) Configura Segunda-feira: 07:00-12:00 e 14:00-18:00
        CostCenterRequestWindow.objects.create(
            cost_center=cc_empty,
            weekday=CostCenterRequestWindow.Weekday.MONDAY,
            start_time=dt_time(7, 0),
            end_time=dt_time(12, 0),
        )
        CostCenterRequestWindow.objects.create(
            cost_center=cc_empty,
            weekday=CostCenterRequestWindow.Weekday.MONDAY,
            start_time=dt_time(14, 0),
            end_time=dt_time(18, 0),
        )

        tz = timezone.get_current_timezone()
        # 2026-12-07 é Segunda-feira
        mon_09 = timezone.make_aware(datetime(2026, 12, 7, 9, 0), tz)
        mon_13 = timezone.make_aware(datetime(2026, 12, 7, 13, 0), tz)
        mon_16 = timezone.make_aware(datetime(2026, 12, 7, 16, 30), tz)
        tue_09 = timezone.make_aware(datetime(2026, 12, 8, 9, 0), tz)

        self.assertTrue(cc_empty.check_request_allowed(now=mon_09)[0])
        self.assertFalse(cc_empty.check_request_allowed(now=mon_13)[0])
        self.assertTrue(cc_empty.check_request_allowed(now=mon_16)[0])
        self.assertFalse(cc_empty.check_request_allowed(now=tue_09)[0])

        # 3) Bloquear pedidos via toggle rápido impede mesmo dentro do horário!
        self.client.force_login(self.user)
        toggle_url = reverse('inventory:costcenter_toggle_requests', args=[cc_empty.pk])
        res = self.client.post(toggle_url)
        self.assertRedirects(res, reverse('inventory:costcenter_list'))
        cc_empty.refresh_from_db()
        self.assertFalse(cc_empty.allow_requests)
        self.assertFalse(cc_empty.check_request_allowed(now=mon_09)[0])

        # Liberar novamente
        self.client.post(toggle_url)
        cc_empty.refresh_from_db()
        self.assertTrue(cc_empty.allow_requests)
        self.assertTrue(cc_empty.check_request_allowed(now=mon_09)[0])

        # 4) Cadastro de setor com janelas via formulário HTTP
        create_res = self.client.post(
            reverse('inventory:costcenter_create'),
            {
                'name': 'Enfermaria Central',
                'code': 'ENF',
                'responsible': 'Ana',
                'description': '',
                'allow_requests': 'on',
                'is_active': 'on',
                'windows-TOTAL_FORMS': '2',
                'windows-INITIAL_FORMS': '0',
                'windows-MIN_NUM_FORMS': '0',
                'windows-MAX_NUM_FORMS': '1000',
                'windows-0-weekday': '0',
                'windows-0-start_time': '07:00',
                'windows-0-end_time': '12:00',
                'windows-1-weekday': '0',
                'windows-1-start_time': '14:00',
                'windows-1-end_time': '18:00',
            },
        )
        self.assertRedirects(create_res, reverse('inventory:costcenter_list'))
        cc_enf = CostCenter.objects.get(code='ENF')
        self.assertEqual(cc_enf.request_windows.count(), 2)
        self.assertIn('Segunda-feira (07:00 às 12:00, 14:00 às 18:00)', cc_enf.get_request_schedule_summary())
