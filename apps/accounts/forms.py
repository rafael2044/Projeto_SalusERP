from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.forms import inlineformset_factory

from .models import (
    UserAccessWindow,
    UserProfile,
    check_user_access_allowed,
    format_cpf,
    is_valid_cpf,
    normalize_cpf,
)

User = get_user_model()

PERMISSION_SECTIONS = [
    {
        'key': 'pages',
        'title': 'Acesso às Páginas / Módulos',
        'subtitle': 'Controla quais telas de gestão aparecem na navegação e podem ser abertas pelo grupo.',
        'filters': [('core', 'systemaccess')],
        'is_page_section': True,
    },
    {
        'key': 'materials',
        'title': 'Materiais, Categorias e Unidades (Ações CRUD)',
        'subtitle': 'Permissões para criar, editar, excluir ou visualizar registros de materiais, categorias e unidades de medida.',
        'filters': [
            ('materials', 'material'),
            ('materials', 'category'),
            ('materials', 'unitofmeasure'),
        ],
    },
    {
        'key': 'suppliers',
        'title': 'Fornecedores (Ações CRUD)',
        'subtitle': 'Permissões sobre o cadastro de fornecedores.',
        'filters': [('suppliers', 'supplier')],
    },
    {
        'key': 'warehouses',
        'title': 'Almoxarifados (Ações CRUD)',
        'subtitle': 'Permissões sobre o cadastro de almoxarifados/depósitos.',
        'filters': [('warehouses', 'warehouse')],
    },
    {
        'key': 'inventory',
        'title': 'Estoque, Setores e Movimentações (Ações CRUD)',
        'subtitle': 'Permissões para registrar/cancelar movimentações e gerenciar setores/centros de custo.',
        'filters': [
            ('inventory', 'costcenter'),
            ('inventory', 'stockmovement'),
            ('inventory', 'stockbalance'),
            ('inventory', 'materialrequest'),
            ('inventory', 'purchaseorder'),
        ],
    },
    {
        'key': 'pharmacy',
        'title': 'Farmácia / Medicamentos (Ações CRUD)',
        'subtitle': 'Permissões para gerenciar medicamentos, grupos farmacológicos e formas farmacêuticas.',
        'filters': [
            ('pharmacy', 'medication'),
            ('pharmacy', 'pharmacologicalgroup'),
            ('pharmacy', 'pharmaceuticalform'),
        ],
    },
    {
        'key': 'safety',
        'title': 'Segurança / EPIs (Ações CRUD)',
        'subtitle': 'Permissões para gerenciar cadastros de EPIs (NR-6) e tipos de EPI.',
        'filters': [
            ('safety', 'epiprofile'),
            ('safety', 'epitype'),
        ],
    },
    {
        'key': 'it_assets',
        'title': 'T.I. e Patrimônio (Ações CRUD)',
        'subtitle': 'Permissões para gerenciar materiais de T.I., patrimônios / números de série e tipos de item.',
        'filters': [
            ('it_assets', 'itmaterialprofile'),
            ('it_assets', 'itassetunit'),
            ('it_assets', 'ititemtype'),
        ],
    },
    {
        'key': 'accounts',
        'title': 'Usuários e Grupos (Ações CRUD)',
        'subtitle': 'Permissões administrativas para gerenciar contas de acesso e grupos.',
        'filters': [('auth', 'user'), ('auth', 'group')],
    },
]

ACTION_LABELS = {
    'view': 'Visualizar',
    'add': 'Criar',
    'change': 'Editar',
    'delete': 'Excluir',
}

MODEL_LABELS = {
    'material': 'Material',
    'category': 'Categoria',
    'unitofmeasure': 'Unidade de Medida',
    'supplier': 'Fornecedor',
    'warehouse': 'Almoxarifado',
    'costcenter': 'Setor / Centro de Custo',
    'stockmovement': 'Movimentação (Entrada/Saída/Devolução/Transf./Cancelar)',
    'stockbalance': 'Saldo em Estoque',
    'materialrequest': 'Pedido / Requisição de Material',
    'purchaseorder': 'Pedido de Compra (Fornecedor)',
    'medication': 'Medicamento',
    'pharmacologicalgroup': 'Grupo Farmacológico',
    'pharmaceuticalform': 'Forma Farmacêutica',
    'epiprofile': 'EPI',
    'epitype': 'Tipo de EPI',
    'itmaterialprofile': 'Material de T.I.',
    'itassetunit': 'Patrimônio / Nº de Série (T.I.)',
    'ititemtype': 'Tipo de Item de T.I.',
    'user': 'Usuário',
    'group': 'Grupo de Acesso',
}


def format_permission_label(perm):
    if perm.codename.startswith('access_'):
        return perm.name
    parts = perm.codename.split('_', 1)
    if len(parts) == 2 and parts[0] in ACTION_LABELS:
        action = ACTION_LABELS[parts[0]]
        model_label = MODEL_LABELS.get(parts[1], parts[1])
        return f'{action} {model_label}'
    return perm.name


def get_grouped_permissions(selected_ids=None):
    selected_set = {int(pk) for pk in (selected_ids or []) if str(pk).isdigit()}
    all_perms = (
        Permission.objects.select_related('content_type')
        .order_by('content_type__app_label', 'content_type__model', 'id')
    )
    by_pair = {}
    for perm in all_perms:
        pair = (perm.content_type.app_label, perm.content_type.model)
        by_pair.setdefault(pair, []).append(perm)

    sections = []
    for spec in PERMISSION_SECTIONS:
        items = []
        for pair in spec['filters']:
            for perm in by_pair.get(pair, []):
                items.append(
                    {
                        'id': perm.pk,
                        'codename': perm.codename,
                        'label': format_permission_label(perm),
                        'checked': perm.pk in selected_set,
                    }
                )
        if items:
            sections.append(
                {
                    'key': spec['key'],
                    'title': spec['title'],
                    'subtitle': spec['subtitle'],
                    'is_page_section': spec.get('is_page_section', False),
                    'items': items,
                }
            )
    return sections


class GroupForm(forms.ModelForm):
    permissions = forms.ModelMultipleChoiceField(
        label='Permissões',
        queryset=Permission.objects.select_related('content_type').all(),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = Group
        fields = ['name', 'permissions']
        labels = {'name': 'Nome do Grupo'}
        widgets = {
            'name': forms.TextInput(
                attrs={
                    'class': 'input',
                    'placeholder': 'Ex.: Administrador, Almoxarife, Solicitante, Consulta...',
                }
            )
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()


class _UserCpfFieldMixin:
    def _clean_cpf_value(self, raw_cpf):
        clean = normalize_cpf(raw_cpf)
        if not clean:
            return ''
        if len(clean) != 11:
            raise forms.ValidationError('Informe um CPF com 11 dígitos.')
        qs = UserProfile.objects.filter(cpf=clean)
        if self.instance and self.instance.pk:
            qs = qs.exclude(user_id=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Já existe outro usuário cadastrado com este CPF.')
        return clean

    def _save_user_cpf(self, user, cpf_digits):
        UserProfile.objects.update_or_create(
            user=user,
            defaults={'cpf': cpf_digits or None},
        )


class UserCreateForm(_UserCpfFieldMixin, UserCreationForm):
    cpf = forms.CharField(
        label='CPF',
        max_length=14,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input js-cpf-mask', 'placeholder': '000.000.000-00 (opcional)'}
        ),
    )
    groups = forms.ModelMultipleChoiceField(
        label='Grupos de Acesso',
        queryset=Group.objects.order_by('name'),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = User
        fields = [
            'username',
            'first_name',
            'last_name',
            'email',
            'is_active',
            'is_superuser',
            'groups',
        ]
        labels = {
            'username': 'Usuário (login)',
            'first_name': 'Nome',
            'last_name': 'Sobrenome',
            'email': 'E-mail',
            'is_active': 'Usuário ativo',
            'is_superuser': 'Administrador geral (acesso irrestrito)',
        }
        widgets = {
            'username': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: joao.silva'}),
            'first_name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Primeiro nome'}),
            'last_name': forms.TextInput(attrs={'class': 'input', 'placeholder': 'Sobrenome'}),
            'email': forms.EmailInput(attrs={'class': 'input', 'placeholder': 'usuario@empresa.com.br'}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['password1'].widget.attrs.update({'class': 'input', 'placeholder': 'Digite a senha'})
        self.fields['password2'].widget.attrs.update({'class': 'input', 'placeholder': 'Confirme a senha'})
        if acting_user and not acting_user.is_superuser:
            self.fields.pop('is_superuser', None)

    def clean_cpf(self):
        return self._clean_cpf_value(self.cleaned_data.get('cpf', ''))

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            self._save_user_cpf(user, self.cleaned_data.get('cpf', ''))
        return user


class UserUpdateForm(_UserCpfFieldMixin, forms.ModelForm):
    cpf = forms.CharField(
        label='CPF',
        max_length=14,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input js-cpf-mask', 'placeholder': '000.000.000-00 (opcional)'}
        ),
    )
    groups = forms.ModelMultipleChoiceField(
        label='Grupos de Acesso',
        queryset=Group.objects.order_by('name'),
        required=False,
        widget=forms.CheckboxSelectMultiple(),
    )

    class Meta:
        model = User
        fields = [
            'username',
            'first_name',
            'last_name',
            'email',
            'is_active',
            'is_superuser',
            'groups',
        ]
        labels = {
            'username': 'Usuário (login)',
            'first_name': 'Nome',
            'last_name': 'Sobrenome',
            'email': 'E-mail',
            'is_active': 'Usuário ativo',
            'is_superuser': 'Administrador geral (acesso irrestrito)',
        }
        widgets = {
            'username': forms.TextInput(attrs={'class': 'input'}),
            'first_name': forms.TextInput(attrs={'class': 'input'}),
            'last_name': forms.TextInput(attrs={'class': 'input'}),
            'email': forms.EmailInput(attrs={'class': 'input'}),
        }

    def __init__(self, *args, acting_user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.acting_user = acting_user
        if acting_user and not acting_user.is_superuser:
            self.fields.pop('is_superuser', None)
        if self.instance and self.instance.pk:
            profile = getattr(self.instance, 'profile', None)
            if profile and profile.cpf and not self.is_bound:
                self.fields['cpf'].initial = format_cpf(profile.cpf)

    def clean_cpf(self):
        return self._clean_cpf_value(self.cleaned_data.get('cpf', ''))

    def clean_is_active(self):
        is_active = self.cleaned_data['is_active']
        if self.acting_user and self.instance.pk == self.acting_user.pk and not is_active:
            raise forms.ValidationError('Você não pode desativar o seu próprio usuário.')
        return is_active

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            self._save_user_cpf(user, self.cleaned_data.get('cpf', ''))
        return user


class UserPasswordResetForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['new_password1'].widget.attrs.update(
            {'class': 'input', 'placeholder': 'Nova senha'}
        )
        self.fields['new_password2'].widget.attrs.update(
            {'class': 'input', 'placeholder': 'Confirme a nova senha'}
        )


class ScheduledAuthenticationForm(AuthenticationForm):
    """
    Valida proteção contra força bruta (rate limit por IP + usuário) e verifica
    se o usuário pode fazer login no dia e horário atual da sua escala.
    """

    MAX_FAILED_ATTEMPTS = 5
    LOCKOUT_SECONDS = 600  # 10 minutos

    def _get_rate_limit_key(self, username):
        ip = 'unknown'
        if self.request is not None:
            forwarded = self.request.META.get('HTTP_X_FORWARDED_FOR', '')
            ip = forwarded.split(',')[0].strip() if forwarded else self.request.META.get('REMOTE_ADDR', 'unknown')
        clean_user = (username or '').strip().lower()
        return f'login_fail:{ip}:{clean_user}'

    def clean(self):
        username = self.cleaned_data.get('username', '')
        cache_key = self._get_rate_limit_key(username)
        attempts = cache.get(cache_key, 0)

        if attempts >= self.MAX_FAILED_ATTEMPTS:
            raise forms.ValidationError(
                'Muitas tentativas de login incorretas. Aguarde alguns minutos e tente novamente.',
                code='rate_limited',
            )

        try:
            cleaned = super().clean()
        except forms.ValidationError as exc:
            # Não incrementa contador se o bloqueio foi por escala de horário (credenciais válidas)
            if not any(e.code == 'outside_schedule' for e in exc.error_list):
                cache.set(cache_key, attempts + 1, self.LOCKOUT_SECONDS)
            raise

        cache.delete(cache_key)
        return cleaned

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        allowed, reason = check_user_access_allowed(user)
        if not allowed:
            raise forms.ValidationError(reason, code='outside_schedule')


class UserAccessWindowForm(forms.ModelForm):
    class Meta:
        model = UserAccessWindow
        fields = ['weekday', 'start_time', 'end_time']
        widgets = {
            'weekday': forms.Select(),
            'start_time': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'input is-small', 'type': 'time'},
            ),
            'end_time': forms.TimeInput(
                format='%H:%M',
                attrs={'class': 'input is-small', 'type': 'time'},
            ),
        }


UserAccessWindowFormSet = inlineformset_factory(
    User,
    UserAccessWindow,
    form=UserAccessWindowForm,
    extra=0,
    can_delete=True,
)


class ScheduleImportForm(forms.Form):
    file = forms.FileField(
        label='Arquivo CSV de Escala',
        widget=forms.ClearableFileInput(attrs={'class': 'file-input', 'accept': '.csv,text/csv'}),
    )
    replace_existing = forms.BooleanField(
        label='Substituir horários já cadastrados nas datas presentes no arquivo',
        required=False,
        initial=True,
        widget=forms.CheckboxInput(),
    )
