# SalusERP

Sistema web modular de **Gestão de Estoque, Suprimentos e Operações** desenvolvido em **Python + Django** com interface responsiva em **Bulma CSS 1.0** (tema claro e escuro), projetado com núcleo generalista e perfis complementares para evoluir como ERP hospitalar e corporativo.

## Principais Módulos

- **Dashboard Gerencial:** KPIs executivos, alertas acionáveis (lotes vencidos/a vencer, estoque crítico, empréstimos em atraso, pedidos pendentes) e gráficos interativos via Chart.js.
- **Cadastros Base:** Materiais (com foto, SKU, código de barras, conversões de embalagem e rastreabilidade por categoria), Categorias, Unidades de Medida dinâmicas, Fornecedores, Almoxarifados e Setores / Centros de Custo (com controle de dias/horários permitidos para pedidos e bloqueio rápido).
- **Movimentações e Suprimentos:**
  - **Entradas:** Sem Pedido, Por Pedido de Compra (com cadastro rápido de itens avulsos), Doação e Empréstimo (com vínculo a devolução e recálculo de Custo Médio Ponderado).
  - **Saídas:** Setor / Centro de Custo, Colaborador, Doação e Empréstimo (com painel dedicado de empréstimos, previsão de devolução e baixa/devolução de patrimônio de T.I.).
  - **Transferências entre Almoxarifados**, **Pedidos Internos** (com atendimento parcial/múltiplo FEFO) e **Pedidos de Compra**.
  - **Inventário Físico:** por Almoxarifado, por Categoria ou Geral, com bloqueio automático de movimentações/pedidos, opção de contagem cega, folha impressa, ajustes automáticos e reversão segura.
  - **Impressão:** comprovantes de Entrada, Saída, Transferência, Pedido Interno, Pedido de Compra e Folha de Inventário otimizados para `@media print`.
- **Cadastros Complementares Modulares:**
  - **Farmácia:** Medicamentos, Grupos Farmacológicos e Formas Farmacêuticas.
  - **Segurança (EPI):** Perfis de EPI, CA/validade e Tipos de EPI.
  - **T.I. e Patrimônio:** Materiais de T.I., controle individual por Nº de Série / Patrimônio e histórico de movimentação.
- **Relatórios e Consultas:** Saldos em estoque (com filtro por validade e ordenação clicável em todas as colunas), histórico completo de movimentações e relatórios com exportação CSV.
- **Acessos e Segurança:** Permissões granulares por página e por ação (CRUD), Grupos de Acesso, **Calendário de Escala de Acesso por Usuário** (com suporte a turnos noturnos 12×36, importação/exportação CSV por CPF), proteção contra força bruta no login e expiração de sessão com contador regressivo.

## Stack Tecnológica

- **Backend:** Python 3, Django 6.1, SQLite (desenvolvimento)
- **Frontend:** Django Templates, Bulma CSS 1.0.2, Chart.js 4, Vanilla JS (sem build step)

## Instalação e Execução Local

```bash
# 1. Crie e ative o ambiente virtual
python3 -m venv .venv
source .venv/bin/activate

# 2. Instale as dependências
pip install -r requirements.txt

# 3. Aplique as migrações
python manage.py migrate

# 4. Crie o usuário administrador
python manage.py createsuperuser

# 5. Execute o servidor de desenvolvimento
python manage.py runserver
```

Acesse em `http://127.0.0.1:8000/`.

## Testes Automatizados

```bash
python manage.py test
```
