from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def page_url(context, page_number, page_param='page'):
    """Retorna a querystring atual preservando todos os filtros e atualizando apenas o parâmetro de página."""
    request = context['request']
    query = request.GET.copy()
    query[page_param] = page_number
    return f'?{query.urlencode()}'


@register.simple_tag(takes_context=True)
def per_page_url(context, per_page_value, page_param='page'):
    """Retorna a querystring atual alterando per_page e resetando para a página 1."""
    request = context['request']
    query = request.GET.copy()
    query['per_page'] = per_page_value
    query.pop(page_param, None)
    return f'?{query.urlencode()}'


@register.simple_tag(takes_context=True)
def export_csv_url(context):
    """Retorna a querystring atual preservando filtros e adicionando export=csv."""
    request = context['request']
    query = request.GET.copy()
    query['export'] = 'csv'
    query.pop('page', None)
    return f'?{query.urlencode()}'


@register.simple_tag
def elided_page_range(page_obj, on_each_side=1, on_ends=1):
    """Retorna o intervalo de páginas com reticências usando o método nativo do Django Paginator."""
    return page_obj.paginator.get_elided_page_range(
        number=page_obj.number,
        on_each_side=on_each_side,
        on_ends=on_ends,
    )


@register.inclusion_tag('partials/sort_th.html', takes_context=True)
def sort_th(context, col, label, css_class=''):
    """Renderiza um <th> ordenável preservando filtros ativos e exibindo seta de direção."""
    sort_urls = context.get('sort_urls') or {}
    current_sort = context.get('current_sort', '')
    current_dir = context.get('current_dir', 'asc')
    return {
        'url': sort_urls.get(col, '#'),
        'label': label,
        'css_class': css_class,
        'is_active': current_sort == col,
        'direction': current_dir,
    }
