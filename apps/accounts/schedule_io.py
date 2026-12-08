import csv
import io
import unicodedata
from datetime import date, datetime, time as dt_time

from django.db import transaction
from django.http import HttpResponse

from .models import UserAccessSchedule, UserProfile, format_cpf, normalize_cpf


def _norm_header(name):
    text = unicodedata.normalize('NFKD', str(name or '')).encode('ascii', 'ignore').decode('ascii')
    return text.strip().lower().replace(' ', '_')


def _parse_date(raw):
    val = (raw or '').strip()
    for fmt in ('%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y'):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            continue
    return None


def _parse_time(raw):
    val = (raw or '').strip()
    for fmt in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.strptime(val, fmt).time().replace(second=0, microsecond=0)
        except ValueError:
            continue
    return None


def _decode_csv_bytes(raw_bytes):
    for encoding in ('utf-8-sig', 'utf-8', 'latin-1'):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode('latin-1', errors='replace')


def import_schedules_from_csv(uploaded_file, replace_existing=True):
    """
    Importa escalas de acesso a partir de um arquivo CSV.
    Colunas esperadas: cpf;data;hora_inicio;hora_fim;observacao (observacao opcional).
    Retorna dicionário com contadores e lista de erros por linha.
    """
    raw_bytes = uploaded_file.read()
    text = _decode_csv_bytes(raw_bytes)
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return {
            'imported_count': 0,
            'users_count': 0,
            'dates_count': 0,
            'errors': [{'line': 1, 'message': 'O arquivo CSV está vazio.'}],
        }

    # Auto-detecta delimitador entre ';' e ','
    header_line = lines[0]
    delimiter = ';' if header_line.count(';') >= header_line.count(',') else ','

    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        return {
            'imported_count': 0,
            'users_count': 0,
            'dates_count': 0,
            'errors': [{'line': 1, 'message': 'Cabeçalho do CSV não encontrado.'}],
        }

    # Mapeia cabeçalhos normalizados -> nome original
    header_map = {_norm_header(fn): fn for fn in reader.fieldnames if fn is not None}
    required_cols = ('cpf', 'data', 'hora_inicio', 'hora_fim')
    missing = [c for c in required_cols if c not in header_map]
    if missing:
        return {
            'imported_count': 0,
            'users_count': 0,
            'dates_count': 0,
            'errors': [
                {
                    'line': 1,
                    'message': (
                        f'Coluna(s) obrigatória(s) ausente(s) no cabeçalho: {", ".join(missing)}. '
                        'Use o formato: cpf;data;hora_inicio;hora_fim;observacao'
                    ),
                }
            ],
        }

    # Carrega todos os perfis com CPF em memória para lookup O(1)
    profiles_by_cpf = {
        p.cpf: p.user
        for p in UserProfile.objects.filter(cpf__isnull=False)
        .exclude(cpf='')
        .select_related('user')
    }

    parsed_rows = []
    errors = []

    for line_num, row in enumerate(reader, start=2):
        # Ignora linhas completamente em branco
        if not any((v or '').strip() for v in row.values()):
            continue

        raw_cpf = row.get(header_map['cpf'], '')
        raw_date = row.get(header_map['data'], '')
        raw_start = row.get(header_map['hora_inicio'], '')
        raw_end = row.get(header_map['hora_fim'], '')
        raw_notes = row.get(header_map.get('observacao', ''), '') if 'observacao' in header_map else ''

        clean_cpf = normalize_cpf(raw_cpf)
        if not clean_cpf:
            errors.append({'line': line_num, 'message': 'CPF não informado.'})
            continue
        user = profiles_by_cpf.get(clean_cpf)
        if user is None:
            errors.append(
                {
                    'line': line_num,
                    'message': f'Nenhum usuário cadastrado com o CPF "{format_cpf(clean_cpf) or raw_cpf}".',
                }
            )
            continue

        sched_date = _parse_date(raw_date)
        if sched_date is None:
            errors.append(
                {
                    'line': line_num,
                    'message': f'Data inválida "{raw_date}". Use DD/MM/AAAA ou AAAA-MM-DD.',
                }
            )
            continue

        start_t = _parse_time(raw_start)
        end_t = _parse_time(raw_end)
        if start_t is None or end_t is None:
            errors.append(
                {
                    'line': line_num,
                    'message': f'Horário inválido ("{raw_start}" às "{raw_end}"). Use HH:MM.',
                }
            )
            continue

        if start_t == end_t:
            errors.append(
                {
                    'line': line_num,
                    'message': 'Horário inicial e final não podem ser iguais.',
                }
            )
            continue

        parsed_rows.append(
            (user, sched_date, start_t, end_t, (raw_notes or '').strip()[:120])
        )

    affected_user_ids = set()
    affected_user_dates = set()
    imported_count = 0

    if parsed_rows:
        with transaction.atomic():
            if replace_existing:
                for user, sched_date, _, _, _ in parsed_rows:
                    affected_user_dates.add((user.pk, sched_date))
                for uid, dt in affected_user_dates:
                    UserAccessSchedule.objects.filter(user_id=uid, date=dt).delete()

            for user, sched_date, start_t, end_t, notes in parsed_rows:
                UserAccessSchedule.objects.update_or_create(
                    user=user,
                    date=sched_date,
                    start_time=start_t,
                    end_time=end_t,
                    defaults={'notes': notes},
                )
                affected_user_ids.add(user.pk)
                affected_user_dates.add((user.pk, sched_date))
                imported_count += 1

    return {
        'imported_count': imported_count,
        'users_count': len(affected_user_ids),
        'dates_count': len(affected_user_dates),
        'errors': errors,
    }


def export_schedules_to_csv(queryset, filename='escalas_acesso.csv'):
    """Exporta um queryset de UserAccessSchedule em CSV (UTF-8 BOM, separador ';')."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    response.write('\ufeff')  # BOM para abrir corretamente acentos no Excel

    writer = csv.writer(response, delimiter=';')
    writer.writerow(['cpf', 'usuario', 'nome', 'data', 'hora_inicio', 'hora_fim', 'observacao'])

    for sched in queryset.select_related('user', 'user__profile').order_by(
        'user__username', 'date', 'start_time'
    ):
        profile = getattr(sched.user, 'profile', None)
        cpf_str = profile.formatted_cpf if profile and profile.cpf else ''
        writer.writerow(
            [
                cpf_str,
                sched.user.username,
                sched.user.get_full_name() or sched.user.username,
                sched.date.strftime('%d/%m/%Y'),
                sched.start_time.strftime('%H:%M'),
                sched.end_time.strftime('%H:%M'),
                sched.notes,
            ]
        )

    return response


def generate_schedule_template_csv():
    """Gera uma planilha modelo CSV pronta para importação de escalas."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="modelo_escala_colaboradores.csv"'
    response.write('\ufeff')

    writer = csv.writer(response, delimiter=';')
    writer.writerow(['cpf', 'data', 'hora_inicio', 'hora_fim', 'observacao'])
    today = date.today()
    d1 = today.strftime('%d/%m/%Y')
    writer.writerow(['000.000.000-00', d1, '07:00', '12:00', 'Manhã'])
    writer.writerow(['000.000.000-00', d1, '14:00', '18:00', 'Tarde'])
    writer.writerow(['000.000.000-00', d1, '19:00', '07:00', 'Plantão Noturno'])
    return response
