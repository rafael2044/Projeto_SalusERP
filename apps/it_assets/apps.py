from django.apps import AppConfig

IT_MATERIAL_PROFILE_CODE = 'IT_MATERIAL'


class ItAssetsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.it_assets'
    verbose_name = 'T.I. e Patrimônio'

    def ready(self):
        from apps.materials.profiles import ExtraProfileSpec, register_extra_profile

        register_extra_profile(
            ExtraProfileSpec(
                code=IT_MATERIAL_PROFILE_CODE,
                label='Material / Equipamento de T.I.',
                form_url_name='it_assets:item_by_material',
                detail_url_name='it_assets:item_detail',
                page_permission='core.access_ti_materiais_page',
                add_permission='it_assets.add_itmaterialprofile',
                change_permission='it_assets.change_itmaterialprofile',
                related_name='it_profile',
            )
        )
