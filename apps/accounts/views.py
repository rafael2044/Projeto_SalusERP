import calendar
import json
from datetime import date, time as dt_time

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.db.models import Count, ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, FormView, ListView, UpdateView

from apps.core.mixins import PagePermissionMixin, PaginationMixin, SortableListMixin

from .forms import (
    GroupForm,
    ScheduleImportForm,
    UserCreateForm,
    UserPasswordResetForm,
    UserUpdateForm,
    get_grouped_permissions,
)
from .models import UserAccessSchedule, normalize_cpf
from .schedule_io import (
    export_schedules_to_csv,
    generate_schedule_template_csv,
    import_schedules_from_csv,
)

User = get_user_model()


class GroupListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_grupos_page'
    model = Group
    template_name = 'accounts/group_list.html'
    context_object_name = 'groups'
    sort_fields = {
        'name': 'name',
        'perms': 'perms_count',
        'users': 'users_count',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .annotate(
                users_count=Count('user', distinct=True),
                perms_count=Count('permissions', distinct=True),
            )
            .order_by('name')
        )
        query = self.request.GET.get('q', '').strip()
        if query:
            queryset = queryset.filter(name__icontains=query)
        return self.apply_sorting(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        return context


class _GroupPermissionsContextMixin:
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        form = context['form']
        if form.is_bound:
            selected_ids = form.data.getlist('permissions')
        elif self.object and self.object.pk:
            selected_ids = list(self.object.permissions.values_list('pk', flat=True))
        else:
            selected_ids = []
        context['permission_sections'] = get_grouped_permissions(selected_ids)
        return context


class GroupCreateView(
    PagePermissionMixin, _GroupPermissionsContextMixin, SuccessMessageMixin, CreateView
):
    permission_required = ('core.access_grupos_page', 'auth.add_group')
    model = Group
    form_class = GroupForm
    template_name = 'accounts/group_form.html'
    success_url = reverse_lazy('accounts:group_list')
    success_message = 'Grupo "%(name)s" criado com sucesso.'


class GroupUpdateView(
    PagePermissionMixin, _GroupPermissionsContextMixin, SuccessMessageMixin, UpdateView
):
    permission_required = ('core.access_grupos_page', 'auth.change_group')
    model = Group
    form_class = GroupForm
    template_name = 'accounts/group_form.html'
    success_url = reverse_lazy('accounts:group_list')
    success_message = 'Grupo "%(name)s" atualizado com sucesso.'


class GroupDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_grupos_page', 'auth.delete_group')
    model = Group
    template_name = 'accounts/group_confirm_delete.html'
    context_object_name = 'group'
    success_url = reverse_lazy('accounts:group_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        name = self.object.name
        response = super().post(request, *args, **kwargs)
        messages.success(request, f'Grupo "{name}" excluído com sucesso.')
        return response


class UserListView(PagePermissionMixin, PaginationMixin, SortableListMixin, ListView):
    permission_required = 'core.access_usuarios_page'
    model = User
    template_name = 'accounts/user_list.html'
    context_object_name = 'users'
    sort_fields = {
        'username': 'username',
        'email': 'email',
        'status': 'is_active',
    }

    def get_queryset(self):
        queryset = (
            super()
            .get_queryset()
            .select_related('profile')
            .prefetch_related('groups')
            .annotate(
                schedules_count=Count('access_schedules', distinct=True),
                scheduled_days_count=Count('access_schedules__date', distinct=True),
            )
            .order_by('username')
        )
        query = self.request.GET.get('q', '').strip()
        group_id = self.request.GET.get('group', '').strip()
        status = self.request.GET.get('status', '').strip()

        if query:
            q_filter = (
                Q(username__icontains=query)
                | Q(first_name__icontains=query)
                | Q(last_name__icontains=query)
                | Q(email__icontains=query)
            )
            cpf_digits = normalize_cpf(query)
            if cpf_digits:
                q_filter |= Q(profile__cpf__icontains=cpf_digits)
            queryset = queryset.filter(q_filter)

        if group_id.isdigit():
            queryset = queryset.filter(groups__id=int(group_id))

        if status == 'active':
            queryset = queryset.filter(is_active=True)
        elif status == 'inactive':
            queryset = queryset.filter(is_active=False)

        return self.apply_sorting(queryset.distinct())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['search_query'] = self.request.GET.get('q', '').strip()
        context['group_filter'] = self.request.GET.get('group', '').strip()
        context['status_filter'] = self.request.GET.get('status', '').strip()
        context['all_groups'] = Group.objects.order_by('name')
        return context


class UserCreateView(PagePermissionMixin, SuccessMessageMixin, CreateView):
    permission_required = ('core.access_usuarios_page', 'auth.add_user')
    model = User
    form_class = UserCreateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')
    success_message = 'Usuário "%(username)s" cadastrado com sucesso.'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['acting_user'] = self.request.user
        return kwargs


class UserUpdateView(PagePermissionMixin, SuccessMessageMixin, UpdateView):
    permission_required = ('core.access_usuarios_page', 'auth.change_user')
    model = User
    form_class = UserUpdateForm
    template_name = 'accounts/user_form.html'
    success_url = reverse_lazy('accounts:user_list')
    success_message = 'Usuário "%(username)s" atualizado com sucesso.'

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['acting_user'] = self.request.user
        return kwargs


class UserAccessScheduleCalendarView(PagePermissionMixin, View):
    """
    Calendário mensal interativo para definir dias e horários de acesso de um usuário.
    - GET: renderiza o calendário do mês (?year=YYYY&month=MM)
    - POST (JSON): aplica/remove turnos em lote nas datas selecionadas ou exclui 1 turno.
    """

    permission_required = ('core.access_usuarios_page', 'auth.change_user')
    template_name = 'accounts/user_schedule_calendar.html'

    MONTH_NAMES_PT = {
        1: 'Janeiro',
        2: 'Fevereiro',
        3: 'Março',
        4: 'Abril',
        5: 'Maio',
        6: 'Junho',
        7: 'Julho',
        8: 'Agosto',
        9: 'Setembro',
        10: 'Outubro',
        11: 'Novembro',
        12: 'Dezembro',
    }

    def _parse_year_month(self, request):
        today = timezone.localdate()
        try:
            year = int(request.GET.get('year', today.year))
            month = int(request.GET.get('month', today.month))
            if not (2000 <= year <= 2100 and 1 <= month <= 12):
                raise ValueError
        except (TypeError, ValueError):
            year, month = today.year, today.month
        return year, month

    def _serialize_month_schedules(self, target_user, year, month):
        slots = UserAccessSchedule.objects.filter(
            user=target_user, date__year=year, date__month=month
        ).order_by('date', 'start_time', 'end_time')
        by_date = {}
        for s in slots:
            key = s.date.isoformat()
            by_date.setdefault(key, []).append(
                {
                    'id': s.pk,
                    'start_time': s.start_time.strftime('%H:%M'),
                    'end_time': s.end_time.strftime('%H:%M'),
                    'is_overnight': s.is_overnight,
                    'notes': s.notes,
                }
            )
        return by_date

    def get(self, request, pk):
        target_user = get_object_or_404(User, pk=pk)
        year, month = self._parse_year_month(request)
        today = timezone.localdate()

        cal = calendar.Calendar(firstweekday=0)  # Segunda-feira primeiro
        weeks = []
        for week in cal.monthdatescalendar(year, month):
            weeks.append(
                [
                    {
                        'date': d,
                        'iso': d.isoformat(),
                        'day': d.day,
                        'weekday': d.weekday(),
                        'in_month': d.month == month,
                        'is_today': d == today,
                    }
                    for d in week
                ]
            )

        prev_year, prev_month = (year - 1, 12) if month == 1 else (year, month - 1)
        next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)

        total_schedules = UserAccessSchedule.objects.filter(user=target_user).count()
        month_schedules = self._serialize_month_schedules(target_user, year, month)

        return render(
            request,
            self.template_name,
            {
                'target_user': target_user,
                'year': year,
                'month': month,
                'month_name': self.MONTH_NAMES_PT[month],
                'prev_year': prev_year,
                'prev_month': prev_month,
                'next_year': next_year,
                'next_month': next_month,
                'weeks': weeks,
                'month_schedules': month_schedules,
                'total_schedules': total_schedules,
            },
        )

    def post(self, request, pk):
        target_user = get_object_or_404(User, pk=pk)
        try:
            payload = json.loads(request.body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'error': 'Payload JSON inválido.'}, status=400)

        action = payload.get('action', '')
        year = int(payload.get('year') or timezone.localdate().year)
        month = int(payload.get('month') or timezone.localdate().month)

        if action == 'delete_slot':
            slot_id = payload.get('slot_id')
            UserAccessSchedule.objects.filter(user=target_user, pk=slot_id).delete()
            return JsonResponse(
                {
                    'ok': True,
                    'month_schedules': self._serialize_month_schedules(target_user, year, month),
                    'total_schedules': UserAccessSchedule.objects.filter(user=target_user).count(),
                }
            )

        if action == 'clear_all':
            UserAccessSchedule.objects.filter(user=target_user).delete()
            return JsonResponse(
                {
                    'ok': True,
                    'month_schedules': {},
                    'total_schedules': 0,
                }
            )

        raw_dates = payload.get('dates') or []
        parsed_dates = []
        for d_str in raw_dates:
            try:
                parsed_dates.append(date.fromisoformat(str(d_str)))
            except ValueError:
                return JsonResponse({'error': f'Data inválida: {d_str}'}, status=400)

        if not parsed_dates:
            return JsonResponse(
                {'error': 'Selecione pelo menos um dia no calendário.'}, status=400
            )

        if action == 'clear_dates':
            UserAccessSchedule.objects.filter(user=target_user, date__in=parsed_dates).delete()
            return JsonResponse(
                {
                    'ok': True,
                    'month_schedules': self._serialize_month_schedules(target_user, year, month),
                    'total_schedules': UserAccessSchedule.objects.filter(user=target_user).count(),
                }
            )

        if action == 'apply':
            raw_slots = payload.get('slots') or []
            if not raw_slots:
                return JsonResponse(
                    {'error': 'Informe pelo menos uma faixa de horário para aplicar.'}, status=400
                )
            parsed_slots = []
            for s in raw_slots:
                try:
                    sh, sm = map(int, str(s.get('start_time', '')).split(':')[:2])
                    eh, em = map(int, str(s.get('end_time', '')).split(':')[:2])
                    st = dt_time(sh, sm)
                    et = dt_time(eh, em)
                except (ValueError, TypeError):
                    return JsonResponse({'error': 'Horário inválido informado.'}, status=400)
                if st == et:
                    return JsonResponse(
                        {'error': 'O horário final deve ser diferente do horário inicial.'},
                        status=400,
                    )
                parsed_slots.append((st, et, str(s.get('notes', '')).strip()[:120]))

            replace_existing = bool(payload.get('replace', True))
            with transaction.atomic():
                if replace_existing:
                    UserAccessSchedule.objects.filter(
                        user=target_user, date__in=parsed_dates
                    ).delete()
                for d in parsed_dates:
                    for st, et, note in parsed_slots:
                        UserAccessSchedule.objects.update_or_create(
                            user=target_user,
                            date=d,
                            start_time=st,
                            end_time=et,
                            defaults={'notes': note},
                        )

            return JsonResponse(
                {
                    'ok': True,
                    'month_schedules': self._serialize_month_schedules(target_user, year, month),
                    'total_schedules': UserAccessSchedule.objects.filter(user=target_user).count(),
                }
            )

        return JsonResponse({'error': 'Ação inválida.'}, status=400)


class UserScheduleImportExportView(PagePermissionMixin, View):
    """Tela para importar escalas em lote (CSV por CPF) e exportar escalas/modelo."""

    permission_required = ('core.access_usuarios_page', 'auth.change_user')
    template_name = 'accounts/schedule_import_export.html'

    def _base_context(self, form=None, report=None):
        today = timezone.localdate()
        return {
            'form': form or ScheduleImportForm(),
            'report': report,
            'users': User.objects.select_related('profile').order_by('username'),
            'default_year': today.year,
            'default_month': today.month,
            'months': list(UserAccessScheduleCalendarView.MONTH_NAMES_PT.items()),
            'users_with_cpf_count': User.objects.filter(
                profile__cpf__isnull=False
            ).exclude(profile__cpf='').count(),
            'total_users_count': User.objects.count(),
        }

    def get(self, request):
        return render(request, self.template_name, self._base_context())

    def post(self, request):
        form = ScheduleImportForm(request.POST, request.FILES)
        if form.is_valid():
            report = import_schedules_from_csv(
                form.cleaned_data['file'],
                replace_existing=form.cleaned_data.get('replace_existing', True),
            )
            if report['imported_count'] > 0:
                messages.success(
                    request,
                    f'Importação concluída: {report["imported_count"]} turno(s) importado(s) '
                    f'para {report["users_count"]} usuário(s).',
                )
            elif report['errors']:
                messages.warning(
                    request,
                    'Nenhum turno foi importado. Verifique os erros listados abaixo.',
                )
            return render(
                request,
                self.template_name,
                self._base_context(form=ScheduleImportForm(), report=report),
            )
        return render(request, self.template_name, self._base_context(form=form))


class UserScheduleExportCSVView(PagePermissionMixin, View):
    """Exporta escalas de acesso em CSV (UTF-8 BOM, separador ';') com CPF."""

    permission_required = 'core.access_usuarios_page'

    def get(self, request):
        qs = UserAccessSchedule.objects.all()
        user_id = request.GET.get('user', '').strip()
        year = request.GET.get('year', '').strip()
        month = request.GET.get('month', '').strip()

        filename_parts = ['escalas_acesso']
        if user_id.isdigit():
            target = get_object_or_404(User, pk=int(user_id))
            qs = qs.filter(user=target)
            filename_parts.append(target.username)
        if year.isdigit():
            qs = qs.filter(date__year=int(year))
            filename_parts.append(year)
        if month.isdigit():
            qs = qs.filter(date__month=int(month))
            filename_parts.append(f'{int(month):02d}')

        return export_schedules_to_csv(qs, filename=f'{"_".join(filename_parts)}.csv')


class UserScheduleTemplateCSVView(PagePermissionMixin, View):
    """Download da planilha modelo CSV para importação de escalas."""

    permission_required = 'core.access_usuarios_page'

    def get(self, request):
        return generate_schedule_template_csv()


class UserPasswordResetView(PagePermissionMixin, FormView):
    permission_required = ('core.access_usuarios_page', 'auth.change_user')
    form_class = UserPasswordResetForm
    template_name = 'accounts/user_password_form.html'
    success_url = reverse_lazy('accounts:user_list')

    def dispatch(self, request, *args, **kwargs):
        self.target_user = get_object_or_404(User, pk=kwargs['pk'])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.target_user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['target_user'] = self.target_user
        return context

    def form_valid(self, form):
        form.save()
        messages.success(
            self.request,
            f'Senha do usuário "{self.target_user.username}" redefinida com sucesso.',
        )
        return super().form_valid(form)


class UserDeleteView(PagePermissionMixin, DeleteView):
    permission_required = ('core.access_usuarios_page', 'auth.delete_user')
    model = User
    template_name = 'accounts/user_confirm_delete.html'
    context_object_name = 'target_user'
    success_url = reverse_lazy('accounts:user_list')

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        if self.object.pk == request.user.pk:
            messages.error(request, 'Você não pode excluir o seu próprio usuário.')
            return redirect('accounts:user_list')

        username = self.object.username
        try:
            response = super().post(request, *args, **kwargs)
            messages.success(request, f'Usuário "{username}" excluído com sucesso.')
            return response
        except ProtectedError:
            messages.error(
                request,
                f'Não é possível excluir "{username}" pois existem movimentações registradas por ele. '
                'Desative o usuário na edição para revogar o acesso.',
            )
            return redirect('accounts:user_list')
