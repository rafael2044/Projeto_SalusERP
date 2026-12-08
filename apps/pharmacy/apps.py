from django.apps import AppConfig

PHARMACOLOGICAL_PROFILE_CODE = 'PHARMACOLOGICAL'


class PharmacyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.pharmacy'
    verbose_name = 'Farmácia'

    def ready(self):
        from apps.materials.profiles import ExtraProfileSpec, register_extra_profile

        register_extra_profile(
            ExtraProfileSpec(
                code=PHARMACOLOGICAL_PROFILE_CODE,
                label='Produto Farmacológico',
                form_url_name='pharmacy:medication_by_material',
                detail_url_name='pharmacy:medication_detail',
                page_permission='core.access_medicamentos_page',
                add_permission='pharmacy.add_medication',
                change_permission='pharmacy.change_medication',
                related_name='medication_profile',
            )
        )
