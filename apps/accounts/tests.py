from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.materials.models import Category, Material

User = get_user_model()


class AccountsAndPagePermissionsTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin',
            email='admin@exemplo.com',
            password='SenhaForte123!',
        )

    def test_group_and_user_crud_with_group_assignment(self):
        self.client.force_login(self.admin)

        perm_page = Permission.objects.get(
            content_type__app_label='core', codename='access_materiais_page'
        )
        perm_add = Permission.objects.get(
            content_type__app_label='materials', codename='add_material'
        )

        # Cria grupo com permissão de página e permissão de criação
        res_grp = self.client.post(
            reverse('accounts:group_create'),
            {
                'name': 'Gestor de Materiais',
                'permissions': [perm_page.pk, perm_add.pk],
            },
        )
        self.assertRedirects(res_grp, reverse('accounts:group_list'))
        group = Group.objects.get(name='Gestor de Materiais')
        self.assertEqual(group.permissions.count(), 2)

        # Cria usuário atribuindo o grupo
        res_user = self.client.post(
            reverse('accounts:user_create'),
            {
                'username': 'maria.gestora',
                'first_name': 'Maria',
                'last_name': 'Silva',
                'email': 'maria@exemplo.com',
                'password1': 'SenhaSegura@2026',
                'password2': 'SenhaSegura@2026',
                'is_active': True,
                'groups': [group.pk],
            },
        )
        self.assertRedirects(res_user, reverse('accounts:user_list'))
        maria = User.objects.get(username='maria.gestora')
        self.assertIn(group, maria.groups.all())
        self.assertTrue(maria.has_perm('core.access_materiais_page'))
        self.assertTrue(maria.has_perm('materials.add_material'))
        self.assertFalse(maria.has_perm('materials.delete_material'))

        # Admin não pode excluir a si mesmo
        self.client.post(reverse('accounts:user_delete', args=[self.admin.pk]))
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_decoupled_page_permission_vs_data_usage_and_403(self):
        cat = Category.objects.create(name='Escritório')
        Material.objects.create(name='Papel A4', category=cat)

        # Usuário comum sem permissão de página de materiais (ex.: futuro Solicitante)
        solicitante = User.objects.create_user(
            username='solicitante',
            password='SenhaForte123!',
        )
        self.client.force_login(solicitante)

        # 1. Acesso à página administrativa de Materiais retorna 403 com template 403.html
        res_page = self.client.get(reverse('materials:list'))
        self.assertEqual(res_page.status_code, 403)
        self.assertContains(res_page, 'Acesso negado', status_code=403)

        # 2. Navbar no Dashboard esconde o link de Materiais
        res_dash = self.client.get(reverse('core:dashboard'))
        self.assertEqual(res_dash.status_code, 200)
        self.assertNotContains(res_dash, reverse('materials:list'))

        # 3. Concedendo access_pedidos_page (sem access_materiais_page), o endpoint de dados
        #    (/materiais/buscar/) fica acessível para formulários de pedido, mantendo /materiais/ em 403!
        perm_pedidos = Permission.objects.get(
            content_type__app_label='core', codename='access_pedidos_page'
        )
        solicitante.user_permissions.add(perm_pedidos)
        res_api = self.client.get(reverse('materials:search_api'), {'q': 'Papel'})
        self.assertEqual(res_api.status_code, 200)
        self.assertEqual(len(res_api.json()['results']), 1)
        self.assertEqual(self.client.get(reverse('materials:list')).status_code, 403)

        # 4. Concedendo APENAS access_materiais_page (sem add_material):
        #    pode ver /materiais/ e vê o link na navbar, mas recebe 403 em /materiais/novo/
        group_consulta = Group.objects.create(name='Consulta Materiais')
        perm_page = Permission.objects.get(
            content_type__app_label='core', codename='access_materiais_page'
        )
        group_consulta.permissions.add(perm_page)
        solicitante.groups.add(group_consulta)

        # Recarrega sessão/cache de permissões
        self.client.force_login(User.objects.get(pk=solicitante.pk))

        res_list_ok = self.client.get(reverse('materials:list'))
        self.assertEqual(res_list_ok.status_code, 200)
        self.assertContains(res_list_ok, reverse('materials:list'))

        res_create_403 = self.client.get(reverse('materials:create'))
        self.assertEqual(res_create_403.status_code, 403)

    def test_password_policy_min_6_and_special_char(self):
        # Inválidas: menor que 6, sem especial, ou apenas especiais
        for invalid in ['abc1!', 'abcdef', '123456', '@@@@@@']:
            with self.subTest(password=invalid):
                with self.assertRaises(ValidationError):
                    validate_password(invalid)

        # Válidas: somente letras + especial, somente números + especial, ou mista + especial
        for valid in ['abcde!', '12345@', 'abc12#']:
            with self.subTest(password=valid):
                validate_password(valid)

    def test_separate_stock_operation_page_permissions(self):
        operador = User.objects.create_user(
            username='op_entrada',
            password='abcde!',
        )
        perm_entry = Permission.objects.get(
            content_type__app_label='core', codename='access_entrada_materiais_page'
        )
        perm_add_mov = Permission.objects.get(
            content_type__app_label='inventory', codename='add_stockmovement'
        )
        operador.user_permissions.add(perm_entry, perm_add_mov)
        self.client.force_login(operador)

        # Pode acessar Entrada e vê o link na navbar
        res_entry = self.client.get(reverse('inventory:entry'))
        self.assertEqual(res_entry.status_code, 200)
        self.assertContains(res_entry, 'Entrada de Materiais')
        self.assertNotContains(res_entry, 'Saída de Materiais')
        self.assertNotContains(res_entry, 'Transferência de Materiais')

        # Sem permissão nas páginas de Saída, Transferência e Movimentações
        self.assertEqual(self.client.get(reverse('inventory:exit')).status_code, 403)
        self.assertEqual(self.client.get(reverse('inventory:transfer')).status_code, 403)
        self.assertEqual(self.client.get(reverse('inventory:movement_list')).status_code, 403)

        # Na página de Movimentações (como admin), não há botões de lançamento
        self.client.force_login(self.admin)
        res_mov = self.client.get(reverse('inventory:movement_list'))
        self.assertEqual(res_mov.status_code, 200)
        self.assertNotContains(res_mov, '+ Nova entrada')
        self.assertNotContains(res_mov, '- Nova saída')
        self.assertNotContains(res_mov, 'Nova transferência')

    def test_action_buttons_hidden_without_crud_permissions(self):
        cat = Category.objects.create(name='Geral')
        mat = Material.objects.create(name='Grampeador', category=cat)

        editor = User.objects.create_user(
            username='editor_materiais',
            password='abcde!',
        )
        perm_page = Permission.objects.get(
            content_type__app_label='core', codename='access_materiais_page'
        )
        perm_change = Permission.objects.get(
            content_type__app_label='materials', codename='change_material'
        )
        editor.user_permissions.add(perm_page, perm_change)
        self.client.force_login(editor)

        # Listagem: vê Editar, não vê Novo material nem Excluir
        res_list = self.client.get(reverse('materials:list'))
        self.assertEqual(res_list.status_code, 200)
        self.assertContains(res_list, reverse('materials:update', args=[mat.pk]))
        self.assertNotContains(res_list, reverse('materials:create'))
        self.assertNotContains(res_list, reverse('materials:delete', args=[mat.pk]))

        # Detalhe: vê Editar, não vê Excluir
        res_detail = self.client.get(reverse('materials:detail', args=[mat.pk]))
        self.assertEqual(res_detail.status_code, 200)
        self.assertContains(res_detail, reverse('materials:update', args=[mat.pk]))
        self.assertNotContains(res_detail, reverse('materials:delete', args=[mat.pk]))


class UserAccessScheduleTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_sched',
            email='admin_sched@exemplo.com',
            password='SenhaForte123!',
        )
        self.operator = User.objects.create_user(
            username='operador_sched',
            email='op@exemplo.com',
            password='SenhaForte123!',
        )

    def test_calendar_schedule_overnight_login_middleware_and_batch_api(self):
        import json
        from datetime import date, datetime, time as dt_time
        from unittest.mock import patch

        from django.utils import timezone

        from .models import UserAccessSchedule, check_user_access_allowed

        # 1) Opção A: usuário sem escala cadastrada tem acesso livre
        self.assertTrue(check_user_access_allowed(self.operator)[0])
        login_ok = self.client.post(
            reverse('login'),
            {'username': 'operador_sched', 'password': 'SenhaForte123!'},
        )
        self.assertRedirects(login_ok, reverse('core:dashboard'))
        self.client.logout()

        # 2) Aplica escala via API do calendário:
        #    Dia 2026-12-07: 07:00-12:00 e 14:00-18:00
        #    Dia 2026-12-08: plantão noturno 19:00-07:00 (vira a meia-noite até dia 09 às 07:00)
        self.client.force_login(self.admin)
        cal_url = reverse('accounts:user_schedule', args=[self.operator.pk])
        res_get = self.client.get(cal_url, {'year': 2026, 'month': 12})
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'Dezembro de 2026')

        res_apply1 = self.client.post(
            cal_url,
            data=json.dumps(
                {
                    'action': 'apply',
                    'year': 2026,
                    'month': 12,
                    'dates': ['2026-12-07'],
                    'slots': [
                        {'start_time': '07:00', 'end_time': '12:00', 'notes': 'Manhã'},
                        {'start_time': '14:00', 'end_time': '18:00', 'notes': 'Tarde'},
                    ],
                    'replace': True,
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(res_apply1.status_code, 200)
        self.assertEqual(res_apply1.json()['total_schedules'], 2)

        res_apply2 = self.client.post(
            cal_url,
            data=json.dumps(
                {
                    'action': 'apply',
                    'year': 2026,
                    'month': 12,
                    'dates': ['2026-12-08'],
                    'slots': [{'start_time': '19:00', 'end_time': '07:00', 'notes': 'Noturno'}],
                    'replace': True,
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(res_apply2.status_code, 200)
        self.assertEqual(res_apply2.json()['total_schedules'], 3)
        self.client.logout()

        tz = timezone.get_current_timezone()
        d07_09 = timezone.make_aware(datetime(2026, 12, 7, 9, 0), tz)
        d07_13 = timezone.make_aware(datetime(2026, 12, 7, 13, 0), tz)
        d08_22 = timezone.make_aware(datetime(2026, 12, 8, 22, 0), tz)
        d09_03 = timezone.make_aware(datetime(2026, 12, 9, 3, 0), tz)  # madrugada do plantão de 08!
        d09_08 = timezone.make_aware(datetime(2026, 12, 9, 8, 0), tz)  # já encerrou às 07:00

        self.assertTrue(check_user_access_allowed(self.operator, now=d07_09)[0])
        self.assertFalse(check_user_access_allowed(self.operator, now=d07_13)[0])
        self.assertTrue(check_user_access_allowed(self.operator, now=d08_22)[0])
        self.assertTrue(check_user_access_allowed(self.operator, now=d09_03)[0])
        self.assertFalse(check_user_access_allowed(self.operator, now=d09_08)[0])

        # 3) Login fora do horário é bloqueado
        with patch('apps.accounts.models.timezone.localtime', return_value=d07_13):
            res_blocked = self.client.post(
                reverse('login'),
                {'username': 'operador_sched', 'password': 'SenhaForte123!'},
            )
            self.assertEqual(res_blocked.status_code, 200)
            self.assertContains(res_blocked, 'Acesso bloqueado fora do horário')

        # 4) Sessão ativa fora do horário é encerrada pelo middleware
        self.client.force_login(self.operator)
        with patch('apps.accounts.models.timezone.localtime', return_value=d09_08):
            res_mid = self.client.get(reverse('core:dashboard'))
            self.assertRedirects(res_mid, reverse('login'))

        # 5) Superusuário nunca fica bloqueado
        UserAccessSchedule.objects.create(
            user=self.admin,
            date=date(2026, 12, 7),
            start_time=dt_time(7, 0),
            end_time=dt_time(8, 0),
        )
        self.assertTrue(check_user_access_allowed(self.admin, now=d09_08)[0])

    def test_cpf_validation_and_csv_import_export_schedules(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        from .models import UserAccessSchedule, UserProfile, is_valid_cpf

        # 1) Validação de CPF (52998224725 é CPF matematicamente válido)
        self.assertTrue(is_valid_cpf('529.982.247-25'))
        self.assertFalse(is_valid_cpf('111.111.111-11'))
        self.assertFalse(is_valid_cpf('529.982.247-00'))

        # 2) Salva CPF no usuário via tela de edição
        self.client.force_login(self.admin)
        upd = self.client.post(
            reverse('accounts:user_update', args=[self.operator.pk]),
            {
                'username': 'operador_sched',
                'first_name': 'João',
                'last_name': 'Silva',
                'email': 'op@exemplo.com',
                'cpf': '529.982.247-25',
                'is_active': 'on',
            },
        )
        self.assertRedirects(upd, reverse('accounts:user_list'))
        profile = UserProfile.objects.get(user=self.operator)
        self.assertEqual(profile.cpf, '52998224725')
        self.assertEqual(profile.formatted_cpf, '529.982.247-25')

        # Busca na lista de usuários por CPF
        res_search = self.client.get(reverse('accounts:user_list'), {'q': '529.982'})
        self.assertContains(res_search, 'operador_sched')
        self.assertContains(res_search, '529.982.247-25')

        # 3) Importação CSV em lote (com CPF com e sem máscara, data BR e ISO, turno noturno + 1 linha inválida)
        csv_content = (
            'cpf;data;hora_inicio;hora_fim;observacao\n'
            '529.982.247-25;07/12/2026;07:00;12:00;Manhã\n'
            '52998224725;2026-12-07;14:00;18:00;Tarde\n'
            '529.982.247-25;08/12/2026;19:00;07:00;Noturno\n'
            '999.999.999-99;08/12/2026;08:00;17:00;Inexistente\n'
        ).encode('utf-8')
        uploaded = SimpleUploadedFile('escala.csv', csv_content, content_type='text/csv')

        imp_res = self.client.post(
            reverse('accounts:schedule_import'),
            {'file': uploaded, 'replace_existing': 'on'},
        )
        self.assertEqual(imp_res.status_code, 200)
        self.assertEqual(imp_res.context['report']['imported_count'], 3)
        self.assertEqual(imp_res.context['report']['users_count'], 1)
        self.assertEqual(len(imp_res.context['report']['errors']), 1)
        self.assertEqual(UserAccessSchedule.objects.filter(user=self.operator).count(), 3)

        # 4) Exportação CSV contém CPF formatado, datas e turnos
        exp_res = self.client.get(
            reverse('accounts:schedule_export'),
            {'user': self.operator.pk, 'year': 2026, 'month': 12},
        )
        self.assertEqual(exp_res.status_code, 200)
        body = exp_res.content.decode('utf-8-sig')
        self.assertIn('529.982.247-25', body)
        self.assertIn('07/12/2026;07:00;12:00;Manhã', body)
        self.assertIn('08/12/2026;19:00;07:00;Noturno', body)

        # 5) Download do modelo CSV
        tpl_res = self.client.get(reverse('accounts:schedule_template_csv'))
        self.assertEqual(tpl_res.status_code, 200)
        self.assertIn('cpf;data;hora_inicio;hora_fim;observacao', tpl_res.content.decode('utf-8-sig'))

    def test_get_api_endpoints_enforce_permissions_and_login_rate_limit(self):
        from django.core.cache import cache

        cache.clear()
        self.client.force_login(self.operator)

        # Usuário sem permissões de módulo recebe 403 nos 3 endpoints GET JSON
        self.assertEqual(self.client.get(reverse('materials:search_api')).status_code, 403)
        self.assertEqual(self.client.get(reverse('inventory:loan_detail_api', args=[1])).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('inventory:purchase_order_detail_api', args=[1])).status_code,
            403,
        )
        self.client.logout()

        # 5 tentativas de login com senha incorreta disparam bloqueio na 6ª tentativa
        for _ in range(5):
            r = self.client.post(
                reverse('login'),
                {'username': 'operador_sched', 'password': 'SenhaErrada!'},
            )
            self.assertEqual(r.status_code, 200)

        blocked = self.client.post(
            reverse('login'),
            {'username': 'operador_sched', 'password': 'SenhaForte123!'},
        )
        self.assertEqual(blocked.status_code, 200)
        self.assertContains(blocked, 'Muitas tentativas de login incorretas')
        cache.clear()
