from dataclasses import dataclass

from django.urls import reverse

EXTRA_PROFILE_NONE = 'NONE'


@dataclass(frozen=True)
class ExtraProfileSpec:
    code: str
    label: str
    form_url_name: str
    detail_url_name: str
    page_permission: str
    add_permission: str
    change_permission: str
    related_name: str


_REGISTRY: dict[str, ExtraProfileSpec] = {}


def register_extra_profile(spec: ExtraProfileSpec):
    _REGISTRY[spec.code] = spec


def get_extra_profile(code: str) -> ExtraProfileSpec | None:
    if not code or code == EXTRA_PROFILE_NONE:
        return None
    return _REGISTRY.get(code)


def get_extra_profile_choices() -> list[tuple[str, str]]:
    choices = [(EXTRA_PROFILE_NONE, 'Nenhum (cadastro padrão)')]
    for code, spec in _REGISTRY.items():
        choices.append((code, spec.label))
    return choices


def get_extra_profile_label(code: str) -> str:
    spec = get_extra_profile(code)
    return spec.label if spec else 'Nenhum (cadastro padrão)'


def get_material_extra_profile_context(material, user=None) -> dict | None:
    """
    Retorna um dicionário padronizado descrevendo o estado do perfil complementar
    de um Material (se a categoria possuir um extra_profile registrado).
    """
    spec = get_extra_profile(material.category.extra_profile)
    if spec is None:
        return None

    instance = getattr(material, spec.related_name, None)
    form_url = reverse(spec.form_url_name, args=[material.pk])
    detail_url = (
        reverse(spec.detail_url_name, args=[instance.pk])
        if instance is not None
        else None
    )

    can_access = True
    can_edit = True
    if user is not None:
        can_access = user.has_perm(spec.page_permission)
        needed_crud = spec.change_permission if instance is not None else spec.add_permission
        can_edit = can_access and user.has_perm(needed_crud)

    return {
        'spec': spec,
        'code': spec.code,
        'label': spec.label,
        'instance': instance,
        'is_completed': instance is not None,
        'form_url': form_url,
        'detail_url': detail_url,
        'can_access': can_access,
        'can_edit': can_edit,
    }
