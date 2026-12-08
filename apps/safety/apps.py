from django.apps import AppConfig

EPI_PROFILE_CODE = 'EPI'


class SafetyConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.safety'
    verbose_name = 'Segurança / EPI'

    def ready(self):
        from apps.materials.profiles import ExtraProfileSpec, register_extra_profile

        register_extra_profile(
            ExtraProfileSpec(
                code=EPI_PROFILE_CODE,
                label='EPI (Equipamento de Proteção Individual)',
                form_url_name='safety:epi_by_material',
                detail_url_name='safety:epi_detail',
                page_permission='core.access_epis_page',
                add_permission='safety.add_epiprofile',
                change_permission='safety.change_epiprofile',
                related_name='epi_profile',
            )
        )
