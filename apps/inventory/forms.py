from decimal import Decimal

from django import forms
from django.contrib.auth import get_user_model
from django.forms import BaseFormSet, formset_factory, inlineformset_factory
from django.utils import timezone

from apps.materials.models import Category, Material, UnitOfMeasure
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

from .models import (
    CostCenter,
    CostCenterRequestWindow,
    InventoryCount,
    MaterialRequest,
    PurchaseOrder,
    StockMovement,
)

User = get_user_model()


class CostCenterForm(forms.ModelForm):
    class Meta:
        model = CostCenter
        fields = ['name', 'code', 'responsible', 'description', 'allow_requests', 'is_active']
        widgets = {
            'name': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: Administrativo, Manutenção, Cozinha...'}
            ),
            'code': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Ex.: CC-01 (opcional)'}
            ),
            'responsible': forms.TextInput(
                attrs={'class': 'input', 'placeholder': 'Nome do responsável pelo setor (opcional)'}
            ),
            'description': forms.Textarea(
                attrs={
                    'class': 'textarea',
                    'rows': 3,
                    'placeholder': 'Observações ou detalhes sobre o centro de custo...',
                }
            ),
            'allow_requests': forms.CheckboxInput(),
            'is_active': forms.CheckboxInput(),
        }

    def clean_name(self):
        return self.cleaned_data['name'].strip()

    def clean_code(self):
        code = self.cleaned_data.get('code')
        if code is not None:
            code = code.strip().upper()
        return code or None


class CostCenterRequestWindowForm(forms.ModelForm):
    class Meta:
        model = CostCenterRequestWindow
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


CostCenterRequestWindowFormSet = inlineformset_factory(
    CostCenter,
    CostCenterRequestWindow,
    form=CostCenterRequestWindowForm,
    extra=0,
    can_delete=True,
)


class StockEntryHeaderForm(forms.Form):
    entry_type = forms.ChoiceField(
        label='Tipo de Entrada',
        choices=StockMovement.EntryType.choices,
        initial=StockMovement.EntryType.PURCHASE,
        required=False,
    )
    source_movement = forms.ModelChoiceField(
        label='Empréstimo de Saída Pendente (opcional)',
        queryset=StockMovement.objects.none(),
        empty_label='Nenhum (empréstimo avulso recebido de parceiro)',
        required=False,
    )
    purchase_order = forms.ModelChoiceField(
        label='Pedido de Compra Pendente',
        queryset=PurchaseOrder.objects.none(),
        empty_label='Selecione um pedido de compra',
        required=False,
    )
    supplier = forms.ModelChoiceField(
        label='Fornecedor / Parceiro',
        queryset=Supplier.objects.none(),
        empty_label='Selecione um fornecedor / parceiro',
        required=False,
    )
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Destino',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado de destino',
    )
    invoice_number = forms.CharField(
        label='Número Nota/Doc',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: 001234'}
        ),
    )
    invoice_series = forms.CharField(
        label='Série',
        max_length=20,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: 1 (opcional)'}
        ),
    )
    issue_date = forms.DateField(
        label='Data da Nota',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}),
    )
    due_date = forms.DateField(
        label='Data de Vencimento',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}),
    )
    received_date = forms.DateField(
        label='Data de Recebimento',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}),
    )
    discount = forms.DecimalField(
        label='Desconto (R$)',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.00'),
        required=False,
        initial=Decimal('0.00'),
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': '0.01', 'min': '0', 'placeholder': '0,00'}
        ),
    )
    freight = forms.DecimalField(
        label='Frete (R$)',
        max_digits=14,
        decimal_places=2,
        min_value=Decimal('0.00'),
        required=False,
        initial=Decimal('0.00'),
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': '0.01', 'min': '0', 'placeholder': '0,00'}
        ),
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Observações gerais sobre a nota fiscal, doação ou empréstimo...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = Supplier.objects.filter(is_active=True).order_by('name')
        self.fields['destination_warehouse'].queryset = Warehouse.objects.filter(
            is_active=True
        ).order_by('name')

        loans_qs = (
            StockMovement.objects.filter(
                movement_type=StockMovement.MovementType.EXIT,
                exit_type=StockMovement.ExitType.LOAN,
                status=StockMovement.Status.CONFIRMED,
            )
            .select_related('supplier', 'collaborator', 'source_warehouse')
            .prefetch_related('items', 'return_movements__items')
            .order_by('-created_at', '-id')
        )
        open_loan_ids = [
            m.pk for m in loans_qs if m.return_status in ('PENDING', 'PARTIAL')
        ]
        self.fields['source_movement'].queryset = (
            StockMovement.objects.filter(pk__in=open_loan_ids)
            .select_related('supplier', 'collaborator')
            .order_by('-created_at', '-id')
        )

        def _loan_label(m):
            parts = [f'#{m.pk}']
            if m.document_number:
                parts.append(m.document_number)
            target = (
                m.supplier.name
                if m.supplier
                else (
                    m.collaborator.get_full_name() or m.collaborator.username
                    if m.collaborator
                    else m.recipient
                )
            )
            if target:
                parts.append(target)
            if m.expected_return_date:
                parts.append(f'Prev. {m.expected_return_date:%d/%m/%Y}')
            return ' · '.join(parts)

        self.fields['source_movement'].label_from_instance = _loan_label

        self.fields['purchase_order'].queryset = (
            PurchaseOrder.objects.filter(
                status__in=[
                    PurchaseOrder.Status.PENDING,
                    PurchaseOrder.Status.PARTIALLY_FULFILLED,
                ]
            )
            .select_related('supplier')
            .order_by('-issue_date', '-id')
        )
        self.fields['purchase_order'].label_from_instance = (
            lambda po: f'PC #{po.pk} · {po.supplier.name} ({po.issue_date:%d/%m/%Y} · {po.get_status_display()})'
        )

        if not self.is_bound:
            today = timezone.localdate().isoformat()
            self.fields['issue_date'].initial = today
            self.fields['received_date'].initial = today

    def clean_entry_type(self):
        return self.cleaned_data.get('entry_type') or StockMovement.EntryType.PURCHASE

    def clean_discount(self):
        return self.cleaned_data.get('discount') or Decimal('0.00')

    def clean_freight(self):
        return self.cleaned_data.get('freight') or Decimal('0.00')

    def clean(self):
        cleaned_data = super().clean()
        entry_type = cleaned_data.get('entry_type') or StockMovement.EntryType.PURCHASE
        cleaned_data['entry_type'] = entry_type
        supplier = cleaned_data.get('supplier')
        source_movement = cleaned_data.get('source_movement')
        purchase_order = cleaned_data.get('purchase_order')

        if entry_type == StockMovement.EntryType.PURCHASE:
            cleaned_data['source_movement'] = None
            cleaned_data['purchase_order'] = None
            if not supplier:
                self.add_error('supplier', 'Selecione um fornecedor.')
            if not (cleaned_data.get('invoice_number') or '').strip():
                self.add_error('invoice_number', 'Informe o número da nota fiscal.')
            if not cleaned_data.get('issue_date'):
                self.add_error('issue_date', 'Informe a data da nota.')
            if not cleaned_data.get('received_date'):
                self.add_error('received_date', 'Informe a data de recebimento.')
        elif entry_type == StockMovement.EntryType.BY_ORDER:
            cleaned_data['source_movement'] = None
            if not purchase_order:
                self.add_error('purchase_order', 'Selecione o pedido de compra.')
            else:
                cleaned_data['supplier'] = purchase_order.supplier
            if not (cleaned_data.get('invoice_number') or '').strip():
                self.add_error('invoice_number', 'Informe o número da nota fiscal.')
            if not cleaned_data.get('issue_date'):
                self.add_error('issue_date', 'Informe a data da nota.')
            if not cleaned_data.get('received_date'):
                self.add_error('received_date', 'Informe a data de recebimento.')
        elif entry_type == StockMovement.EntryType.DONATION:
            cleaned_data['source_movement'] = None
            cleaned_data['purchase_order'] = None
            if not supplier:
                self.add_error('supplier', 'Selecione o fornecedor / doador.')
        elif entry_type == StockMovement.EntryType.LOAN:
            cleaned_data['purchase_order'] = None
            if source_movement:
                if not supplier and not source_movement.collaborator_id:
                    self.add_error('supplier', 'Selecione o fornecedor / parceiro.')
            elif not supplier:
                self.add_error('supplier', 'Selecione o fornecedor / parceiro.')

        return cleaned_data


class StockExitHeaderForm(forms.Form):
    exit_type = forms.ChoiceField(
        label='Tipo de Saída',
        choices=StockMovement.ExitType.choices,
        initial=StockMovement.ExitType.SECTOR,
        required=False,
    )
    source_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Origem',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado de origem',
    )
    cost_center = forms.ModelChoiceField(
        label='Setor / Centro de Custo',
        queryset=CostCenter.objects.none(),
        empty_label='Selecione o setor / centro de custo',
        required=False,
    )
    collaborator = forms.ModelChoiceField(
        label='Colaborador',
        queryset=User.objects.none(),
        empty_label='Selecione o colaborador',
        required=False,
    )
    supplier = forms.ModelChoiceField(
        label='Empresa Beneficiada / Parceiro',
        queryset=Supplier.objects.none(),
        empty_label='Selecione a empresa / parceiro',
        required=False,
    )
    expected_return_date = forms.DateField(
        label='Data Prevista de Devolução',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}, format='%Y-%m-%d'),
    )
    recipient = forms.CharField(
        label='Solicitante / Retirado por',
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={
                'class': 'input',
                'placeholder': 'Nome de quem solicitou ou retirou (opcional)',
            }
        ),
    )
    document_number = forms.CharField(
        label='Requisição / Documento',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: REQ-2026-01 (opcional)'}
        ),
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Motivo da saída, consumo, baixa, doação ou empréstimo...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['source_warehouse'].queryset = Warehouse.objects.filter(
            is_active=True
        ).order_by('name')
        self.fields['cost_center'].queryset = CostCenter.objects.filter(
            is_active=True
        ).order_by('name')
        self.fields['collaborator'].queryset = User.objects.filter(
            is_active=True
        ).order_by('first_name', 'username')
        self.fields['collaborator'].label_from_instance = (
            lambda u: f'{u.get_full_name()} ({u.username})' if u.get_full_name() else u.username
        )
        self.fields['supplier'].queryset = Supplier.objects.filter(
            is_active=True
        ).order_by('name')

    def clean_exit_type(self):
        return self.cleaned_data.get('exit_type') or StockMovement.ExitType.SECTOR

    def clean(self):
        cleaned_data = super().clean()
        exit_type = cleaned_data.get('exit_type') or StockMovement.ExitType.SECTOR
        cleaned_data['exit_type'] = exit_type

        if exit_type == StockMovement.ExitType.SECTOR:
            if not cleaned_data.get('cost_center'):
                self.add_error('cost_center', 'Selecione o setor / centro de custo.')
            cleaned_data['collaborator'] = None
            cleaned_data['supplier'] = None
            cleaned_data['expected_return_date'] = None
        elif exit_type == StockMovement.ExitType.COLLABORATOR:
            if not cleaned_data.get('collaborator'):
                self.add_error('collaborator', 'Selecione o colaborador.')
            cleaned_data['supplier'] = None
            cleaned_data['expected_return_date'] = None
        elif exit_type == StockMovement.ExitType.DONATION:
            if not cleaned_data.get('supplier'):
                self.add_error('supplier', 'Selecione a empresa beneficiada pela doação.')
            cleaned_data['cost_center'] = None
            cleaned_data['collaborator'] = None
            cleaned_data['expected_return_date'] = None
        elif exit_type == StockMovement.ExitType.LOAN:
            if not cleaned_data.get('collaborator') and not cleaned_data.get('supplier'):
                msg = 'Informe um colaborador ou uma empresa/parceiro para o empréstimo.'
                self.add_error('collaborator', msg)
                self.add_error('supplier', msg)
            cleaned_data['cost_center'] = None

        return cleaned_data


class StockExitReturnHeaderForm(forms.Form):
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Destino',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado de destino',
    )
    document_number = forms.CharField(
        label='Documento / Guia de Devolução',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: DEV-2026-01 (opcional)'}
        ),
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Estado dos materiais devolvidos ou observações...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['destination_warehouse'].queryset = Warehouse.objects.filter(
            is_active=True
        ).order_by('name')


class StockTransferHeaderForm(forms.Form):
    source_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Origem',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado de origem',
    )
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Destino',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado de destino',
    )
    document_number = forms.CharField(
        label='Guia / Documento',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: TRF-2026-01 (opcional)'}
        ),
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Motivo da transferência ou observações de transporte...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        active_warehouses = Warehouse.objects.filter(is_active=True).order_by('name')
        self.fields['source_warehouse'].queryset = active_warehouses
        self.fields['destination_warehouse'].queryset = active_warehouses

    def clean(self):
        cleaned_data = super().clean()
        source = cleaned_data.get('source_warehouse')
        dest = cleaned_data.get('destination_warehouse')

        if source and dest and source == dest:
            self.add_error(
                'destination_warehouse',
                'O almoxarifado de destino deve ser diferente do almoxarifado de origem.',
            )
        return cleaned_data


class MovementItemForm(forms.Form):
    material = forms.ModelChoiceField(
        label='Material',
        queryset=Material.objects.none(),
        widget=forms.HiddenInput(),
        error_messages={'required': 'Selecione um material na busca.'},
    )
    quantity = forms.DecimalField(
        label='Quantidade',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0.001'),
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': 'any', 'min': '0.001', 'placeholder': 'Qtd.'}
        ),
    )
    batch_number = forms.CharField(
        label='Lote',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: LOTE-01'}
        ),
    )
    expiration_date = forms.DateField(
        label='Validade',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}),
    )
    asset_ids = forms.CharField(
        required=False,
        widget=forms.HiddenInput(attrs={'class': 'js-asset-ids-input'}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['material'].queryset = (
            Material.objects.filter(is_active=True)
            .select_related('category')
            .order_by('name')
        )

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data or cleaned_data.get('DELETE'):
            return cleaned_data

        material = cleaned_data.get('material')
        if not material:
            return cleaned_data

        batch = (cleaned_data.get('batch_number') or '').strip().upper()
        expiration = cleaned_data.get('expiration_date')

        if material.track_batch and not batch:
            self.add_error('batch_number', 'Obrigatório para este material.')
        elif not material.track_batch:
            cleaned_data['batch_number'] = ''
        else:
            cleaned_data['batch_number'] = batch

        if material.track_expiration and not expiration:
            self.add_error('expiration_date', 'Obrigatória para este material.')
        elif not material.track_expiration:
            cleaned_data['expiration_date'] = None

        return cleaned_data


class EntryItemForm(MovementItemForm):
    unit_cost = forms.DecimalField(
        label='Valor Unitário (R$)',
        max_digits=14,
        decimal_places=4,
        min_value=Decimal('0'),
        required=False,
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': 'any', 'min': '0', 'placeholder': '0,00'}
        ),
    )
    entry_unit = forms.ModelChoiceField(
        label='Unidade de Entrada',
        queryset=UnitOfMeasure.objects.all(),
        required=False,
        widget=forms.HiddenInput(),
    )
    conversion_factor = forms.DecimalField(
        label='Fator',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0.001'),
        required=False,
        initial=Decimal('1'),
        widget=forms.NumberInput(
            attrs={'class': 'input js-factor-input', 'step': 'any', 'min': '0.001', 'placeholder': '1'}
        ),
    )
    purchase_order_item = forms.IntegerField(
        required=False,
        widget=forms.HiddenInput(attrs={'class': 'js-po-item-input'}),
    )

    def clean_conversion_factor(self):
        val = self.cleaned_data.get('conversion_factor')
        return val if val is not None else Decimal('1')


class BaseMovementItemFormSet(BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        valid_items = 0
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            if form.cleaned_data.get('material'):
                valid_items += 1
        if valid_items == 0:
            raise forms.ValidationError(
                'Adicione pelo menos um material para registrar a movimentação.'
            )


EntryItemFormSet = formset_factory(
    EntryItemForm,
    formset=BaseMovementItemFormSet,
    extra=1,
    can_delete=True,
)


MovementItemFormSet = formset_factory(
    MovementItemForm,
    formset=BaseMovementItemFormSet,
    extra=1,
    can_delete=True,
)


class CancelMovementForm(forms.Form):
    cancellation_reason = forms.CharField(
        label='Motivo do cancelamento',
        max_length=255,
        required=False,
        widget=forms.TextInput(
            attrs={
                'class': 'input',
                'placeholder': 'Ex.: Lançamento duplicado, erro na nota fiscal... (opcional)',
            }
        ),
    )


class StockReturnHeaderForm(forms.Form):
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Destino',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado que receberá a devolução',
    )
    cost_center = forms.ModelChoiceField(
        label='Setor / Centro de Custo',
        queryset=CostCenter.objects.none(),
        empty_label='Selecione o setor que está devolvendo',
    )
    recipient = forms.CharField(
        label='Devolvido por',
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Nome de quem entregou a devolução (opcional)'}
        ),
    )
    document_number = forms.CharField(
        label='Documento / Referência',
        max_length=80,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Ex.: DEV-001 ou DEV-PED-12 (opcional)'}
        ),
    )
    notes = forms.CharField(
        label='Motivo / Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Motivo da devolução (ex.: sobra de material, item não utilizado)...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['destination_warehouse'].queryset = Warehouse.objects.filter(
            is_active=True
        ).order_by('name')
        self.fields['cost_center'].queryset = CostCenter.objects.filter(
            is_active=True
        ).order_by('name')


class MaterialRequestHeaderForm(forms.Form):
    request_type = forms.ChoiceField(
        label='Tipo de Pedido',
        choices=MaterialRequest.RequestType.choices,
        initial=MaterialRequest.RequestType.SECTOR,
    )
    cost_center = forms.ModelChoiceField(
        label='Setor / Centro de Custo',
        queryset=CostCenter.objects.none(),
        required=False,
        empty_label='Selecione o setor solicitante',
    )
    destination_warehouse = forms.ModelChoiceField(
        label='Almoxarifado Solicitante (Destino)',
        queryset=Warehouse.objects.none(),
        required=False,
        empty_label='Selecione o almoxarifado solicitante',
    )
    warehouse = forms.ModelChoiceField(
        label='Almoxarifado de Origem',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado que atenderá o pedido',
    )
    notes = forms.CharField(
        label='Observações / Justificativa',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Finalidade ou urgência do pedido (opcional)...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        active_warehouses = Warehouse.objects.filter(is_active=True).order_by('name')
        self.fields['cost_center'].queryset = CostCenter.objects.filter(
            is_active=True
        ).order_by('name')
        self.fields['destination_warehouse'].queryset = active_warehouses
        self.fields['warehouse'].queryset = active_warehouses

    def clean(self):
        cleaned_data = super().clean()
        req_type = cleaned_data.get('request_type') or MaterialRequest.RequestType.SECTOR
        warehouse = cleaned_data.get('warehouse')
        cost_center = cleaned_data.get('cost_center')
        dest_wh = cleaned_data.get('destination_warehouse')

        if req_type == MaterialRequest.RequestType.TRANSFER:
            if not dest_wh:
                self.add_error(
                    'destination_warehouse', 'Selecione o almoxarifado solicitante (destino).'
                )
            elif warehouse and dest_wh == warehouse:
                self.add_error(
                    'destination_warehouse',
                    'O almoxarifado solicitante (destino) deve ser diferente do almoxarifado de origem.',
                )
            cleaned_data['cost_center'] = None
        else:
            if not cost_center:
                self.add_error('cost_center', 'Selecione o setor / centro de custo solicitante.')
            cleaned_data['destination_warehouse'] = None

        return cleaned_data


class RequestItemForm(forms.Form):
    material = forms.ModelChoiceField(
        label='Material',
        queryset=Material.objects.none(),
        widget=forms.HiddenInput(),
        error_messages={'required': 'Selecione um material na busca.'},
    )
    requested_quantity = forms.DecimalField(
        label='Quantidade Solicitada',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0.001'),
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': 'any', 'min': '0.001', 'placeholder': 'Qtd.'}
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['material'].queryset = (
            Material.objects.filter(is_active=True)
            .select_related('category')
            .order_by('name')
        )


RequestItemFormSet = formset_factory(
    RequestItemForm,
    formset=BaseMovementItemFormSet,
    extra=1,
    can_delete=True,
)


class RequestReturnHeaderForm(forms.Form):
    recipient = forms.CharField(
        label='Devolvido por',
        max_length=150,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Nome de quem entregou a devolução (opcional)'}
        ),
    )
    notes = forms.CharField(
        label='Motivo / Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Motivo da devolução (ex.: sobra de material, item não utilizado)...',
            }
        ),
    )


class FulfillRequestHeaderForm(forms.Form):
    fulfillment_notes = forms.CharField(
        label='Observações do Atendimento',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Ex.: Item X entregue parcialmente por baixo estoque (opcional)...',
            }
        ),
    )


class PurchaseOrderHeaderForm(forms.Form):
    supplier = forms.ModelChoiceField(
        label='Fornecedor',
        queryset=Supplier.objects.none(),
        empty_label='Selecione o fornecedor',
    )
    issue_date = forms.DateField(
        label='Data de Emissão',
        required=True,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}, format='%Y-%m-%d'),
    )
    notes = forms.CharField(
        label='Observações / Condições',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 2,
                'placeholder': 'Prazo de entrega, endereço, observações ao fornecedor...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = Supplier.objects.filter(is_active=True).order_by('name')
        if not self.is_bound:
            self.fields['issue_date'].initial = timezone.localdate().isoformat()


class PurchaseOrderItemForm(forms.Form):
    material = forms.ModelChoiceField(
        label='Material Cadastrado',
        queryset=Material.objects.none(),
        required=False,
        widget=forms.HiddenInput(),
    )
    custom_description = forms.CharField(
        label='Descrição do Item (Não Cadastrado)',
        max_length=200,
        required=False,
        widget=forms.TextInput(
            attrs={'class': 'input', 'placeholder': 'Descreva o item novo a ser comprado...'}
        ),
    )
    requested_quantity = forms.DecimalField(
        label='Quantidade Solicitada',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0.001'),
        required=False,
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': 'any', 'min': '0.001', 'placeholder': 'Qtd.'}
        ),
    )
    order_unit = forms.ModelChoiceField(
        queryset=UnitOfMeasure.objects.all(),
        required=False,
        widget=forms.HiddenInput(),
    )
    conversion_factor = forms.DecimalField(
        label='Fator',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0.001'),
        required=False,
        initial=Decimal('1'),
        widget=forms.NumberInput(
            attrs={'class': 'input is-small js-po-factor-input', 'step': 'any', 'min': '0.001', 'placeholder': '1'}
        ),
    )

    def clean_conversion_factor(self):
        val = self.cleaned_data.get('conversion_factor')
        return val if val is not None else Decimal('1')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['material'].queryset = (
            Material.objects.filter(is_active=True).select_related('category', 'unit').order_by('name')
        )

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data or cleaned_data.get('DELETE'):
            return cleaned_data
        mat = cleaned_data.get('material')
        desc = (cleaned_data.get('custom_description') or '').strip()
        qty = cleaned_data.get('requested_quantity')
        cleaned_data['custom_description'] = desc

        if not mat and not desc and qty is None:
            return cleaned_data
        if not mat and not desc:
            self.add_error('custom_description', 'Selecione um material ou informe a descrição do item novo.')
        if qty is None:
            self.add_error('requested_quantity', 'Informe a quantidade solicitada.')
        return cleaned_data


class BasePurchaseOrderItemFormSet(BaseFormSet):
    def clean(self):
        if any(self.errors):
            return
        valid_items = 0
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get('DELETE'):
                continue
            if form.cleaned_data.get('material') or form.cleaned_data.get('custom_description'):
                valid_items += 1
        if valid_items == 0:
            raise forms.ValidationError('Adicione pelo menos um item ao pedido de compra.')


PurchaseOrderItemFormSet = formset_factory(
    PurchaseOrderItemForm,
    formset=BasePurchaseOrderItemFormSet,
    extra=1,
    can_delete=True,
)


class InventoryCountStartForm(forms.Form):
    scope = forms.ChoiceField(
        label='Escopo do Inventário',
        choices=InventoryCount.Scope.choices,
        initial=InventoryCount.Scope.WAREHOUSE,
    )
    warehouse = forms.ModelChoiceField(
        label='Almoxarifado',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado',
        required=False,
    )
    category = forms.ModelChoiceField(
        label='Categoria de Material',
        queryset=Category.objects.none(),
        empty_label='Selecione a categoria',
        required=False,
    )
    blind_count = forms.BooleanField(
        label='Contagem cega (ocultar saldo do sistema durante a contagem)',
        required=False,
        initial=True,
        widget=forms.CheckboxInput(),
    )
    notes = forms.CharField(
        label='Observações',
        required=False,
        widget=forms.Textarea(
            attrs={
                'class': 'textarea',
                'rows': 3,
                'placeholder': 'Ex.: Inventário trimestral, equipe responsável, instruções...',
            }
        ),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['warehouse'].queryset = Warehouse.objects.filter(is_active=True).order_by('name')
        self.fields['category'].queryset = Category.objects.filter(is_active=True).order_by('name')

    def clean(self):
        cleaned = super().clean()
        scope = cleaned.get('scope')
        if scope == InventoryCount.Scope.WAREHOUSE:
            if not cleaned.get('warehouse'):
                self.add_error('warehouse', 'Selecione o almoxarifado para iniciar o inventário.')
            cleaned['category'] = None
        elif scope == InventoryCount.Scope.CATEGORY:
            if not cleaned.get('category'):
                self.add_error('category', 'Selecione a categoria para iniciar o inventário.')
            cleaned['warehouse'] = None
        else:
            cleaned['warehouse'] = None
            cleaned['category'] = None
        return cleaned


class InventoryCountAddItemForm(forms.Form):
    warehouse = forms.ModelChoiceField(
        label='Almoxarifado',
        queryset=Warehouse.objects.none(),
        empty_label='Selecione o almoxarifado',
    )
    material = forms.ModelChoiceField(
        label='Material',
        queryset=Material.objects.none(),
        empty_label='Selecione o material',
    )
    counted_quantity = forms.DecimalField(
        label='Quantidade Contada',
        max_digits=12,
        decimal_places=3,
        min_value=Decimal('0'),
        widget=forms.NumberInput(
            attrs={'class': 'input', 'step': 'any', 'min': '0', 'placeholder': '0'}
        ),
    )
    batch_number = forms.CharField(
        label='Lote (se aplicável)',
        max_length=60,
        required=False,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Opcional / se exigido pela categoria'}),
    )
    expiration_date = forms.DateField(
        label='Validade (se aplicável)',
        required=False,
        widget=forms.DateInput(attrs={'class': 'input', 'type': 'date'}),
    )
    notes = forms.CharField(
        label='Observação',
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={'class': 'input', 'placeholder': 'Ex.: Item encontrado fisicamente na prateleira'}),
    )

    def __init__(self, *args, inventory=None, **kwargs):
        super().__init__(*args, **kwargs)
        wh_qs = Warehouse.objects.filter(is_active=True).order_by('name')
        mat_qs = Material.objects.filter(is_active=True).select_related('category', 'unit').order_by('name')
        if inventory is not None:
            if inventory.scope == InventoryCount.Scope.WAREHOUSE and inventory.warehouse_id:
                wh_qs = wh_qs.filter(pk=inventory.warehouse_id)
                self.fields['warehouse'].initial = inventory.warehouse_id
                self.fields['warehouse'].empty_label = None
            elif inventory.scope == InventoryCount.Scope.CATEGORY and inventory.category_id:
                mat_qs = mat_qs.filter(category_id=inventory.category_id)
        self.fields['warehouse'].queryset = wh_qs
        self.fields['material'].queryset = mat_qs
