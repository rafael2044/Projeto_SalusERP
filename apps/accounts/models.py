import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


def normalize_cpf(value):
    """Remove qualquer caractere não numérico do CPF."""
    if not value:
        return ''
    return re.sub(r'\D', '', str(value))


def format_cpf(digits):
    """Formata 11 dígitos como 000.000.000-00."""
    clean = normalize_cpf(digits)
    if len(clean) != 11:
        return clean
    return f'{clean[:3]}.{clean[3:6]}.{clean[6:9]}-{clean[9:]}'


def is_valid_cpf(value):
    """Valida CPF brasileiro pelos dois dígitos verificadores."""
    cpf = normalize_cpf(value)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in (9, 10):
        total = sum(int(cpf[num]) * ((i + 1) - num) for num in range(i))
        digit = ((total * 10) % 11) % 10
        if digit != int(cpf[i]):
            return False
    return True


class UserProfile(models.Model):
    """Dados complementares do usuário (identificador único CPF para integração de escalas)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
        verbose_name='Usuário',
    )
    cpf = models.CharField(
        'CPF',
        max_length=11,
        unique=True,
        null=True,
        blank=True,
        help_text='Armazenado apenas com 11 dígitos; usado para importar/exportar escalas.',
    )

    class Meta:
        verbose_name = 'Perfil do Usuário'
        verbose_name_plural = 'Perfis dos Usuários'

    def __str__(self):
        return f'{self.user.username} ({self.formatted_cpf or "sem CPF"})'

    @property
    def formatted_cpf(self):
        return format_cpf(self.cpf) if self.cpf else ''

    def clean(self):
        super().clean()
        clean_cpf = normalize_cpf(self.cpf)
        if clean_cpf:
            if len(clean_cpf) != 11:
                raise ValidationError({'cpf': 'Informe um CPF com 11 dígitos.'})
            self.cpf = clean_cpf
        else:
            self.cpf = None

    def save(self, *args, **kwargs):
        clean_cpf = normalize_cpf(self.cpf)
        self.cpf = clean_cpf or None
        super().save(*args, **kwargs)


class UserAccessWindow(models.Model):
    """(Legado) Janela semanal fixa de acesso — mantida para compatibilidade de migração."""

    class Weekday(models.IntegerChoices):
        MONDAY = 0, 'Segunda-feira'
        TUESDAY = 1, 'Terça-feira'
        WEDNESDAY = 2, 'Quarta-feira'
        THURSDAY = 3, 'Quinta-feira'
        FRIDAY = 4, 'Sexta-feira'
        SATURDAY = 5, 'Sábado'
        SUNDAY = 6, 'Domingo'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='access_windows',
        verbose_name='Usuário',
    )
    weekday = models.PositiveSmallIntegerField('Dia da Semana', choices=Weekday.choices)
    start_time = models.TimeField('Horário Inicial')
    end_time = models.TimeField('Horário Final')

    class Meta:
        ordering = ['weekday', 'start_time', 'end_time']
        verbose_name = 'Horário Semanal de Acesso'
        verbose_name_plural = 'Horários Semanais de Acesso'


class UserAccessSchedule(models.Model):
    """
    Escala de acesso por data específica no calendário.
    Suporta múltiplos turnos no mesmo dia e turnos noturnos que viram a meia-noite
    (quando start_time > end_time, ex.: 19:00 até 07:00 do dia seguinte).
    Pronta para importação futura de escalas mensais (CSV/Excel).
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='access_schedules',
        verbose_name='Usuário',
    )
    date = models.DateField('Data', db_index=True)
    start_time = models.TimeField('Horário Inicial')
    end_time = models.TimeField('Horário Final')
    notes = models.CharField('Turno / Observação', max_length=120, blank=True)

    class Meta:
        ordering = ['date', 'start_time', 'end_time']
        verbose_name = 'Escala de Acesso (Calendário)'
        verbose_name_plural = 'Escalas de Acesso (Calendário)'
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'date', 'start_time', 'end_time'],
                name='uniq_user_access_schedule_slot',
            )
        ]

    def __str__(self):
        return f'{self.date:%d/%m/%Y} ({self.start_time:%H:%M} - {self.end_time:%H:%M})'

    def clean(self):
        super().clean()
        if self.start_time and self.end_time and self.start_time == self.end_time:
            raise ValidationError(
                {'end_time': 'O horário final deve ser diferente do horário inicial.'}
            )

    @property
    def is_overnight(self):
        return self.start_time > self.end_time


def check_user_access_allowed(user, now=None):
    """
    Valida se o usuário pode acessar o sistema na data/horário atual (Opção A):
    - Superusuários: acesso sempre liberado (proteção contra auto-bloqueio).
    - Usuários sem nenhuma escala cadastrada: acesso livre.
    - Usuários com escala cadastrada: acesso permitido apenas nas datas e faixas de horário
      configuradas no calendário (incluindo turnos noturnos que iniciaram no dia anterior).
    """
    if user is None or not user.is_authenticated:
        return True, ''
    if user.is_superuser:
        return True, ''

    has_any_schedule = UserAccessSchedule.objects.filter(user=user).exists()
    if not has_any_schedule:
        return True, ''

    local_now = timezone.localtime(now) if now is not None else timezone.localtime()
    today = local_now.date()
    yesterday = today - timedelta(days=1)
    current_time = local_now.time()

    # 1) Turnos de hoje
    today_slots = list(UserAccessSchedule.objects.filter(user=user, date=today))
    for slot in today_slots:
        if slot.is_overnight:
            # Ex.: 19:00 às 07:00 -> hoje vale a partir das 19:00
            if current_time >= slot.start_time:
                return True, ''
        else:
            if slot.start_time <= current_time <= slot.end_time:
                return True, ''

    # 2) Turnos noturnos que começaram ontem e terminam hoje (ex.: 19:00 de ontem até 07:00 de hoje)
    yesterday_slots = list(UserAccessSchedule.objects.filter(user=user, date=yesterday))
    for slot in yesterday_slots:
        if slot.is_overnight and current_time <= slot.end_time:
            return True, ''

    if today_slots:
        slots_str = ', '.join(
            f'{s.start_time:%H:%M} às {s.end_time:%H:%M}'
            + (' (dia seg.)' if s.is_overnight else '')
            for s in today_slots
        )
        return (
            False,
            f'Acesso bloqueado fora do horário da sua escala de hoje ({today:%d/%m/%Y}). '
            f'Horários liberados hoje: {slots_str}.',
        )

    # Busca próxima data liberada para informar o colaborador
    next_slot = (
        UserAccessSchedule.objects.filter(user=user, date__gt=today)
        .order_by('date', 'start_time')
        .first()
    )
    if next_slot:
        return (
            False,
            f'Você não possui escala de acesso liberada para hoje ({today:%d/%m/%Y}). '
            f'Próximo acesso previsto: {next_slot.date:%d/%m/%Y} às {next_slot.start_time:%H:%M}.',
        )

    return (
        False,
        f'Você não possui escala de acesso liberada para hoje ({today:%d/%m/%Y}). '
        'Entre em contato com o administrador.',
    )


def get_current_schedule_remaining_seconds(user, now=None):
    """
    Retorna quantos segundos faltam para o fim do turno atual na escala do usuário,
    ou None se o usuário tiver acesso livre (superusuário ou sem escala cadastrada).
    """
    if user is None or not user.is_authenticated or user.is_superuser:
        return None
    if not UserAccessSchedule.objects.filter(user=user).exists():
        return None

    local_now = timezone.localtime(now) if now is not None else timezone.localtime()
    tz = local_now.tzinfo
    today = local_now.date()
    yesterday = today - timedelta(days=1)
    current_time = local_now.time()

    from datetime import datetime

    end_candidates = []

    for slot in UserAccessSchedule.objects.filter(user=user, date=today):
        if slot.is_overnight and current_time >= slot.start_time:
            end_dt = datetime.combine(today + timedelta(days=1), slot.end_time, tzinfo=tz)
            end_candidates.append(end_dt)
        elif not slot.is_overnight and slot.start_time <= current_time <= slot.end_time:
            end_dt = datetime.combine(today, slot.end_time, tzinfo=tz)
            end_candidates.append(end_dt)

    for slot in UserAccessSchedule.objects.filter(user=user, date=yesterday):
        if slot.is_overnight and current_time <= slot.end_time:
            end_dt = datetime.combine(today, slot.end_time, tzinfo=tz)
            end_candidates.append(end_dt)

    if not end_candidates:
        return 0

    furthest_end = max(end_candidates)
    return max(0, int((furthest_end - local_now).total_seconds()))
