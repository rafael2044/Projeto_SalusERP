from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from apps.materials.models import Category, Material, UnitOfMeasure

from .apps import PHARMACOLOGICAL_PROFILE_CODE
from .models import Medication, PharmaceuticalForm, PharmacologicalGroup

User = get_user_model()


class PharmacyExtraProfileTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_farmacia',
            email='farmacia@exemplo.com',
            password='abcde!',
        )
        self.unit_cx = UnitOfMeasure.objects.get(code='CX')
        self.cat_med = Category.objects.create(
            name='Medicamentos',
            track_batch=True,
            track_expiration=True,
            extra_profile=PHARMACOLOGICAL_PROFILE_CODE,
        )
        self.cat_normal = Category.objects.create(
            name='Escritório',
            track_batch=False,
            track_expiration=False,
        )

    def test_groups_and_forms_crud_with_protected_delete(self):
        self.client.force_login(self.admin)

        res_g = self.client.post(
            reverse('pharmacy:group_create'),
            {'name': 'Analgésicos', 'description': 'Alívio da dor', 'is_active': True},
        )
        self.assertRedirects(res_g, reverse('pharmacy:group_list'))
        group = PharmacologicalGroup.objects.get(name='Analgésicos')

        res_f = self.client.post(
            reverse('pharmacy:form_create'),
            {'name': 'Comprimido', 'description': 'Uso oral', 'is_active': True},
        )
        self.assertRedirects(res_f, reverse('pharmacy:form_list'))
        pform = PharmaceuticalForm.objects.get(name='Comprimido')

        mat = Material.objects.create(name='Dipirona 500mg', category=self.cat_med, unit=self.unit_cx)
        med = Medication.objects.create(
            material=mat,
            name='Dipirona Sódica',
            pharmacological_group=group,
            pharmaceutical_form=pform,
        )

        # Exclusão bloqueada enquanto houver medicamento vinculado
        self.client.post(reverse('pharmacy:group_delete', args=[group.pk]))
        self.client.post(reverse('pharmacy:form_delete', args=[pform.pk]))
        self.assertTrue(PharmacologicalGroup.objects.filter(pk=group.pk).exists())
        self.assertTrue(PharmaceuticalForm.objects.filter(pk=pform.pk).exists())

        # Após excluir o perfil de medicamento, o material continua existindo e os cadastros auxiliares podem ser excluídos
        del_med = self.client.post(reverse('pharmacy:medication_delete', args=[med.pk]))
        self.assertRedirects(del_med, reverse('pharmacy:medication_list'))
        self.assertTrue(Material.objects.filter(pk=mat.pk).exists())

        self.client.post(reverse('pharmacy:group_delete', args=[group.pk]))
        self.client.post(reverse('pharmacy:form_delete', args=[pform.pk]))
        self.assertFalse(PharmacologicalGroup.objects.filter(pk=group.pk).exists())
        self.assertFalse(PharmaceuticalForm.objects.filter(pk=pform.pk).exists())

    def test_creating_pharmacological_material_redirects_to_medication_form(self):
        self.client.force_login(self.admin)
        group = PharmacologicalGroup.objects.create(name='Antibióticos')
        pform = PharmaceuticalForm.objects.create(name='Cápsula')

        # 1. Cadastra Material na categoria com extra_profile=PHARMACOLOGICAL
        res_mat = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Amoxicilina 500mg',
                'sku': 'MED-AMOX',
                'category': self.cat_med.pk,
                'unit': self.unit_cx.pk,
                'minimum_stock': '10',
                'is_active': True,
            },
        )
        mat = Material.objects.get(sku='MED-AMOX')
        expected_url = reverse('pharmacy:medication_by_material', args=[mat.pk])
        self.assertRedirects(res_mat, expected_url)

        # 2. Preenche o cadastro complementar completo do Medicamento
        res_med = self.client.post(
            expected_url,
            {
                'name': 'Amoxicilina Tri-hidratada 500mg',
                'manufacturer': 'EMS',
                'pharmacological_group': group.pk,
                'pharmaceutical_form': pform.pk,
                'presentation': 'Caixa com 21 cápsulas',
                'concentration': '500mg',
                'presentation_type': 'Blíster',
                'potency': '500mg/cápsula',
                'composition': 'Amoxicilina tri-hidratada 573,94mg',
                'description': 'Antibiótico de amplo espectro',
                'storage_conditions': 'Temperatura ambiente (15°C a 30°C)',
            },
        )
        med = Medication.objects.get(material=mat)
        self.assertRedirects(res_med, reverse('pharmacy:medication_detail', args=[med.pk]))
        self.assertEqual(med.manufacturer, 'EMS')
        self.assertEqual(med.updated_by, self.admin)

        # 3. Detalhe do material mostra o perfil complementar preenchido
        detail_mat = self.client.get(reverse('materials:detail', args=[mat.pk]))
        self.assertContains(detail_mat, 'Cadastro preenchido')
        self.assertContains(detail_mat, 'Amoxicilina Tri-hidratada 500mg')

    def test_warehouse_user_without_pharmacy_perm_creates_pending_material(self):
        almoxarife = User.objects.create_user(username='almoxarife', password='abcde!')
        perms = Permission.objects.filter(
            codename__in=['access_materiais_page', 'add_material']
        )
        almoxarife.user_permissions.add(*perms)
        self.client.force_login(almoxarife)

        res = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Paracetamol 750mg',
                'sku': 'MED-PARA',
                'category': self.cat_med.pk,
                'unit': self.unit_cx.pk,
                'minimum_stock': '5',
                'is_active': True,
            },
        )
        mat = Material.objects.get(sku='MED-PARA')
        self.assertRedirects(res, reverse('materials:detail', args=[mat.pk]))

        # Detalhe exibe pendente e sem link de edição para quem não tem permissão de farmácia
        detail = self.client.get(reverse('materials:detail', args=[mat.pk]))
        self.assertContains(detail, 'Pendente de preenchimento')
        self.assertNotContains(detail, reverse('pharmacy:medication_by_material', args=[mat.pk]))

        # Na tela de Medicamentos (como admin/farmacêutico), o material aparece como pendente
        self.client.force_login(self.admin)
        med_list = self.client.get(reverse('pharmacy:medication_list'))
        self.assertContains(med_list, 'Paracetamol 750mg')
        self.assertContains(med_list, reverse('pharmacy:medication_by_material', args=[mat.pk]))
