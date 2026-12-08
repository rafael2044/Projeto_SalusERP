from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from apps.materials.models import Category, Material, UnitOfMeasure

from .apps import EPI_PROFILE_CODE
from .models import EpiProfile, EpiType

User = get_user_model()


class SafetyEpiTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_epi',
            email='epi@exemplo.com',
            password='abcde!',
        )
        self.unit_un = UnitOfMeasure.objects.get(code='UN')
        self.cat_epi = Category.objects.create(
            name='EPIs',
            extra_profile=EPI_PROFILE_CODE,
        )

    def test_epi_type_and_profile_redirect_flow(self):
        self.client.force_login(self.admin)

        res_type = self.client.post(
            reverse('safety:type_create'),
            {'name': 'Proteção Ocular', 'description': 'Óculos e viseiras', 'is_active': True},
        )
        self.assertRedirects(res_type, reverse('safety:type_list'))
        epi_type = EpiType.objects.get(name='Proteção Ocular')

        # Criar Material na categoria EPI redireciona para o cadastro complementar de EPI
        res_mat = self.client.post(
            reverse('materials:create'),
            {
                'name': 'Óculos de Proteção Incolor',
                'sku': 'EPI-001',
                'category': self.cat_epi.pk,
                'unit': self.unit_un.pk,
                'minimum_stock': '5',
                'is_active': True,
            },
        )
        mat = Material.objects.get(sku='EPI-001')
        expected_url = reverse('safety:epi_by_material', args=[mat.pk])
        self.assertRedirects(res_mat, expected_url)

        expired_date = date.today() - timedelta(days=5)
        res_epi = self.client.post(
            expected_url,
            {
                'ca_number': '12345',
                'ca_expiration_date': expired_date.isoformat(),
                'epi_type': epi_type.pk,
                'manufacturer': '3M',
                'size': 'Único',
                'risk_type': 'Impacto de partículas',
                'shelf_life_days': '180',
                'is_reusable': True,
                'usage_instructions': 'Higienizar com água e sabão neutro.',
            },
        )
        epi = EpiProfile.objects.get(material=mat)
        self.assertRedirects(res_epi, reverse('safety:epi_detail', args=[epi.pk]))
        self.assertTrue(epi.is_ca_expired)

        # Filtro de CA vencido encontra o EPI
        res_list = self.client.get(reverse('safety:epi_list'), {'ca_status': 'expired'})
        self.assertContains(res_list, 'CA 12345')

        # Exclusão do EpiType bloqueada enquanto vinculado
        self.client.post(reverse('safety:type_delete', args=[epi_type.pk]))
        self.assertTrue(EpiType.objects.filter(pk=epi_type.pk).exists())
