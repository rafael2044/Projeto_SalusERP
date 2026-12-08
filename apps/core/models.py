from django.db import models


class SystemAccess(models.Model):
    """
    Model virtual (managed=False) dedicado a centralizar as permissões
    granulares de acesso a páginas/módulos, desacopladas das permissões CRUD.
    """

    class Meta:
        managed = False
        default_permissions = ()
        verbose_name = 'Acesso a Página'
        verbose_name_plural = 'Acessos a Páginas'
        permissions = [
            ('access_materiais_page', 'Pode acessar a página de Materiais'),
            ('access_categorias_page', 'Pode acessar a página de Categorias'),
            ('access_unidades_page', 'Pode acessar a página de Unidades de Medida'),
            ('access_fornecedores_page', 'Pode acessar a página de Fornecedores'),
            ('access_almoxarifados_page', 'Pode acessar a página de Almoxarifados'),
            ('access_setores_page', 'Pode acessar a página de Setores / Centros de Custo'),
            ('access_saldos_page', 'Pode acessar a página de Saldos em Estoque'),
            ('access_inventario_page', 'Pode acessar a página de Inventário'),
            ('access_entrada_materiais_page', 'Pode acessar a página de Entrada de Materiais'),
            ('access_saida_materiais_page', 'Pode acessar a página de Saída de Materiais'),
            ('access_transferencia_materiais_page', 'Pode acessar a página de Transferência de Materiais'),
            ('access_emprestimos_page', 'Pode acessar a página de Empréstimos'),
            ('access_movimentacoes_page', 'Pode acessar a página de Movimentações'),
            ('access_pedidos_page', 'Pode acessar a página de Pedidos / Requisições'),
            ('access_pedidos_compra_page', 'Pode acessar a página de Pedidos de Compra'),
            ('access_atendimento_pedidos_page', 'Pode acessar a página de Atendimento de Pedidos'),
            ('access_relatorios_page', 'Pode acessar a página de Relatórios'),
            ('access_medicamentos_page', 'Pode acessar a página de Medicamentos'),
            ('access_grupos_farmacologicos_page', 'Pode acessar a página de Grupos Farmacológicos'),
            ('access_formas_farmaceuticas_page', 'Pode acessar a página de Formas Farmacêuticas'),
            ('access_epis_page', 'Pode acessar a página de EPIs'),
            ('access_tipos_epi_page', 'Pode acessar a página de Tipos de EPI'),
            ('access_ti_materiais_page', 'Pode acessar a página de Materiais de T.I.'),
            ('access_ti_patrimonio_page', 'Pode acessar a página de Patrimônio / Nº de Série (T.I.)'),
            ('access_ti_tipos_page', 'Pode acessar a página de Tipos de Item de T.I.'),
            ('access_usuarios_page', 'Pode acessar a página de Usuários'),
            ('access_grupos_page', 'Pode acessar a página de Grupos de Acesso'),
        ]
