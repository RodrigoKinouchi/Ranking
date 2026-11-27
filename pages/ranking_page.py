"""Renderização da página de classificação por temporada."""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import pdfplumber
import plotly.express as px
import plotly.graph_objs as go
import streamlit as st
from PIL import Image

from gain_loss_core import (
    carregar_gain_loss_2026,
    dataframe_registros,
    metricas_piloto,
    ranking_medio_gl_corrida,
    ranking_medio_gl_volta1,
    ranking_pista_gl_corrida,
    ranking_pista_gl_volta1,
    tabela_piloto_por_etapa,
)
from ranking_core import (
    carregar_imagem_piloto,
    carregar_ignorar_qualifying,
    colunas_protegidas_descarte,
    detectar_ultima_corrida,
    exportar_ranking_excel,
    extrair_qualifying_pdf,
    normalizar_pdf_stockcar_2026,
    normalizar_pilotos_qualifying,
    strip_cell_header,
)
from season_config import SeasonConfig, cor_equipe_2026

logger = logging.getLogger(__name__)


def _exibir_dataframe(df, **kwargs):
    """Exibe tabela com largura proporcional ao conteúdo (não estica na página)."""
    kwargs.setdefault("use_container_width", False)
    st.dataframe(df, **kwargs)


# Cores pessoais dos pilotos destacados nas tabelas (alinhado a colorir_piloto).
PILOTO_CORES_DESTAQUE: dict[str, str] = {
    "Gabriel Casagrande": "purple",
    "Lucas Foresti": "gray",
    "Cesar Ramos": "yellow",
    "Thiago Camilo": "red",
    "Helio Castroneves": "green",
    "Renan Guerra": "#89CFF0",
}

_PIZZA_BORDA = dict(color="#0e1117", width=1.5)
# Domínio do donut (paper); título e total ficam no centro desse intervalo.
_PIZZA_DOMAIN_X = (0.0, 0.70)


def _mapa_cor_piloto(df: pd.DataFrame) -> dict[str, str]:
    """Piloto → cor: destaque pessoal, senão cor da equipe, senão cinza."""
    mapa: dict[str, str] = {}
    if "Piloto" not in df.columns or "Equipe" not in df.columns:
        return mapa
    pares = df.drop_duplicates("Piloto")[["Piloto", "Equipe"]]
    for _, row in pares.iterrows():
        piloto = str(row["Piloto"])
        if piloto in PILOTO_CORES_DESTAQUE:
            mapa[piloto] = PILOTO_CORES_DESTAQUE[piloto]
        else:
            mapa[piloto] = cor_equipe_2026(row["Equipe"])
    return mapa


def _cor_texto_contraste(cor: str) -> str:
    """Preto em fundos claros, branco em fundos escuros."""
    from matplotlib.colors import to_rgb

    try:
        r, g, b = to_rgb(cor)
    except ValueError:
        return "#FFFFFF"
    luminancia = 0.299 * r + 0.587 * g + 0.114 * b
    return "#111111" if luminancia > 0.55 else "#FFFFFF"


def _aplicar_divisoria_pizza(fig) -> None:
    """Linha fina entre fatias (tema escuro)."""
    fig.update_traces(marker=dict(line=_PIZZA_BORDA))


def _exibir_piloto_com_vitorias(piloto: str, vitorias: int, *, width: int = 150) -> None:
    """Foto circular com badge cinza arredondado mostrando a quantidade de vitórias."""
    from html import escape

    uri = carregar_imagem_piloto(piloto)
    nome = escape(str(piloto))
    qtd = int(vitorias)
    st.markdown(
        f"""
<div style="text-align:center; width:{width}px; margin:0 auto 0.75rem auto;">
  <div style="position:relative; display:inline-block; width:{width}px;">
    <div style="
      position:absolute;
      top:-8px;
      left:50%;
      transform:translateX(-50%);
      background:#9ca3af;
      color:#111111;
      font-weight:700;
      font-size:0.95rem;
      line-height:1.2;
      padding:3px 12px;
      border-radius:10px;
      border:1px solid #6b7280;
      z-index:2;
      min-width:1.75rem;
      box-sizing:border-box;
    ">{qtd}</div>
    <img src="{uri}" alt="{nome}" width="{width}" height="{width}"
         style="width:{width}px; height:{width}px; border-radius:50%;
                object-fit:cover; display:block;" />
  </div>
  <div style="margin-top:0.45rem; color:#cbd5e1; font-size:0.9rem;">{nome}</div>
</div>
        """,
        unsafe_allow_html=True,
    )


def _fig_pizza_vitorias_piloto(
    vitorias: dict[str, int],
    *,
    titulo: str,
    mapa_cores: dict[str, str],
    col_valores: str = "Vitórias",
):
    """Donut de vitórias por piloto com cor estável, borda e total no centro."""
    data = (
        pd.DataFrame(
            {
                "Piloto": list(vitorias.keys()),
                col_valores: list(vitorias.values()),
            }
        )
        .sort_values(by=col_valores, ascending=False)
        .reset_index(drop=True)
    )
    total = int(data[col_valores].sum())
    ordem_pilotos = data["Piloto"].tolist()
    cores = {p: mapa_cores.get(p, "lightgray") for p in ordem_pilotos}
    cores_texto = [_cor_texto_contraste(cores[p]) for p in ordem_pilotos]
    centro_x = (_PIZZA_DOMAIN_X[0] + _PIZZA_DOMAIN_X[1]) / 2

    fig = px.pie(
        data,
        names="Piloto",
        values=col_valores,
        title=titulo,
        hole=0.38,
        color="Piloto",
        color_discrete_map=cores,
        category_orders={"Piloto": ordem_pilotos},
    )
    _aplicar_divisoria_pizza(fig)
    fig.update_traces(
        textinfo="percent",
        textposition="inside",
        insidetextorientation="horizontal",
        textfont=dict(color=cores_texto, size=13),
        domain=dict(x=list(_PIZZA_DOMAIN_X), y=[0.05, 0.92]),
        hovertemplate=(
            "<b>%{label}</b><br>"
            f"{col_valores}: %{{value}}<br>"
            "%{percent}<extra></extra>"
        ),
    )
    fig.update_layout(
        title=dict(
            text=titulo,
            x=centro_x,
            xanchor="center",
            y=0.98,
            yanchor="top",
        ),
        showlegend=True,
        legend_title_text="Pilotos",
        legend=dict(
            orientation="v",
            yanchor="middle",
            y=0.5,
            xanchor="left",
            x=_PIZZA_DOMAIN_X[1] + 0.03,
            font=dict(size=12),
        ),
        margin=dict(t=55, b=30, l=20, r=40),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        annotations=[
            dict(
                text=f"<b>{total}</b><br>vitórias",
                x=centro_x,
                y=0.48,
                xref="paper",
                yref="paper",
                font=dict(size=16, color="#e2e8f0"),
                showarrow=False,
                align="center",
            )
        ],
    )
    return fig


def _assinatura_arquivos_gain_loss(pasta: str) -> tuple[tuple[str, float], ...]:
    """Mtimes dos arquivos da pasta — invalida o cache quando o CSV/PDF muda."""
    root = Path(pasta)
    if not root.is_dir():
        return ()
    itens: list[tuple[str, float]] = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".csv", ".pdf", ".xlsx"}:
            itens.append((p.name, p.stat().st_mtime))
    return tuple(itens)


@st.cache_data(show_spinner="Carregando dados de Gain/Loss…")
def _carregar_df_gain_loss_cached(
    pasta: str,
    mapa_items: tuple[tuple[int, str], ...],
    _assinatura: tuple[tuple[str, float], ...] = (),
) -> pd.DataFrame:
    """Cacheia o parse pesado de PDFs/CSVs (invalida se arquivos mudarem)."""
    regs = carregar_gain_loss_2026(pasta, mapa_numeral_piloto=dict(mapa_items))
    return dataframe_registros(regs)


def _painel_metricas_gain_loss(mets: dict) -> None:
    """Cards no estilo do print: cinza claro, borda escura, texto centralizado."""
    st.markdown(
        """
<style>
.gl-metrics-wrap {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 0.85rem;
  margin: 0.5rem 0 1.2rem 0;
}
@media (max-width: 1100px) {
  .gl-metrics-wrap { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 640px) {
  .gl-metrics-wrap { grid-template-columns: 1fr; }
}
.gl-metric-card {
  background: #e6e6e6;
  border: 2px solid #2b2b2b;
  border-radius: 14px;
  padding: 1rem 1.1rem 1.15rem 1.1rem;
  text-align: center;
  min-height: 96px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
}
.gl-metric-card .gl-label {
  font-size: 0.95rem;
  color: #111111;
  margin-bottom: 0.55rem;
  line-height: 1.2;
  font-weight: 500;
}
.gl-metric-card .gl-value {
  font-size: 1.7rem;
  font-weight: 700;
  color: #111111;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}
.gl-metric-card .gl-value.gl-pos { color: #1b7f3a; }
.gl-metric-card .gl-value.gl-neg { color: #c62828; }
</style>
        """,
        unsafe_allow_html=True,
    )

    def _fmt(v):
        if v is None:
            return "N/A"
        return f"{v:.2f}"

    def _cls_gl(v, is_gl: bool) -> str:
        if not is_gl or v is None:
            return ""
        if v > 0:
            return "gl-pos"
        if v < 0:
            return "gl-neg"
        return ""

    cards = [
        ("Média largada Sprint", mets["Média largada Sprint"], False),
        ("Média G/L corrida Sprint", mets["Média G/L corrida Sprint"], True),
        ("Média largada Principal", mets["Média largada Principal"], False),
        ("Média G/L corrida Principal", mets["Média G/L corrida Principal"], True),
        ("Média G/L 1ª volta", mets["Média G/L 1ª volta"], True),
    ]
    html = ['<div class="gl-metrics-wrap">']
    for label, value, is_gl in cards:
        cls = _cls_gl(value, is_gl)
        cls_attr = f" {cls}" if cls else ""
        html.append(
            "<div class='gl-metric-card'>"
            f"<div class='gl-label'>{label}</div>"
            f"<div class='gl-value{cls_attr}'>{_fmt(value)}</div>"
            "</div>"
        )
    html.append("</div>")
    st.markdown("".join(html), unsafe_allow_html=True)


def render_season_page(config: SeasonConfig) -> None:
    MODO_COLUNAS_2026 = config.modo_colunas_2026
    CFG_PDF_2026 = {"formato_novo": config.formato_pdf_novo}

    # Carregando uma imagem
    image = Image.open('images/capa.png')

    # Inserindo a imagem na página utilizando os comandos do stremalit
    st.image(image, use_container_width=True)
    st.write("<div align='center'><h2><i>Classificação by:Amattheis</i></h2></div>",
             unsafe_allow_html=True)
    st.write("")


    # Abre o PDF
    with pdfplumber.open(config.tabela_pdf) as pdf:
        pagina = pdf.pages[0]
        tabelas = pagina.extract_tables()

        if not tabelas:
            st.error("Nenhuma tabela encontrada na primeira página do PDF.")
            st.stop()

        raw_headers = tabelas[0][0]
        df = pd.DataFrame(tabelas[0][1:], columns=raw_headers)

    CFG_PDF_2026["formato_novo"] = bool(MODO_COLUNAS_2026)

    novo_cabecalho = ["Posição", "Numeral", "Piloto", "Equipe", "Modelo",
                      "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15",
                      "16", "17", "18", "19", "20", "21", "Descarte", "22", "23", "Soma"]

    if CFG_PDF_2026["formato_novo"]:
        df = normalizar_pdf_stockcar_2026(df)
    else:
        if len(df.columns) <= len(novo_cabecalho):
            df.columns = novo_cabecalho[:len(df.columns)]
        else:
            extras = [f"extra_{i}" for i in range(1, len(df.columns) - len(novo_cabecalho) + 1)]
            df.columns = novo_cabecalho + extras

        novas_colunas = ['Posição', 'Numeral', 'Piloto', 'Equipe', 'Modelo', 'Soma', "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15",
                         "16", "17", "18", "19", "20", "21", "22", "23", "Descarte"] + \
            [col for col in df.columns if col not in ['Posição', 'Numeral', 'Piloto', 'Equipe', 'Modelo', 'Soma', "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15",
                                                      "16", "17", "18", "19", "20", "21", "22", "23", "Descarte"]]

        colunas_existentes_na_ordem = [col for col in novas_colunas if col in df.columns]
        df = df[colunas_existentes_na_ordem]

    df = df.drop(index=0)
    df["Piloto"] = df["Piloto"].str.title()
    df["Equipe"] = df["Equipe"].str.title()

    # Colunas extras do PDF (ex.: layout além do cabeçalho fixo). Não exibir nem usar em estatísticas.
    colunas_extras_pdf = [c for c in df.columns if str(c).startswith("extra_")]
    df = df.drop(columns=colunas_extras_pdf, errors="ignore")

    if CFG_PDF_2026["formato_novo"]:
        _digit_meta = sorted([c for c in df.columns if str(c).isdigit()], key=int)
        _poles_meta = sorted(
            [c for c in df.columns if str(c).startswith("pole_")],
            key=lambda x: int(str(x).split("_")[1]),
        )
        novas_colunas = (
            ["Posição", "Numeral", "Piloto", "Equipe", "Modelo", "Soma"]
            + _digit_meta
            + _poles_meta
            + ([c for c in ("Descarte",) if c in df.columns])
        )

    modelo_map = {
        'Q': 'Mitsubishi',
        'A': 'Chevrolet',
        'S': 'Toyota'
    }

    # Substitui os códigos pela montadora
    df['Modelo'] = df['Modelo'].map(modelo_map)


    def _ultimo_indice_coluna_pdf_2026(numero_ultima_corrida: int) -> int:
        """
        Número da última corrida disputada no campeonato (1ª, 2ª, …) → maior índice de
        coluna usado no PDF (blocos pole + sprint + principal). Automatiza o que antes
        era “somar +2, +3…” no input.
        """
        if numero_ultima_corrida <= 0:
            return 0
        pares_completos = numero_ultima_corrida // 2
        resto = numero_ultima_corrida % 2
        return 3 * pares_completos + (2 if resto == 1 else 0)


    # Input do usuário para a última corrida (default: PDF + config da temporada)
    _default_corrida = max(
        detectar_ultima_corrida(df, fallback=config.default_ultima_corrida),
        config.default_ultima_corrida,
    )
    ultima_corrida = st.number_input(
        config.ultima_corrida_label,
        min_value=1,
        max_value=24,
        value=int(_default_corrida),
        step=1,
    )

    # Colunas numéricas do PDF usadas no processamento (2026: layout novo = só corridas "1"…"n"; antigo = blocos pole+sprint+principal)
    if MODO_COLUNAS_2026 and CFG_PDF_2026.get("formato_novo"):
        corridas_no_pdf = sorted([int(c) for c in df.columns if str(c).isdigit()])
        max_pdf = max(corridas_no_pdf) if corridas_no_pdf else 0
        ultima_efetiva = min(ultima_corrida, max_pdf) if max_pdf else ultima_corrida
        colunas_corridas_nomes = [
            str(i) for i in range(1, ultima_efetiva + 1) if str(i) in df.columns
        ]
    elif MODO_COLUNAS_2026:
        _limite_col_pdf = _ultimo_indice_coluna_pdf_2026(ultima_corrida)
        colunas_corridas_nomes = [str(i) for i in range(1, _limite_col_pdf + 1)]
    else:
        colunas_corridas_nomes = [str(i) for i in range(1, ultima_corrida + 1)]
    colunas_corridas_nomes = [col for col in colunas_corridas_nomes if col != "Descarte"]

    for _c_pad in colunas_corridas_nomes:
        if _c_pad not in df.columns:
            df[_c_pad] = pd.NA


    def _indice_limite_colunas_pdf() -> int:
        """Maior índice de coluna numérica considerado (alinha 2025 e 2026)."""
        if CFG_PDF_2026.get("formato_novo"):
            digs = [int(c) for c in df.columns if str(c).isdigit()]
            return max(digs) if digs else ultima_corrida
        if MODO_COLUNAS_2026:
            return _ultimo_indice_coluna_pdf_2026(ultima_corrida)
        return ultima_corrida


    def _colunas_pole_pdf() -> set[str]:
        """Colunas de pole: PDF 2026 novo → pole_*; PDF 2026 antigo → índices 1, 4, 7, …"""
        if not MODO_COLUNAS_2026:
            return set()
        if CFG_PDF_2026.get("formato_novo"):
            return {c for c in df.columns if str(c).startswith("pole_")}
        m = _indice_limite_colunas_pdf()
        return {str(1 + 3 * k) for k in range(m + 1) if (1 + 3 * k) <= m}


    def _colunas_pole_lista() -> list[str]:
        """Lista ordenada pole_1, pole_2, …"""
        return sorted(
            [c for c in df.columns if str(c).startswith("pole_")],
            key=lambda x: int(str(x).split("_")[1]) if "_" in str(x) else 0,
        )


    def _num_corridas_logico() -> int:
        """Número de corridas (sprint/principal) no campeonato; no 2026 = valor do input."""
        return ultima_corrida


    def _coluna_pdf_para_corrida_logica(n_logico: int) -> str:
        """Corrida 1,2,3,… (ordem real) → nome da coluna no PDF (ex.: 2,3,5,6 ou '1','2' no layout novo)."""
        if not MODO_COLUNAS_2026:
            return str(n_logico)
        if CFG_PDF_2026.get("formato_novo"):
            return str(n_logico)
        w = (n_logico - 1) // 2
        if n_logico % 2 == 1:
            return str(2 + 3 * w)
        return str(3 + 3 * w)


    # Substitui "." (etapas futuras) por NaN
    df[colunas_corridas_nomes] = df[colunas_corridas_nomes].replace(".", pd.NA)

    # Criar o DataFrame para contabilizar os motivos de abandono
    df_abandonos = pd.DataFrame(columns=["Piloto", "NC", "EXC", "DSC", "NP"])
    abandonos_data = []
    df_cortez = df

    for _, row in df.iterrows():
        piloto = row['Piloto']
    
        # Inicializa contadores
        nc_count = 0
        exc_count = 0
        dsc_count = 0
        np_count = 0

        for col in colunas_corridas_nomes:
            if col in row.index:
                score = row[col]
                if pd.isna(score):
                    np_count += 1
                    continue

                score_texto = str(score).strip().upper()

                if score_texto == "NC":
                    nc_count += 1
                elif score_texto == "EXC":
                    exc_count += 1
                elif score_texto == "DSC":
                    dsc_count += 1
                elif score_texto in ["", "NP", "."]:
                    np_count += 1

        abandonos_data.append({
            "Piloto": piloto,
            "NC": nc_count,
            "EXC": exc_count,
            "DSC": dsc_count,
            "NP": np_count
        })

    df_abandonos = pd.DataFrame(abandonos_data)
    df_original_para_descartes = df.copy()

    # Substituições para facilitar os cálculos
    df[colunas_corridas_nomes] = df[colunas_corridas_nomes].replace({
        "NC": 0,         # NC conta como zero ponto
        "DSC": pd.NA,    # DSC desconsidera da pontuação
        "EXC": pd.NA     # EXC também
    })

    # Converte os valores para numérico (forçando NaN onde necessário)
    df[colunas_corridas_nomes] = df[colunas_corridas_nomes].apply(
        pd.to_numeric, errors='coerce'
    )

    # Calcula o descarte das duas menores pontuações válidas
    # Primeiro, cria um dicionário para identificar quais colunas eram DSC no DataFrame original
    dsc_por_indice = {}  # índice -> conjunto de colunas que eram DSC

    for idx, row_original in df_original_para_descartes.iterrows():
        colunas_dsc = set()
    
        for col in colunas_corridas_nomes:
            if col in row_original.index:
                valor = row_original[col]
                # Verifica se era DSC
                if isinstance(valor, str) and valor.strip().upper() == "DSC":
                    colunas_dsc.add(col)
    
        dsc_por_indice[idx] = colunas_dsc

    # Última corrida que entra no recorte (PDF novo: só etapas já existentes na tabela)
    _u_descarte_limite = ultima_corrida
    if MODO_COLUNAS_2026 and CFG_PDF_2026.get("formato_novo") and colunas_corridas_nomes:
        _u_descarte_limite = max(int(c) for c in colunas_corridas_nomes)

    n_descartes = config.n_descartes
    colunas_protegidas = colunas_protegidas_descarte(
        endurance_etapas=config.endurance_etapas,
        proteger_ultimas_concluidas=config.proteger_ultimas_concluidas,
        ultima_corrida=_u_descarte_limite,
        total_corridas_ano=config.total_corridas_ano,
        coluna_fn=_coluna_pdf_para_corrida_logica,
    )

    def calcular_descarte(row):
        row_idx = row.name
        colunas_dsc = dsc_por_indice.get(row_idx, set())
        pontuacoes_com_coluna = []

        for col in colunas_corridas_nomes:
            if col not in row.index:
                continue
            if col in colunas_dsc or col in colunas_protegidas:
                continue
            valor_numeric = pd.to_numeric(row[col], errors='coerce')
            if pd.notna(valor_numeric) and valor_numeric >= 0:
                pontuacoes_com_coluna.append((valor_numeric, col))

        if len(pontuacoes_com_coluna) < n_descartes:
            return sum(v for v, _ in pontuacoes_com_coluna) if pontuacoes_com_coluna else 0

        pontuacoes_com_coluna.sort(key=lambda x: x[0])
        return sum(valor for valor, _ in pontuacoes_com_coluna[:n_descartes])

    # Aplicando a função de descarte ANTES de substituir NaN por 0
    df['Descarte'] = df.apply(calcular_descarte, axis=1)
    df['Descarte'] = df['Descarte'].round(0).astype(int)

    # Substitui NaN restantes por 0 para soma
    df[colunas_corridas_nomes] = df[colunas_corridas_nomes].fillna(0)

    colunas_pole_vals = _colunas_pole_lista() if CFG_PDF_2026.get("formato_novo") else []
    for _pc in colunas_pole_vals:
        if _pc not in df.columns:
            df[_pc] = 0
    if colunas_pole_vals:
        df[colunas_pole_vals] = df[colunas_pole_vals].replace({".": pd.NA, "": pd.NA})
        df[colunas_pole_vals] = df[colunas_pole_vals].apply(
            pd.to_numeric, errors="coerce"
        ).fillna(0)

    # Soma de todas as pontuações usando os nomes das colunas (+ bônus de pole no PDF 2026 novo)
    # Garante que só estamos somando colunas que realmente existem e são corridas (não "Descarte")
    colunas_corridas_validas = [col for col in colunas_corridas_nomes if col in df.columns and col != "Descarte"]
    _cols_soma_total = colunas_corridas_validas + colunas_pole_vals
    df['Soma'] = df[_cols_soma_total].sum(axis=1).round(0).astype(int)

    # Subtrai o descarte da soma total para obter a pontuação final
    #df['Soma'] = (df['Soma'] - df['Descarte']).round(0).astype(int)

    # Garante que o tipo é numérico inteiro (evita erros em plotagens e análises futuras)
    df[colunas_corridas_nomes] = df[colunas_corridas_nomes].astype(int)
    if colunas_pole_vals:
        df[colunas_pole_vals] = df[colunas_pole_vals].round(0).astype(int)


    pontuacao_sprint = {
        1: 55, 2: 50, 3: 46, 4: 42, 5: 38, 6: 36, 7: 34, 8: 32, 9: 30, 10: 28,
        11: 26, 12: 24, 13: 22, 14: 20, 15: 18, 16: 16, 17: 14, 18: 13, 19: 12, 20: 11,
        21: 10, 22: 9, 23: 8, 24: 7, 25: 6, 26: 5, 27: 4, 28: 3, 29: 2, 30: 1,
        31: 0, 32: 0, 33: 0, 34: 0
    }

    pontuacao_principal = {
        1: 80, 2: 74, 3: 69, 4: 64, 5: 59, 6: 55, 7: 51, 8: 47, 9: 43, 10: 40,
        11: 37, 12: 34, 13: 31, 14: 28, 15: 25, 16: 22, 17: 19, 18: 17, 19: 15, 20: 13,
        21: 12, 22: 11, 23: 10, 24: 9, 25: 8, 26: 7, 27: 6, 28: 5, 29: 4, 30: 3,
        31: 0, 32: 0, 33: 0, 34: 0
    }

    # Colunas de corrida sem hardcode de posição no DataFrame.
    colunas_corridas = [col for col in colunas_corridas_nomes if col in df.columns]

    # Regra: corridas ímpares = sprint, pares = principal (2025).
    # 2026 layout novo: colunas "1","2",… = ordem real das etapas.
    # 2026 layout antigo: sprint nas colunas 2,5,8,… e principal em 3,6,9,… (após colunas de pole).
    corridas_sprint = [col for col in colunas_corridas if int(col) % 2 != 0]
    corridas_principal = [col for col in colunas_corridas if int(col) % 2 == 0]
    if MODO_COLUNAS_2026 and CFG_PDF_2026.get("formato_novo"):
        corridas_sprint = [c for c in colunas_corridas if int(c) % 2 != 0]
        corridas_principal = [c for c in colunas_corridas if int(c) % 2 == 0]
    elif MODO_COLUNAS_2026:
        m = _indice_limite_colunas_pdf()
        corridas_sprint = [
            str(2 + 3 * k)
            for k in range(24)
            if (2 + 3 * k) <= m and str(2 + 3 * k) in df.columns
        ]
        corridas_principal = [
            str(3 + 3 * k)
            for k in range(24)
            if (3 + 3 * k) <= m and str(3 + 3 * k) in df.columns
        ]

    # Detecta o valor de vitória por coluna dinamicamente.
    valores_vitoria_por_coluna = {}
    for col in corridas_sprint + corridas_principal:
        serie_numerica = pd.to_numeric(df[col], errors='coerce')
        max_coluna = serie_numerica.max()
        valores_vitoria_por_coluna[col] = max_coluna if pd.notna(max_coluna) else 0

    # Função para calcular a soma das pontuações por tipo de corrida (Sprint ou Principal)


    def calcular_ranking(tipo_corrida, colunas_corridas):
        # Copiar o DataFrame original com as colunas necessárias
        df_rank = df[['Piloto', 'Equipe'] + colunas_corridas].copy()

        # Converter os valores das colunas de corridas para numérico, forçando erros para NaN
        df_rank[colunas_corridas] = df_rank[colunas_corridas].apply(
            pd.to_numeric, errors='coerce')

        # Calcular a soma das pontuações por piloto
        df_rank['Soma'] = df_rank[colunas_corridas].sum(axis=1)

        # Ordenar pelo total da soma de forma decrescente
        df_rank = df_rank.sort_values(by='Soma', ascending=False)

        # Recalcular a posição (ranking) com base na soma
        df_rank['Posição'] = df_rank['Soma'].rank(
            ascending=False, method='min').astype(int)

        # Selecionar as colunas desejadas para exibir
        df_rank = df_rank[['Posição', 'Piloto', 'Equipe', 'Soma']]

        # Exibir o ranking calculado
        return df_rank


    # === Contar vitórias ===
    vitorias_sprint = {}
    vitorias_principal = {}
    vitorias_gerais = {}

    vitorias_sprint_equipes = {}
    vitorias_principal_equipes = {}


    for _, row in df.iterrows():
        piloto = row['Piloto']
        equipe = row['Equipe']

        sprint_vitorias = 0
        principal_vitorias = 0

        for col in corridas_sprint:
            if pd.to_numeric(row[col], errors='coerce') == valores_vitoria_por_coluna[col]:
                sprint_vitorias += 1

        for col in corridas_principal:
            if pd.to_numeric(row[col], errors='coerce') == valores_vitoria_por_coluna[col]:
                principal_vitorias += 1

        total_vitorias = sprint_vitorias + principal_vitorias

        vitorias_sprint[piloto] = sprint_vitorias
        vitorias_principal[piloto] = principal_vitorias
        vitorias_gerais[piloto] = total_vitorias

        vitorias_sprint_equipes[equipe] = vitorias_sprint_equipes.get(equipe, 0) + sprint_vitorias
        vitorias_principal_equipes[equipe] = vitorias_principal_equipes.get(equipe, 0) + principal_vitorias

    # Pilotos com pelo menos uma vitória em cada tipo
    vitorias_sprint_filtradas = {p: v for p, v in vitorias_sprint.items() if v > 0}
    vitorias_principal_filtradas = {p: v for p, v in vitorias_principal.items() if v > 0}
    vitorias_gerais_filtradas = {p: v for p, v in vitorias_gerais.items() if v > 0}

    # === Converter para DataFrame de vitórias por equipe ===
    vitorias_df = pd.DataFrame({
        'Equipe': list(set(vitorias_sprint_equipes.keys()) | set(vitorias_principal_equipes.keys()))
    })
    vitorias_df['Vitórias Sprint'] = vitorias_df['Equipe'].map(vitorias_sprint_equipes).fillna(0).astype(int)
    vitorias_df['Vitórias Principal'] = vitorias_df['Equipe'].map(vitorias_principal_equipes).fillna(0).astype(int)
    vitorias_df['Vitórias Totais'] = vitorias_df['Vitórias Sprint'] + vitorias_df['Vitórias Principal']
    vitorias_df = vitorias_df.sort_values(by='Vitórias Totais', ascending=False)

    # === Gráficos (cores oficiais 2026 por equipe) ===
    color_map_equipes_pie = {
        equipe: cor_equipe_2026(equipe) for equipe in vitorias_df["Equipe"]
    }
    color_map_pilotos_pie = _mapa_cor_piloto(df)

    fig_sprint_equipes = px.pie(
        vitorias_df,
        names="Equipe",
        values="Vitórias Sprint",
        title="Vitórias por Equipe - Corridas Sprint",
        color="Equipe",
        color_discrete_map=color_map_equipes_pie,
    )
    _aplicar_divisoria_pizza(fig_sprint_equipes)

    fig_principal_equipes = px.pie(
        vitorias_df,
        names="Equipe",
        values="Vitórias Principal",
        title="Vitórias por Equipe - Corridas Principal",
        color="Equipe",
        color_discrete_map=color_map_equipes_pie,
    )
    _aplicar_divisoria_pizza(fig_principal_equipes)

    fig_total_equipes = px.pie(
        vitorias_df,
        names="Equipe",
        values="Vitórias Totais",
        title="Vitórias Totais por Equipe",
        color="Equipe",
        color_discrete_map=color_map_equipes_pie,
    )
    _aplicar_divisoria_pizza(fig_total_equipes)


    def plotar_grafico_evolucao(df, corridas_sprint, corridas_principal, tipo_corrida):
        """
        Gera um gráfico de linha mostrando a evolução de cada piloto ao longo das corridas.

        Parâmetros:
        - df: DataFrame com os dados de corridas.
        - corridas_sprint: Lista com as colunas das corridas Sprint.
        - corridas_principal: Lista com as colunas das corridas Principal.
        - tipo_corrida: Tipo de corrida ('Sprint' ou 'Principal').

        Retorna:
        - gráfico de linha
        """
        if tipo_corrida == 'Sprint':
            colunas_corridas = corridas_sprint
        else:
            colunas_corridas = corridas_principal

        # Criar um gráfico de linhas
        fig = go.Figure()

        # Adicionar uma linha para cada piloto
        for piloto in df['Piloto'].unique():
            # Filtrar os dados do piloto
            dados_piloto = df[df['Piloto'] == piloto]

            # Selecionar as pontuações nas corridas específicas
            pontuacoes = dados_piloto[colunas_corridas].values.flatten()

            # Adicionar a linha no gráfico
            fig.add_trace(go.Scatter(
                x=list(range(1, len(colunas_corridas) + 1)),  # Número da corrida
                y=pontuacoes,
                mode='lines+markers',
                name=piloto
            ))

        # Adicionar detalhes ao gráfico
        fig.update_layout(
            title=f'Evolução dos Pilotos nas Corridas {tipo_corrida}',
            xaxis_title='Corridas',
            yaxis_title='Pontuação',
            showlegend=True
        )

        # Exibir o gráfico
        return fig


    # Criando abas de visualização
    _tab_names = [
        'Pilotos', 'Equipes', 'Sprint', 'Principal', 'Análise de consistência',
        'Montadora', 'Pódios', 'Resultados qualifyings', 'Estatisticas de qualifying',
        'Comparação', 'Cortez',
    ]
    if config.year == 2026 and config.gainloss_dir:
        _tab_names.append('Gain/Loss')
    tabs = st.tabs(_tab_names)

    with tabs[0]:

        # Função para aplicar estilos ao DataFrame
        def colorir_piloto(row):
            # Dicionário de cores
            color_map = {
                'Gabriel Casagrande': 'background-color: purple; color: white;',
                'Lucas Foresti': 'background-color: gray; color: white;',
                'Cesar Ramos': 'background-color: yellow; color: black;',
                'Thiago Camilo': 'background-color: red; color: white;',
                'Helio Castroneves': 'background-color: green; color: white;',
                'Renan Guerra': 'background-color: #89CFF0; color: black;'
            }

            # Aplica a cor se o nome do piloto corresponder
            color = color_map.get(row['Piloto'], '')

            # Retorna o estilo para cada célula da linha
            return [color] * len(row) if color else [''] * len(row)

        df_tabela_visual = df.copy()
        if MODO_COLUNAS_2026:
            ocultar = _colunas_pole_pdf()
            df_tabela_visual = df_tabela_visual.drop(columns=list(ocultar), errors="ignore")
            cols_vis = sorted(
                [c for c in df_tabela_visual.columns if str(c).isdigit()],
                key=lambda x: int(x),
            )
            renomear = {c: f"{int(c)}ª" for c in cols_vis}
            df_tabela_visual = df_tabela_visual.rename(columns=renomear)

        df_tabela_visual = df_tabela_visual.set_index('Posição')
        df_styled = df_tabela_visual.style.apply(colorir_piloto, axis=1)

        st.write("### Tabela de Pontuação do Campeonato")
        if MODO_COLUNAS_2026:
            if CFG_PDF_2026.get("formato_novo"):
                st.caption(
                    "Colunas «.» do PDF (bônus de pole) não aparecem aqui, mas entram na coluna Soma."
                )
            else:
                st.caption(
                    "Colunas de pole do PDF (posições 1, 4, 7, …) não aparecem aqui, "
                    "mas entram na coluna Soma."
                )

        _exibir_dataframe(df_styled)

        df = df.set_index('Posição')

        # ========== NOVA TABELA COM DESCARTES ==========
        st.write("---")
        _txt_excecao = (
            " (exceto Endurance — corridas 17 e 18 — e as duas últimas provas do ano)"
            if config.endurance_etapas else ""
        )
        st.markdown(f"""
        <div style='text-align: center; margin-bottom: 20px;'>
            <h2 style='color: #f7fafc; font-size: 28px; font-weight: 700; margin-bottom: 5px;'>
                🏁 Classificação com Descarte de Pontuações
            </h2>
            <p style='color: #a0aec0; font-size: 14px; margin-top: 5px;'>
                Classificação final após descartar as {n_descartes} piores pontuações de cada piloto{_txt_excecao}
            </p>
        </div>
        """, unsafe_allow_html=True)

        df_com_descarte = df.reset_index()

        # Garante que a coluna 'Posição' exista
        if 'Posição' not in df_com_descarte.columns:
            df_com_descarte.insert(0, 'Posição', range(1, len(df_com_descarte) + 1))

        # Listar colunas de pontuação (corridas 1 … última-1), com nomes reais no PDF em 2026
        _limite_corridas_descarte_ui = (
            _u_descarte_limite if MODO_COLUNAS_2026 and CFG_PDF_2026.get("formato_novo") else ultima_corrida
        )
        _fim_pontuacao = _limite_corridas_descarte_ui + (1 if not config.proteger_ultimas_concluidas else 0)
        if MODO_COLUNAS_2026:
            colunas_pontuacao = [
                _coluna_pdf_para_corrida_logica(i)
                for i in range(1, _fim_pontuacao)
            ]
        else:
            colunas_pontuacao = [str(i) for i in range(1, ultima_corrida)]
        colunas_pontuacao = [c for c in colunas_pontuacao if c in df_com_descarte.columns]

        # Criar dicionário para identificar quais colunas eram "EXC" e "DSC" antes das transformações
        # Usar o DataFrame original para identificar EXC e DSC
        df_original_para_exc = df_original_para_descartes.copy()
        exc_por_piloto = {}  # piloto -> conjunto de colunas que eram EXC
        dsc_por_piloto = {}  # piloto -> conjunto de colunas que eram DSC
    
        for idx, row in df_original_para_exc.iterrows():
            piloto = row['Piloto']
            colunas_exc = set()
            colunas_dsc = set()
        
            for col in colunas_pontuacao:
                if col in row.index:
                    valor = row[col]
                    # Verificar se era EXC (antes das transformações)
                    if isinstance(valor, str) and valor.strip().upper() == "EXC":
                        colunas_exc.add(col)
                    # Verificar se era DSC (antes das transformações)
                    elif isinstance(valor, str) and valor.strip().upper() == "DSC":
                        colunas_dsc.add(col)
        
            exc_por_piloto[piloto] = colunas_exc
            dsc_por_piloto[piloto] = colunas_dsc

        def calcular_descartes(row):
            piloto = row['Piloto']
            colunas_exc = exc_por_piloto.get(piloto, set())
            colunas_dsc = dsc_por_piloto.get(piloto, set())
            pontuacoes_validas = []

            for col in colunas_pontuacao:
                if col not in row.index:
                    continue
                if col in colunas_exc or col in colunas_dsc or col in colunas_protegidas:
                    continue
                try:
                    valor_numeric = pd.to_numeric(row[col], errors='coerce')
                    if pd.notna(valor_numeric) and valor_numeric >= 0:
                        pontuacoes_validas.append(valor_numeric)
                except (TypeError, ValueError):
                    pass

            if not pontuacoes_validas:
                return 0
            return sum(sorted(pontuacoes_validas)[:n_descartes])

        def identificar_colunas_descartadas(row):
            piloto = row['Piloto']
            colunas_exc = exc_por_piloto.get(piloto, set())
            colunas_dsc = dsc_por_piloto.get(piloto, set())
            pontuacoes_com_coluna = []

            for col in colunas_pontuacao:
                if col not in row.index:
                    continue
                if col in colunas_exc or col in colunas_dsc or col in colunas_protegidas:
                    continue
                try:
                    valor_numeric = pd.to_numeric(row[col], errors='coerce')
                    if pd.notna(valor_numeric) and valor_numeric >= 0:
                        pontuacoes_com_coluna.append((valor_numeric, col))
                except (TypeError, ValueError):
                    pass

            pontuacoes_com_coluna = sorted(pontuacoes_com_coluna, key=lambda x: x[0])
            return [col for _, col in pontuacoes_com_coluna[:n_descartes]]

        # Calcula descartes e colunas descartadas ANTES de criar a função de estilo
        df_com_descarte['Descarte'] = df_com_descarte.apply(calcular_descartes, axis=1).astype(int)
    
        # Criar dicionário piloto -> colunas descartadas ANTES de ordenar
        descartes_por_piloto = {}
        for idx, row in df_com_descarte.iterrows():
            piloto = row['Piloto']
            descartes_por_piloto[piloto] = identificar_colunas_descartadas(row)
    
        # Calcular soma com descarte
        df_com_descarte['Soma_Com_Descarte'] = (df_com_descarte['Soma'] - df_com_descarte['Descarte']).astype(int)
    
        # Renomear coluna para título mais apresentável ANTES de ordenar
        df_com_descarte = df_com_descarte.rename(columns={'Soma_Com_Descarte': 'Pontuação Final'})
    
        # Ordenar por Pontuação Final
        df_com_descarte = df_com_descarte.sort_values(by='Pontuação Final', ascending=False).reset_index(drop=True)
    
        # Recalcular posição baseada na nova ordenação
        df_com_descarte['Posição'] = range(1, len(df_com_descarte) + 1)
    
        # Reordenar colunas para manter a ordem original
        colunas_ordenadas = ['Posição', 'Numeral', 'Piloto', 'Equipe', 'Modelo', 'Soma', 'Pontuação Final', 'Descarte']
        colunas_restantes = [c for c in df_com_descarte.columns if c not in colunas_ordenadas + colunas_pontuacao]
        df_com_descarte = df_com_descarte[colunas_ordenadas + colunas_pontuacao + colunas_restantes]

        # --- Função de estilo corrigida - sem gradientes, destaque claro nos descartes ---
        def estilo_completo(row):
            # Cores profissionais para pilotos com fundo escuro
            color_map = {
                'Gabriel Casagrande': 'background-color: #7B68EE; color: white; font-weight: 700;',
                'Lucas Foresti': 'background-color: #778899; color: white; font-weight: 700;',
                'Cesar Ramos': 'background-color: #FFA500; color: #1a1a1a; font-weight: 700;',
                'Thiago Camilo': 'background-color: #DC143C; color: white; font-weight: 700;',
                'Helio Castroneves': 'background-color: #32CD32; color: white; font-weight: 700;',
                'Renan Guerra': 'background-color: #89CFF0; color: #0f172a; font-weight: 700;'
            }
            # Fundo escuro padrão para linhas sem cor específica
            cor_base = color_map.get(row['Piloto'], 'background-color: #2d3748; color: #e2e8f0; font-weight: 500;')
            colunas_descartadas = descartes_por_piloto.get(row['Piloto'], [])

            styles = []
        
            # Aplicar estilo para cada coluna
            for i, col in enumerate(row.index):
                # Destaque especial para colunas de pontuação descartadas - SEMPRE vermelho brilhante
                if col in colunas_pontuacao and col in colunas_descartadas:
                    # Estilo vermelho sólido e vibrante para descartes - sem gradiente
                    style = 'background-color: #ff4444; color: white; font-weight: 900; border: 3px solid #ff0000; box-shadow: 0 0 10px rgba(255, 0, 0, 0.8); text-align: center;'
            
                # Destaque para colunas importantes (Soma, Pontuação Final, Descarte)
                elif col in ['Soma', 'Pontuação Final', 'Descarte']:
                    if col == 'Pontuação Final':
                        style = 'background-color: #1e3a1e; color: #4CAF50; font-weight: 800; border-left: 5px solid #4CAF50; border-right: 5px solid #4CAF50; text-align: center; vertical-align: middle;'
                    elif col == 'Descarte':
                        style = 'background-color: #3d2817; color: #ff9800; font-weight: 700; border-left: 5px solid #ff9800; text-align: center; vertical-align: middle;'
                    else:
                        style = 'background-color: #1a1f3d; color: #2196F3; font-weight: 700; border-left: 5px solid #2196F3; text-align: center; vertical-align: middle;'
            
                # Colunas de informação e pontuação normais - usar cor base
                else:
                    style = cor_base + ' text-align: center; vertical-align: middle;'
            
                styles.append(style)
        
            return styles
    
        # Aplicar estilo com formatação adicional e tema escuro
        df_com_descarte_styled = (df_com_descarte.set_index('Posição')
                                  .style
                                  .apply(estilo_completo, axis=1)
                                  .format({
                                      'Soma': '{:,.0f}',
                                      'Pontuação Final': '{:,.0f}',
                                      'Descarte': '{:,.0f}'
                                  }, na_rep='')
                                  .set_properties(**{
                                      'text-align': 'center',
                                      'vertical-align': 'middle',
                                      'font-size': '13px',
                                      'padding': '10px 12px'
                                  })
                                  .set_properties(**{
                                      'text-align': 'center',
                                      'vertical-align': 'middle'
                                  }, subset=['Pontuação Final', 'Soma', 'Descarte'])
                                  .set_table_styles([
                                      {
                                          'selector': 'th',
                                          'props': [
                                              ('background-color', '#1a202c'),
                                              ('color', '#f7fafc'),
                                              ('font-weight', 'bold'),
                                              ('text-align', 'center'),
                                              ('vertical-align', 'middle'),
                                              ('padding', '14px'),
                                              ('font-size', '14px'),
                                              ('border', '2px solid #2d3748'),
                                              ('text-transform', 'uppercase'),
                                              ('letter-spacing', '0.5px')
                                          ]
                                      },
                                      {
                                          'selector': 'td',
                                          'props': [
                                              ('border', '1px solid #2d3748'),
                                              ('transition', 'all 0.2s ease'),
                                              ('text-align', 'center'),
                                              ('vertical-align', 'middle')
                                          ]
                                      },
                                      {
                                          'selector': 'tr:hover',
                                          'props': [
                                              ('background-color', '#2d3748'),
                                              ('cursor', 'pointer')
                                          ]
                                      },
                                      {
                                          'selector': 'table',
                                          'props': [
                                              ('background-color', '#1a202c'),
                                              ('border-collapse', 'collapse'),
                                              ('width', '100%')
                                          ]
                                      }
                                  ]))
        # Adicionar uma explicação visual melhorada antes da tabela
        st.markdown(f"""
        <div style='background: linear-gradient(135deg, #1a202c 0%, #2d3748 100%); border-left: 5px solid #ff4444; padding: 15px; margin-bottom: 20px; border-radius: 6px; box-shadow: 0 4px 6px rgba(0,0,0,0.3);'>
            <strong style='color: #f7fafc; font-size: 16px;'>📊 Legenda:</strong> 
            <span style='color: #e2e8f0;'>Valores destacados em</span> 
            <span style='background-color: #ff4444; padding: 6px 12px; border-radius: 4px; border: 2px solid #ff0000; font-weight: bold; color: white; box-shadow: 0 0 10px rgba(255, 0, 0, 0.6);'>vermelho</span> 
            <span style='color: #e2e8f0;'>representam as <strong>{n_descartes} piores pontuações descartadas</strong> de cada piloto.</span>
        </div>
        """, unsafe_allow_html=True)
    
        _exibir_dataframe(df_com_descarte_styled, height=600)


    with tabs[1]:
        # Soma por equipe só nas colunas de corrida (evita somar "Soma" do PDF, extra_*, Descarte, etc.)
        colunas_so_corridas_equipe = [
            c for c in colunas_corridas_nomes if c in df.columns
        ]
        df_equipes = df.groupby('Equipe', as_index=False)[colunas_so_corridas_equipe].sum()
        df_equipes[colunas_so_corridas_equipe] = df_equipes[colunas_so_corridas_equipe].apply(
            pd.to_numeric, errors='coerce'
        )

        # Equipes virtuais (ex.: ML Racing = Thiago Camilo + Cesar Ramos)
        for nome_virtual, pilotos_virtuais in config.equipes_virtuais.items():
            mask = df['Piloto'].isin(pilotos_virtuais)
            if not mask.any():
                continue
            soma_cols = (
                df.loc[mask, colunas_so_corridas_equipe]
                .apply(pd.to_numeric, errors='coerce')
                .sum()
            )
            linha = {'Equipe': nome_virtual}
            linha.update({c: soma_cols.get(c, 0) for c in colunas_so_corridas_equipe})
            df_equipes = pd.concat([df_equipes, pd.DataFrame([linha])], ignore_index=True)

        df_equipes['Soma'] = df_equipes[colunas_so_corridas_equipe].sum(axis=1).round(0).astype(int)

        df_equipes_sorted = df_equipes.sort_values(by='Soma', ascending=False).reset_index(drop=True)
        df_equipes_sorted['Posição'] = df_equipes_sorted['Soma'].rank(
            ascending=False, method='min'
        ).astype(int)

        # Posição, Equipe, Soma, depois as corridas
        colunas_equipes_ordem = (
            ['Posição', 'Equipe', 'Soma'] +
            [c for c in colunas_so_corridas_equipe if c in df_equipes_sorted.columns]
        )
        df_equipes_sorted = df_equipes_sorted[colunas_equipes_ordem]

        # Garantir índice único para estilização
        df_equipes_sorted = df_equipes_sorted.reset_index(drop=True)

        # Arredondar e converter todas as colunas numéricas (exceto 'Equipe') para int
        colunas_numericas = df_equipes_sorted.columns.difference(['Equipe'])

        df_equipes_sorted[colunas_numericas] = df_equipes_sorted[colunas_numericas].fillna(0).round(0).astype(int)

        # Função de estilo
        def colorir_equipe(row):
            color_map_equipes = {
                'IPIRANGA RACING': 'background-color: yellow; color: black;',
                'AMATTHEIS VOGEL': 'background-color: orange; color: black;',
                'AMATTHEIS RACING': 'background-color: green; color: black;',
                'ML RACING (TC + CR)': 'background-color: #c41e3a; color: white;',
            }
            equipe = row['Equipe'].strip().upper()
            color = color_map_equipes.get(equipe, '')
            return [color] * len(row) if color else [''] * len(row)
    
        # Substituir o índice por espaços únicos para evitar erro com Styler
        df_equipes_sorted.index = [' ' * (i + 1) for i in range(len(df_equipes_sorted))]
        # Aplicar o estilo no DataFrame final correto
        df_equipes_styled = df_equipes_sorted.style.apply(colorir_equipe, axis=1)


        # Exibir
        st.write("### Tabela de Pontuação por Equipe")
        if config.equipes_virtuais:
            st.caption(
                "Inclui equipe virtual: "
                + "; ".join(
                    f"{nome} = {' + '.join(pilotos)}"
                    for nome, pilotos in config.equipes_virtuais.items()
                )
            )
        _exibir_dataframe(df_equipes_styled.hide(axis="index"), hide_index=True)

        # Gráfico de vitórias
        st.subheader("Vitórias Totais por Equipe")
        st.plotly_chart(fig_total_equipes)


    with tabs[2]:
        # Criar gráfico de pizza para vitórias gerais
        if vitorias_gerais_filtradas:
            data_gerais = {
                "Piloto": list(vitorias_gerais_filtradas.keys()),
                "Vitórias": list(vitorias_gerais_filtradas.values())
            }

            fig_gerais = px.pie(data_gerais,
                                names="Piloto",
                                values="Vitórias",
                                title="Vitórias por Piloto",
                                hole=0.3,  # Tornar o gráfico de pizza "donut"
                                color="Piloto"  # Cor diferente para cada piloto
                                )

            # Atualizando o layout para melhorar a apresentação
            fig_gerais.update_layout(
                title_x=0.4,  # Centralizando o título
                title_y=0.95,  # Ajustando a posição do título
                showlegend=True,
                legend_title="Pilotos com vitórias",
                margin=dict(t=60, b=100, l=40, r=40)  # Ajuste das margens
            )

            # Exibindo o gráfico de vitórias gerais
            # st.plotly_chart(fig_gerais)

        # Criar gráfico de pizza para vitórias nas corridas Sprint
        if vitorias_sprint_filtradas:
            fig_sprint = _fig_pizza_vitorias_piloto(
                vitorias_sprint_filtradas,
                titulo="Vitórias nas Corridas Sprint",
                mapa_cores=color_map_pilotos_pie,
                col_valores="Vitórias Sprint",
            )
            st.plotly_chart(fig_sprint)

            # Identificar os pilotos com mais vitórias
            max_vitorias_sprint = max(vitorias_sprint_filtradas.values())
            pilotos_com_max_vitorias_sprint = [
                piloto for piloto, vitorias in vitorias_sprint_filtradas.items() if vitorias == max_vitorias_sprint]

            # Exibir as fotos dos pilotos com mais vitórias
            st.subheader("Pilotos com mais vitórias")
            num_pilotos_sprint = len(pilotos_com_max_vitorias_sprint)
            # Criar colunas dinamicamente com base no número de pilotos empatados
            cols = st.columns(num_pilotos_sprint)

            for i, piloto in enumerate(pilotos_com_max_vitorias_sprint):
                with cols[i]:
                    _exibir_piloto_com_vitorias(piloto, max_vitorias_sprint)

            fig_sprint = plotar_grafico_evolucao(
                df, corridas_sprint, corridas_principal, tipo_corrida='Sprint')
            st.plotly_chart(fig_sprint)

        else:
            st.write("Nenhum piloto com vitórias foi encontrado.")

        st.write("## Ranking de Pilotos - Corridas Sprint")

        # Calcular o ranking para as corridas Sprint
        df_ranking_sprint = calcular_ranking('Corridas Sprint', corridas_sprint)

        # Corrigir a coluna "Soma" para não ter casas decimais
        df_ranking_sprint['Soma'] = df_ranking_sprint['Soma'].round(0).astype(int)

        # Aplicar a estilização no DataFrame
        df_ranking_sprint_styled = df_ranking_sprint.style.apply(
            colorir_piloto, axis=1)

        # Exibir a tabela do ranking Sprint
        _exibir_dataframe(df_ranking_sprint_styled, hide_index=True)
        st.download_button(
            label="Download Excel formatado (cores dos pilotos)",
            data=exportar_ranking_excel(
                df_ranking_sprint,
                sheet_name="Ranking Sprint",
                titulo="Ranking de Pilotos - Corridas Sprint",
            ),
            file_name=f"ranking_sprint_{config.year}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"dl_ranking_sprint_{config.year}",
        )

        # Exibe o gráfico de vitórias Sprint
        st.subheader("Vitórias nas Corridas Sprint")
        st.plotly_chart(fig_sprint_equipes)

    with tabs[3]:
        # Criar gráfico de pizza para vitórias nas corridas Principal
        if vitorias_principal_filtradas:
            fig_principal = _fig_pizza_vitorias_piloto(
                vitorias_principal_filtradas,
                titulo="Vitórias nas Corridas Principais",
                mapa_cores=color_map_pilotos_pie,
                col_valores="Vitórias Principal",
            )
            st.plotly_chart(fig_principal)

            # Identificar os pilotos com mais vitórias
            max_vitorias_principal = max(vitorias_principal_filtradas.values())
            pilotos_com_max_vitorias_principal = [
                piloto for piloto, vitorias in vitorias_principal_filtradas.items() if vitorias == max_vitorias_principal]

            # Exibir as fotos dos pilotos com mais vitórias
            st.subheader("Pilotos com mais vitórias")
            num_pilotos_principal = len(pilotos_com_max_vitorias_principal)
            # Criar colunas dinamicamente com base no número de pilotos empatados
            cols = st.columns(num_pilotos_principal)

            for i, piloto in enumerate(pilotos_com_max_vitorias_principal):
                with cols[i]:
                    _exibir_piloto_com_vitorias(piloto, max_vitorias_principal)

            st.write("## Ranking de Pilotos - Corridas Principal")

            # Calcular o ranking para as corridas Principal
            df_ranking_principal = calcular_ranking(
                'Corridas Principal', corridas_principal)

            # Corrigir a coluna "Soma" para não ter casas decimais
            df_ranking_principal['Soma'] = df_ranking_principal['Soma'].round(
                0).astype(int)

            # Aplicar a estilização no DataFrame
            df_ranking_principal_styled = df_ranking_principal.style.apply(
                colorir_piloto, axis=1)

            # Exibir a tabela do ranking Principal
            _exibir_dataframe(df_ranking_principal_styled, hide_index=True)
            st.download_button(
                label="Download Excel formatado (cores dos pilotos)",
                data=exportar_ranking_excel(
                    df_ranking_principal,
                    sheet_name="Ranking Principal",
                    titulo="Ranking de Pilotos - Corridas Principal",
                ),
                file_name=f"ranking_principal_{config.year}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key=f"dl_ranking_principal_{config.year}",
            )

            st.subheader("Evolução dos Pilotos - Corridas Principal")
            fig_principal = plotar_grafico_evolucao(
                df, corridas_sprint, corridas_principal, tipo_corrida='Principal')
            st.plotly_chart(fig_principal)

            # Exibe o gráfico de vitórias Principal
            st.subheader("Vitórias nas Corridas Principais")
            st.plotly_chart(fig_principal_equipes)

    with tabs[4]:
        if MODO_COLUNAS_2026:
            _nlog = _num_corridas_logico()
            cols_consistencia = [
                _coluna_pdf_para_corrida_logica(i)
                for i in range(1, _nlog + 1)
            ]
            cols_consistencia = [c for c in cols_consistencia if c in df.columns]
            if CFG_PDF_2026.get("formato_novo"):
                total_corridas_metrica = len(cols_consistencia) if cols_consistencia else _u_descarte_limite
            else:
                total_corridas_metrica = _nlog
        else:
            cols_consistencia = [
                str(i) for i in range(1, ultima_corrida + 1) if str(i) in df.columns
            ]
            total_corridas_metrica = ultima_corrida

        df = df.drop(columns=['Descarte'])
        total_corridas = total_corridas_metrica

        df['Corridas Participadas'] = df[cols_consistencia].apply(
            lambda x: (x != 0).sum(), axis=1
        )

        # Calcular o número de abandonos (total de corridas - corridas participadas)
        df['Abandonos'] = total_corridas - df['Corridas Participadas']

        # Exibir número de abandonos por piloto
        #st.write("#### Quantidade de corridas sem pontuar por Piloto")
        #_exibir_dataframe(df[['Piloto', 'Abandonos']])

        # Manipulando o df_abandonos
        # Criar a coluna "TOTAL"
        df_abandonos["TOTAL"] = df_abandonos["NC"] + df_abandonos["EXC"] + df_abandonos["DSC"] + df_abandonos["NP"]

        # Criar a coluna "%"
        df_abandonos["%"] = (df_abandonos["TOTAL"] / total_corridas_metrica) * 100
        # Garantir que a coluna "%" seja numérica antes de arredondar
        df_abandonos["%"] = pd.to_numeric(df_abandonos["%"], errors='coerce')
        # Arredondar a coluna "%" para 2 casas decimais
        df_abandonos["%"] = df_abandonos["%"].round(1)
        # Calcular a coluna "Eficiência" como 100 - %
        df_abandonos["Eficiência"] = 100 - df_abandonos["%"]
        df_abandonos.drop(columns=["%"], inplace=True)
        # Aplicar a coloração ao DataFrame df_abandonos
        styled_df_abandonos = df_abandonos.style.apply(colorir_piloto, axis=1).format({
        "Eficiência": "{:.1f}%"  # Formatar para 1 casa decimal e adicionar o símbolo de porcentagem
        })

        st.write("#### Confiabilidade")
        _exibir_dataframe(styled_df_abandonos, hide_index=True)

        # Média de Pontuação por Corrida (Ordenada)
        df['Média por Corrida'] = (df['Soma'] / total_corridas_metrica).round(2)
        df_sorted_by_media = df.sort_values('Média por Corrida', ascending=False).reset_index(drop=True)
        df_media_export = df_sorted_by_media[['Piloto', 'Equipe', 'Média por Corrida']].copy()
        df_media_export.insert(0, 'Posição', range(1, len(df_media_export) + 1))
        df_media_styled = df_media_export.style.apply(colorir_piloto, axis=1)
        st.write("#### Ranking de Pilotos por Média de Pontuação por Corrida")
        _exibir_dataframe(df_media_styled, hide_index=True)
        st.download_button(
            label="Download Excel formatado (cores dos pilotos)",
            data=exportar_ranking_excel(
                df_media_export,
                sheet_name="Media por Corrida",
                titulo="Ranking de Pilotos por Média de Pontuação por Corrida",
            ),
            file_name=f"ranking_media_corrida_{config.year}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"dl_ranking_media_{config.year}",
        )

        # Desvio Padrão da Pontuação (Ordenado do Menor para o Maior)
        df['Desvio Padrão'] = df[cols_consistencia].apply(
            pd.to_numeric, errors='coerce'
        ).std(axis=1)
        df_sorted_by_std = df.sort_values(
            'Desvio Padrão', ascending=True)  # Menor para maior desvio
        st.write("#### Ranking de Pilotos por Desvio Padrão de Pontuação")
        _exibir_dataframe(
            df_sorted_by_std[['Piloto', 'Desvio Padrão']])

        fig = px.histogram(df, x="Soma", nbins=20,
                           title="Distribuição de Pontuação - Soma Total")
        fig.update_layout(
            xaxis_title="Pontuação",
            yaxis_title="Frequência",
            template="plotly_dark"
        )
        st.plotly_chart(fig)

            # Junta com o DataFrame principal para trazer a equipe de cada piloto
        df_eficiencia = df_abandonos.merge(df[['Piloto', 'Equipe']], on='Piloto', how='left')

        # Agrupa por equipe e calcula a média da eficiência dos pilotos
        df_eficiencia_equipes = df_eficiencia.groupby('Equipe', as_index=False)['Eficiência'].mean()

        # Arredonda para 1 casa decimal e ordena da maior para a menor eficiência
        df_eficiencia_equipes['Eficiência'] = df_eficiencia_equipes['Eficiência'].round(1)
        df_eficiencia_equipes = df_eficiencia_equipes.sort_values(by='Eficiência', ascending=False)

        df_eficiencia_equipes_styled = df_eficiencia_equipes.style.apply(colorir_equipe, axis=1).format({
        'Eficiência': '{:.1f}%'
        })

        st.write("#### Eficiência Média por Equipe")
        _exibir_dataframe(df_eficiencia_equipes_styled, hide_index=True)

    with tabs[5]:

        def campeonato_por_modelo(df, ultima_corrida):
            logos = {
                'Mitsubishi': 'images/mitsubishi.png',
                'Chevrolet': 'images/chev.png',
                'Toyota': 'images/toyota.png'
            }

            resultado_campeonato = {}

            for modelo in df['Modelo'].dropna().unique():
                df_modelo = df[df['Modelo'] == modelo]
                pontuacao_total_por_modelo = []

                for corrida in range(1, _num_corridas_logico() + 1):
                    coluna_corrida = _coluna_pdf_para_corrida_logica(corrida)
                    if coluna_corrida in df_modelo.columns:
                        df_pontuacao = df_modelo[['Piloto', coluna_corrida]].sort_values(
                            by=coluna_corrida, ascending=False
                        )
                        top_2 = df_pontuacao.head(2)
                        pontuacao_total = top_2[coluna_corrida].apply(
                            pd.to_numeric, errors='coerce'
                        ).sum()
                        pontuacao_total_por_modelo.append(pontuacao_total)
                    else:
                        pontuacao_total_por_modelo.append(0)

                resultado_campeonato[modelo] = sum(pontuacao_total_por_modelo)

            for modelo, bonus in config.montadora_pontos_bonus.items():
                if modelo in resultado_campeonato:
                    resultado_campeonato[modelo] += bonus

            df_campeonato = pd.DataFrame(list(resultado_campeonato.items()), columns=[
                'Modelo', 'Pontuação Atual'
            ])
            df_campeonato['Logo'] = df_campeonato['Modelo'].map(logos)

            return df_campeonato

        def exibir_tabela_com_logos(df_campeonato):
            tamanho_padrao = (250, 150)  # Largura x Altura padrão

            cols = st.columns(len(df_campeonato))

            for i, (_, row) in enumerate(df_campeonato.iterrows()):
                with cols[i]:
                    imagem = Image.open(row['Logo']).resize(tamanho_padrao)
                    st.image(imagem)
                    st.markdown(f"### {row['Modelo']}")
                    st.write(f"**Pontuação:** {row['Pontuação Atual']} pontos")

        df_campeonato = campeonato_por_modelo(df, ultima_corrida)
        exibir_tabela_com_logos(df_campeonato)

        def evolucao_pontuacao(df, ultima_corrida):
            df_filtrado = df[df['Modelo'].isin(['Mitsubishi', 'Chevrolet', 'Toyota'])]

            evolucao = {'Modelo': []}
            for corrida in range(1, _num_corridas_logico() + 1):
                evolucao[f'Corrida {corrida}'] = []

            for modelo in df_filtrado['Modelo'].unique():
                df_modelo = df_filtrado[df_filtrado['Modelo'] == modelo]
                evolucao['Modelo'].append(modelo)

                for corrida in range(1, _num_corridas_logico() + 1):
                    coluna_corrida = _coluna_pdf_para_corrida_logica(corrida)

                    if coluna_corrida in df_modelo.columns:
                        df_pontuacao = df_modelo[['Piloto', coluna_corrida]].sort_values(
                            by=coluna_corrida, ascending=False
                        )
                        top_2 = df_pontuacao.head(2)
                        pontuacao_total = top_2[coluna_corrida].apply(
                            pd.to_numeric, errors='coerce').sum()
                        evolucao[f'Corrida {corrida}'].append(pontuacao_total)
                    else:
                        evolucao[f'Corrida {corrida}'].append(0)

            df_evolucao = pd.DataFrame(evolucao)
            df_evolucao['Soma'] = df_evolucao.iloc[:, 1:].sum(axis=1)
            for modelo, ajuste in config.montadora_soma_ajuste.items():
                df_evolucao.loc[df_evolucao['Modelo'] == modelo, 'Soma'] += ajuste
            df_evolucao = df_evolucao[
                ['Modelo'] + [f'Corrida {i}' for i in range(1, _num_corridas_logico() + 1)] + ['Soma']
            ]

            return df_evolucao

        df_evolucao = evolucao_pontuacao(df, ultima_corrida)

        st.write("### Evolução das Pontuações ao Longo das Corridas")
        _exibir_dataframe(df_evolucao, hide_index=True)

        def calcular_pontuacao_acumulada(df_evolucao):
            df_acumulado = df_evolucao.copy()
            modelos = df_acumulado["Modelo"].unique()

            for modelo in modelos:
                df_modelo = df_acumulado[df_acumulado["Modelo"] == modelo]
                df_modelo.iloc[:, 1:] = df_modelo.iloc[:, 1:].cumsum(axis=1)
                df_acumulado.loc[df_acumulado["Modelo"] == modelo,
                                 df_modelo.columns[1:]] = df_modelo.iloc[:, 1:]

            return df_acumulado

        def plotar_evolucao_acumulada(df_evolucao):
            df_acumulado = calcular_pontuacao_acumulada(df_evolucao)
            df_acumulado_sem_soma = df_acumulado.drop(columns=["Soma"])

            df_melted = df_acumulado_sem_soma.melt(
                id_vars=["Modelo"],
                var_name="Corrida",
                value_name="Pontuação Acumulada"
            )

            color_map = {
                "Toyota": "red",
                "Chevrolet": "orange",
                "Mitsubishi": "blue"
            }

            fig = px.line(df_melted,
                          x="Corrida",
                          y="Pontuação Acumulada",
                          color="Modelo",
                          line_group="Modelo",
                          title="Evolução Acumulada das Pontuações ao Longo das Corridas",
                          labels={"Pontuação Acumulada": "Pontuação Acumulada", "Corrida": "Corridas"},
                          markers=True,
                          color_discrete_map=color_map)

            st.plotly_chart(fig, use_container_width=True)

        plotar_evolucao_acumulada(df_evolucao)
    
    with tabs[6]:
        def calcular_podios(df, ultima_corrida):
            # Dicionário para armazenar os pódios
            podios = {}

            for corrida in range(1, _num_corridas_logico() + 1):
                nome_coluna = _coluna_pdf_para_corrida_logica(corrida)

                if nome_coluna not in df.columns:
                    continue

                pontuacoes = pd.to_numeric(df[nome_coluna], errors='coerce')

                # Pega os 3 maiores valores válidos
                top_3 = pontuacoes.nlargest(3).dropna()

                for idx in top_3.index:
                    piloto = df.at[idx, 'Piloto']
                    podios[piloto] = podios.get(piloto, 0) + 1

            # Cria DataFrame com todos os pilotos (mesmo quem tem 0 pódios)
            df_podios = pd.DataFrame({'Piloto': df['Piloto'].unique()})
            df_podios['Pódios'] = df_podios['Piloto'].map(podios).fillna(0).astype(int)

            # Ranking
            df_podios = df_podios.sort_values(by='Pódios', ascending=False).reset_index(drop=True)
            df_podios['Ranking'] = df_podios['Pódios'].rank(method='min', ascending=False).astype(int)

            return df_podios

        # Calcular os pódios
        df_podios = calcular_podios(df, ultima_corrida)

        # Obter todos os pilotos
        todos_pilotos = df[['Piloto']].drop_duplicates()

        # Criar DataFrame de pódios com 0 para pilotos sem pódios
        df_podios = df_podios.merge(
            todos_pilotos, on='Piloto', how='right').fillna(0)

        # Converter a coluna de pódios para inteiro
        df_podios['Pódios'] = df_podios['Pódios'].astype(int)

        # Ordenar o DataFrame pela quantidade de pódios em ordem decrescente
        df_podios = df_podios.sort_values(by='Pódios', ascending=False)

        # Adicionar a coluna de ranking
        df_podios['Ranking'] = range(1, len(df_podios) + 1)

        # Calcular os 3 primeiros colocados
        top_3 = df_podios.nsmallest(3, 'Ranking')

        # Criar colunas para o layout do pódio
        col1, col2, col3 = st.columns(3)
        image_width = 150

        # Exibir o 1º colocado no centro
        with col2:
            primeiro = top_3.iloc[0]
            st.image(carregar_imagem_piloto(primeiro["Piloto"]),
                     caption=primeiro["Piloto"], width=image_width)
            st.write(f"**{primeiro['Piloto']}**")
            st.write(f"Pódios: {primeiro['Pódios']}")

        # Exibir o 2º colocado à esquerda
        with col1:
            st.write("")
            st.write("")
            st.write("")
            segundo = top_3.iloc[1]
            st.image(carregar_imagem_piloto(segundo["Piloto"]),
                     caption=segundo["Piloto"], width=image_width)
            st.write(f"**{segundo['Piloto']}**")
            st.write(f"Pódios: {segundo['Pódios']}")

        # Exibir o 3º colocado à direita
        with col3:
            st.write("")
            st.write("")
            st.write("")
            terceiro = top_3.iloc[2]
            st.image(carregar_imagem_piloto(terceiro["Piloto"]),
                     caption=terceiro["Piloto"], width=image_width)
            st.write(f"**{terceiro['Piloto']}**")
            st.write(f"Pódios: {terceiro['Pódios']}")

        # Exibir o restante dos pilotos em forma de tabela
        st.write("### Ranking completo de Pódios")
        df_podios_export = df_podios[['Ranking', 'Piloto', 'Pódios']].copy()
        # Inclui Equipe quando disponível no DF principal
        if 'Equipe' in df.columns:
            mapa_equipe = df.reset_index(drop=True).drop_duplicates('Piloto').set_index('Piloto')['Equipe']
            df_podios_export.insert(2, 'Equipe', df_podios_export['Piloto'].map(mapa_equipe))
        df_podios_styled = df_podios_export.style.apply(colorir_piloto, axis=1)
        _exibir_dataframe(df_podios_styled, hide_index=True)
        st.download_button(
            label="Download Excel formatado (cores dos pilotos)",
            data=exportar_ranking_excel(
                df_podios_export,
                sheet_name="Podios",
                titulo="Ranking de Pódios por Piloto",
            ),
            file_name=f"ranking_podios_{config.year}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"dl_ranking_podios_{config.year}",
        )

        def calcular_podios_por_equipe(df, ultima_corrida):
            # Dicionário para armazenar os pódios por equipe
            podios_por_equipe = {}

            # Iterar sobre as corridas até a última corrida informada
            for corrida in range(1, _num_corridas_logico() + 1):
                if corrida % 2 != 0:
                    pontuacao = pontuacao_sprint
                else:
                    pontuacao = pontuacao_principal

                nome_col = _coluna_pdf_para_corrida_logica(corrida)
                if nome_col not in df.columns:
                    continue
                coluna_corrida = pd.to_numeric(df[nome_col], errors="coerce")

                top_3_indices = coluna_corrida.nlargest(3).index

                for idx in top_3_indices:
                    piloto = df.at[idx, 'Piloto']
                    equipe = df.at[idx, 'Equipe']
                    if equipe not in podios_por_equipe:
                        podios_por_equipe[equipe] = 0
                    # Incrementa o contador de pódios
                    podios_por_equipe[equipe] += 1

            # Converter o dicionário em DataFrame
            df_podios_equipe = pd.DataFrame(
                list(podios_por_equipe.items()), columns=['Equipe', 'Pódios'])

            # Ordenar o DataFrame pela quantidade de pódios em ordem decrescente
            df_podios_equipe = df_podios_equipe.sort_values(
                by='Pódios', ascending=False)

            return df_podios_equipe

        # Calcular os pódios por equipe
        df_podios_equipe = calcular_podios_por_equipe(df, ultima_corrida)
        # Adicionar a coluna de ranking
        df_podios_equipe['Ranking'] = range(1, len(df_podios_equipe) + 1)
        df_podios_equipe_export = df_podios_equipe[['Ranking', 'Equipe', 'Pódios']].copy()

        # Definir a coluna 'Ranking' como índice
        df_podios_equipe.set_index('Ranking', inplace=True)

        # Aplicar a função de estilização
        styled_df_podios_equipe = df_podios_equipe.style.apply(
            colorir_equipe, axis=1)

        # Exibir a tabela de pódios por equipe com estilo
        st.write("### Estatísticas de Pódios por Equipe")
        _exibir_dataframe(styled_df_podios_equipe)
        st.download_button(
            label="Download Excel formatado (cores das equipes)",
            data=exportar_ranking_excel(
                df_podios_equipe_export,
                sheet_name="Podios Equipes",
                titulo="Ranking de Pódios por Equipe",
                color_by="equipe",
            ),
            file_name=f"ranking_podios_equipes_{config.year}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"dl_ranking_podios_equipes_{config.year}",
        )

    with tabs[7]:
        def carregar_dados_qualifying():
            """Carrega PDFs Q*.pdf da pasta de qualifying da temporada."""
            dados_qualifying = {}
            pasta_qualifying = config.qualifying_dir
            if not os.path.isdir(pasta_qualifying):
                st.warning(f"Pasta de qualifying não encontrada: {pasta_qualifying}")
                return dados_qualifying

            arquivos_pdf = [f for f in os.listdir(pasta_qualifying) if re.match(r"Q\d+\.pdf", f)]
            etapas = sorted(int(re.findall(r"\d+", f)[0]) for f in arquivos_pdf)

            for etapa in etapas:
                pdf_path = os.path.join(pasta_qualifying, f"Q{etapa}.pdf")
                df_qualifying = extrair_qualifying_pdf(pdf_path)
                if df_qualifying is not None and not df_qualifying.empty:
                    df_qualifying = normalizar_pilotos_qualifying(df_qualifying, df)
                    dados_qualifying[f"Etapa {etapa}"] = df_qualifying

            return dados_qualifying

        # Carrega os dados de qualifying
        dados_qualifying = carregar_dados_qualifying()

        # Cria um selectbox para o usuário escolher a etapa
        etapas = list(dados_qualifying.keys())
        etapa_selecionada = st.selectbox(
            "Escolha a etapa para visualizar os dados de classificação:", etapas)

        # Exibe os dados da etapa selecionada
        if etapa_selecionada in dados_qualifying:
            df_etapa = dados_qualifying[etapa_selecionada]

            # Define a coluna 'Posição' como índice
            df_etapa.set_index('Posição', inplace=True)

            # Aplica a coloração aos pilotos
            styled_df_etapa = df_etapa.style.apply(colorir_piloto, axis=1)

            st.write(f"Resultado classificação {etapa_selecionada}:")
            # Exibe o DataFrame estilizado correspondente à etapa selecionada
            _exibir_dataframe(styled_df_etapa)
        else:
            st.write("Etapa não encontrada.")

    with tabs[8]:

        # Exceções: Endurance + config por piloto + Excel Ignorar_Qualy (por numeral).
        excecoes = config.qualifying_excecoes
        ignorar_por_etapa = carregar_ignorar_qualifying(config.qualifying_dir)

        def _numeral_ok(val) -> int | None:
            num = pd.to_numeric(val, errors="coerce")
            if pd.isna(num):
                return None
            return int(num)

        def _etapa_fora_amostra_qualifying(
            etapa_num: int,
            piloto: str | None = None,
            numeral: int | None = None,
        ) -> bool:
            """Exclusões só para média/gráfico de posição (não para Q2/Q3/inversão)."""
            if etapa_num in config.endurance_etapas:
                return True
            if piloto is not None and etapa_num in excecoes.get(piloto, []):
                return True
            if numeral is not None and numeral in ignorar_por_etapa.get(etapa_num, set()):
                return True
            return False

        def _total_etapas_qualifying_pct(dados_qualifying) -> int:
            """Denominador do %: etapas com Q, excluindo só Endurance (ex.: 10 hoje, 11 c/ ET12)."""
            total = 0
            for etapa in dados_qualifying:
                match = re.search(r"\d+", etapa)
                etapa_num = int(match.group()) if match else None
                if etapa_num is not None and etapa_num in config.endurance_etapas:
                    continue
                total += 1
            return total

        def _fmt_contagem_pct(n: int, total: int) -> str:
            if total <= 0:
                return str(int(n))
            pct = 100.0 * int(n) / total
            return f"{int(n)} ({pct:.0f}%)"

        def contar_avancos(dados_qualifying):
            """Conta Q2/Q3/inversão em todas as etapas (exceto Endurance), sem Ignorar_Qualy."""
            contagem_avanco_q2 = {}
            contagem_avanco_q3 = {}
            contagem_zona_inversao = {}

            for etapa, df in dados_qualifying.items():
                match = re.search(r'\d+', etapa)
                etapa_num = int(match.group()) if match else None
                if etapa_num is not None and etapa_num in config.endurance_etapas:
                    continue
                for index, row in df.iterrows():
                    piloto = row['Piloto']
                    posicao = int(row['Posição'])

                    if posicao <= 20:  # Avançou para Q2
                        if piloto not in contagem_avanco_q2:
                            contagem_avanco_q2[piloto] = 0
                        contagem_avanco_q2[piloto] += 1

                    if posicao <= 8:  # Avançou para Q3
                        if piloto not in contagem_avanco_q3:
                            contagem_avanco_q3[piloto] = 0
                        contagem_avanco_q3[piloto] += 1

                    if posicao <= 12:  # Entrou na zona de inversão
                        if piloto not in contagem_zona_inversao:
                            contagem_zona_inversao[piloto] = 0
                        contagem_zona_inversao[piloto] += 1

            return contagem_avanco_q2, contagem_avanco_q3, contagem_zona_inversao

        def calcular_estatisticas(dados_qualifying, piloto_selecionado):
            posicoes = []

            for etapa, df in dados_qualifying.items():
                # Extrai o número da etapa a partir da string da chave ("Etapa 8" → 8)
                match = re.search(r'\d+', etapa)
                etapa_num = int(match.group()) if match else etapa

                piloto_data = df[df['Piloto'] == piloto_selecionado]
                if piloto_data.empty:
                    continue
                numeral = _numeral_ok(piloto_data['Numeral'].values[0]) if 'Numeral' in piloto_data.columns else None
                if isinstance(etapa_num, int) and _etapa_fora_amostra_qualifying(
                    etapa_num, piloto_selecionado, numeral
                ):
                    continue

                posicao = int(piloto_data['Posição'].values[0])
                posicoes.append(posicao)

            if posicoes:
                posicao_media = sum(posicoes) / len(posicoes)
                melhor_posicao = min(posicoes)
            else:
                posicao_media = None
                melhor_posicao = None

            return posicoes, posicao_media, melhor_posicao

        # Carregue seus dados de qualifying
        dados_qualifying = carregar_dados_qualifying()

        total_etapas_pct = _total_etapas_qualifying_pct(dados_qualifying)
        if ignorar_por_etapa:
            n_ign = sum(len(v) for v in ignorar_por_etapa.values())
            st.caption(
                f"Média de largada: {n_ign} resultado(s) excluído(s) via Ignorar_Qualy "
                f"(quebra/furo etc.) nas etapas {sorted(ignorar_por_etapa)}. "
                f"% de Q2/Q3/inversão usa {total_etapas_pct} etapa(s) "
                f"(Endurance fora; sobe para 11 com a etapa 12)."
            )
        else:
            st.caption(
                f"% de Q2/Q3/inversão sobre {total_etapas_pct} etapa(s) "
                f"(Endurance fora; sobe para 11 com a etapa 12)."
            )

        # Contar avanços
        contagem_q2, contagem_q3, contagem_zona_inversao = contar_avancos(
            dados_qualifying)

        # Extrai todos os pilotos únicos que participaram da temporada
        pilotos_unicos = set()
        for df in dados_qualifying.values():
            pilotos_unicos.update(df['Piloto'].unique())

        # Cria um selectbox para o usuário escolher um piloto
        piloto_selecionado = st.selectbox(
            "Escolha um piloto para visualizar as estatísticas:", list(pilotos_unicos))

        # Calcular estatísticas do piloto selecionado
        posicoes, posicao_media, melhor_posicao = calcular_estatisticas(
            dados_qualifying, piloto_selecionado)

        # Gráfico de Performance Qualifying
        st.markdown("<h2 style='text-align: center;'>Performance de Qualifying</h2>",
                    unsafe_allow_html=True)
        # Filtra as etapas e posições do piloto selecionado (respeita exclusões da amostragem)
        etapas = []
        posicoes = []

        for etapa, df_etapa in dados_qualifying.items():
            match = re.search(r'\d+', etapa)
            etapa_num = int(match.group()) if match else None
            piloto_data = df_etapa[df_etapa['Piloto'] == piloto_selecionado]
            numeral = None
            if not piloto_data.empty and 'Numeral' in piloto_data.columns:
                numeral = _numeral_ok(piloto_data['Numeral'].values[0])
            if etapa_num is not None and _etapa_fora_amostra_qualifying(
                etapa_num, piloto_selecionado, numeral
            ):
                continue
            etapas.append(etapa)
            if not piloto_data.empty:
                posicoes.append(int(piloto_data['Posição'].values[0]))
            else:
                posicoes.append(None)

        # Criando o gráfico interativo com Plotly
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=etapas, y=posicoes, mode='lines+markers',
                                 name=piloto_selecionado, line=dict(color='blue')))

        fig.update_layout(
            title=f'Posição de Qualifying de {piloto_selecionado} por Etapa',
            xaxis_title='Etapa',
            yaxis_title='Posição',
            template='plotly_white'
        )

        st.plotly_chart(fig)

        # Painéis de informações
        st.subheader(f"Estatísticas do Piloto {piloto_selecionado}")
        col1, col2, col3, col4, col5 = st.columns(5)

        with col1:
            st.metric(
                "Avanços para Q2",
                _fmt_contagem_pct(contagem_q2.get(piloto_selecionado, 0), total_etapas_pct),
            )

        with col2:
            st.metric(
                "Avanços para Q3",
                _fmt_contagem_pct(contagem_q3.get(piloto_selecionado, 0), total_etapas_pct),
            )

        with col3:
            st.metric(
                "Entradas na Zona de Inversão",
                _fmt_contagem_pct(
                    contagem_zona_inversao.get(piloto_selecionado, 0), total_etapas_pct
                ),
            )

        with col4:
            st.metric("Posição Média de Largada", round(posicao_media, 2)
                      if posicao_media is not None else "N/A")

        with col5:
            st.metric("Melhor Posição de Largada",
                      melhor_posicao if melhor_posicao is not None else "N/A")

        # Adicionando interatividade com um gráfico de barras para a contagem de avanços
        etapas = list(dados_qualifying.keys())
        avancos_q2 = [contagem_q2.get(piloto, 0) for piloto in pilotos_unicos]
        avancos_q3 = [contagem_q3.get(piloto, 0) for piloto in pilotos_unicos]
        zona_inversao = [contagem_zona_inversao.get(
            piloto, 0) for piloto in pilotos_unicos]

        # Criando o gráfico de barras interativo com Plotly
        fig_barras = go.Figure()
        fig_barras.add_trace(go.Bar(x=list(pilotos_unicos),
                             y=avancos_q2, name='Avanços para Q2', offsetgroup=1))
        fig_barras.add_trace(go.Bar(x=list(pilotos_unicos),
                             y=avancos_q3, name='Avanços para Q3', offsetgroup=2))
        fig_barras.add_trace(go.Bar(x=list(pilotos_unicos),
                             y=zona_inversao, name='Zona de Inversão', offsetgroup=3))

        fig_barras.update_layout(
            title='Contagem de Avanços e Zona de Inversão por Piloto',
            xaxis_title='Pilotos',
            yaxis_title='Contagem',
            barmode='group',
            xaxis_tickangle=-45,
            template='plotly_white'
        )

        st.plotly_chart(fig_barras)

        # Criar um DataFrame para armazenar as estatísticas dos pilotos
        estatisticas_pilotos = []
        _stats_cache: dict[str, tuple] = {}

        def _stats_piloto(piloto: str):
            if piloto not in _stats_cache:
                _stats_cache[piloto] = calcular_estatisticas(dados_qualifying, piloto)
            return _stats_cache[piloto]

        for piloto in pilotos_unicos:
            _media = _stats_piloto(piloto)[1]
            estatisticas_pilotos.append({
                "Piloto": piloto,
                "Avanços para Q2": _fmt_contagem_pct(
                    contagem_q2.get(piloto, 0), total_etapas_pct
                ),
                "Avanços para Q3": _fmt_contagem_pct(
                    contagem_q3.get(piloto, 0), total_etapas_pct
                ),
                "Entradas na Zona de Inversão": _fmt_contagem_pct(
                    contagem_zona_inversao.get(piloto, 0), total_etapas_pct
                ),
                "Posição Média de Largada": round(_media, 2) if _media is not None else "N/A",
            })

        df_estatisticas = pd.DataFrame(estatisticas_pilotos)
        df_estatisticas["_ordem"] = df_estatisticas["Posição Média de Largada"].apply(
            lambda v: float(v) if isinstance(v, (int, float)) else 999.0
        )
        df_estatisticas = df_estatisticas.sort_values("_ordem").drop(columns="_ordem")

        # Aplicar a coloração ao DataFrame
        styled_df_estatisticas = (
            df_estatisticas.style
            .apply(colorir_piloto, axis=1)
            .format({"Posição Média de Largada": "{:.1f}"})
            .set_properties(**{
                "text-align": "center",
                "vertical-align": "middle",
            })
            .set_table_styles([
                {
                    "selector": "th",
                    "props": [
                        ("text-align", "center"),
                        ("vertical-align", "middle"),
                    ],
                },
                {
                    "selector": "td",
                    "props": [
                        ("text-align", "center"),
                        ("vertical-align", "middle"),
                    ],
                },
            ])
        )

        st.markdown("<h2 style='text-align: center;'>Estatísticas dos Pilotos</h2>", unsafe_allow_html=True)
        st.caption(
            f"Percentuais sobre {total_etapas_pct} etapas de qualifying "
            "(Brasília/Endurance excluída)."
        )
        _exibir_dataframe(styled_df_estatisticas, hide_index=True)

    with tabs[9]:
        st.markdown("<h2 style='text-align: center;'>Comparação qualifying</h2>",
                    unsafe_allow_html=True)

        # Cria um selectbox para o usuário escolher dois pilotos
        piloto1 = st.selectbox("Escolha o primeiro piloto:", list(pilotos_unicos))
        piloto2 = st.selectbox("Escolha o segundo piloto:", list(pilotos_unicos))

        # Função para calcular as estatísticas de um piloto
        def obter_estatisticas_comparacao(dados_qualifying, piloto):
            posicoes, posicao_media, melhor_posicao = calcular_estatisticas(
                dados_qualifying, piloto)
            contagem_q2, contagem_q3, contagem_zona_inversao = contar_avancos(
                dados_qualifying)

            return {
                "Melhor Posição": melhor_posicao,
                "Média de Posição": round(posicao_media,2),
                "Avanços para Q2": contagem_q2.get(piloto, 0),
                "Avanços para Q3": contagem_q3.get(piloto, 0),
            }

        # Obtém as estatísticas para os pilotos selecionados
        estatisticas_piloto1 = obter_estatisticas_comparacao(
            dados_qualifying, piloto1)
        estatisticas_piloto2 = obter_estatisticas_comparacao(
            dados_qualifying, piloto2)

        # Cria um DataFrame para as estatísticas
        comparacao_df = pd.DataFrame({
            "Métrica": list(estatisticas_piloto1.keys()),
            piloto1: list(estatisticas_piloto1.values()),
            piloto2: list(estatisticas_piloto2.values()),
        })

        # Gráfico de barras horizontal para comparação
        fig_comparacao = go.Figure()

        # Adiciona as barras do piloto 1 (crescendo para a esquerda)
        fig_comparacao.add_trace(go.Bar(
            y=comparacao_df['Métrica'],
            # Inverte o sinal para crescer para a esquerda
            x=-comparacao_df[piloto1],
            name=piloto1,
            orientation='h',
            marker=dict(color='blue')  # Cor para o piloto 1
        ))

        # Adiciona as barras do piloto 2 (crescendo para a direita)
        fig_comparacao.add_trace(go.Bar(
            y=comparacao_df['Métrica'],
            x=comparacao_df[piloto2],  # Mantém o sinal para crescer para a direita
            name=piloto2,
            orientation='h',
            marker=dict(color='orange')  # Cor para o piloto 2
        ))

        # Atualiza o layout do gráfico
        fig_comparacao.update_layout(
            title='Comparação de Pilotos',
            title_x=0.45,
            xaxis_title='Valores',
            yaxis_title='',
            xaxis=dict(showgrid=True, zeroline=True,
                       range=[-30, 30],
                       # Valores do eixo X
                       tickvals=[-30, -20, -10, 0, 10, 20, 30],
                       ticktext=['30', '20', '10', '0', '10',
                                 '20', '30'],  # Rótulos do eixo X
                       zerolinecolor='black', zerolinewidth=5),
            yaxis=dict(showgrid=False),
            barmode='overlay',
            template='plotly_white'
        )

        # Exibe as imagens e dados dos pilotos em colunas
        col1, col2 = st.columns(2)

        # Função para exibir a imagem do piloto
        def exibir_imagem_piloto(piloto):
            st.image(carregar_imagem_piloto(piloto), caption=piloto, width=150)

        with col1:
            exibir_imagem_piloto(piloto1)
            for metric, value in estatisticas_piloto1.items():
                st.metric(metric, value)

        with col2:
            exibir_imagem_piloto(piloto2)
            for metric, value in estatisticas_piloto2.items():
                st.metric(metric, value)

        # Exibe o gráfico de comparação
        st.plotly_chart(fig_comparacao)

    with tabs[10]:
        # Cria um formulário para agrupar os widgets
        with st.form(key='form_recorte'):
            intervalo = st.slider(
                "Selecione um intervalo de etapas (caso não queira usar o slider, deixe fixo em 0)",
                0, 24, (5, 15),
            )
            etapas_opcoes = [str(i) for i in range(1, ultima_corrida + 1)]
            etapas_selecionadas = st.multiselect("Selecione etapas específicas", etapas_opcoes)
            submit_button = st.form_submit_button("Aplicar Filtro")

        if submit_button:
            if intervalo[1] > ultima_corrida:
                st.error(
                    f"Você selecionou um intervalo de corridas de {intervalo[0]} até {intervalo[1]}, "
                    f"mas apenas até a corrida {ultima_corrida} já aconteceu. "
                    "Ajuste o intervalo e tente novamente."
                )
            else:
                if intervalo[0] == 0 and intervalo[1] == 0:
                    etapas_final = set(etapas_selecionadas)
                else:
                    etapas_final = set(etapas_opcoes[intervalo[0] - 1 : intervalo[1]]) | set(
                        etapas_selecionadas
                    )

                def filter_dataframe(df, etapas_selecionadas):
                    colunas_filtradas = (
                        ['Posição', 'Numeral', 'Piloto', 'Equipe', 'Modelo', 'Soma']
                        + [etapa for etapa in novas_colunas[5:30] if etapa in etapas_selecionadas]
                        + ['Descarte']
                    )
                    return df[colunas_filtradas]

                df_recorte = filter_dataframe(df_cortez, etapas_final)
                df_recorte['Soma'] = df_recorte[
                    [etapa for etapa in etapas_final if etapa in df_cortez.columns]
                ].sum(axis=1)
                df_recorte = df_recorte.sort_values(by='Soma', ascending=False).reset_index(drop=True)
                df_recorte['Posição'] = range(1, len(df_recorte) + 1)
                df_recorte_sem_descarte = df_recorte.drop(columns=['Descarte'])
                styled_df_recorte = df_recorte_sem_descarte.style.apply(colorir_piloto, axis=1)
                _exibir_dataframe(styled_df_recorte, hide_index=True)

    if config.year == 2026 and config.gainloss_dir:
        with tabs[-1]:
            st.markdown(
                "<h2 style='text-align: center;'>Gain / Loss — 1ª volta e corrida</h2>",
                unsafe_allow_html=True,
            )
            st.caption(
                "G/L positivo = posições ganhas (largada − posição). "
                "Etapa 9 (Endurance) fora da amostragem. "
                "G/L de corrida usa o resultado oficial (com punições) e "
                "ignora quem não terminou (NC/DQ ou menos de 75% das voltas)."
            )

            modo_gl = st.radio(
                "Visualizar estatísticas por:",
                ["Piloto", "Geral", "Pista"],
                horizontal=True,
                key=f"gainloss_modo_{config.year}",
            )

            mapa_numeral = (
                df.assign(Numeral=pd.to_numeric(df["Numeral"], errors="coerce"))
                .dropna(subset=["Numeral"])
                .drop_duplicates("Numeral", keep="first")
                .set_index("Numeral")["Piloto"]
                .to_dict()
            )
            mapa_items = tuple(
                sorted((int(k), str(v)) for k, v in mapa_numeral.items())
            )

            try:
                df_gl = _carregar_df_gain_loss_cached(
                    config.gainloss_dir,
                    mapa_items,
                    _assinatura_arquivos_gain_loss(config.gainloss_dir),
                )
            except OSError as exc:
                st.error(f"Não foi possível carregar os dados de Gain/Loss: {exc}")
                df_gl = pd.DataFrame()

            if df_gl.empty:
                st.warning("Nenhum dado de Gain/Loss encontrado na pasta configurada.")
            elif modo_gl == "Piloto":
                # Só nomes de piloto (sem #numeral)
                pilotos_gl = sorted(
                    p for p in df_gl["Piloto"].dropna().unique().tolist()
                    if not str(p).startswith("#")
                )
                piloto_gl = st.selectbox(
                    "Escolha o piloto:",
                    pilotos_gl,
                    key=f"gainloss_piloto_{config.year}",
                )
                mets = metricas_piloto(df_gl, piloto_gl)
                _painel_metricas_gain_loss(mets)

                st.subheader(f"G/L 1ª volta por etapa — {piloto_gl}")
                st.caption(
                    "* = amostra fora da média (incidente/abandono na 1ª volta); "
                    "o valor permanece na tabela, mas não entra nas estatísticas."
                )
                df_etapas_gl = tabela_piloto_por_etapa(df_gl, piloto_gl)
                col_tab, col_foto = st.columns([5, 1])
                with col_tab:
                    if not df_etapas_gl.empty:
                        _exibir_dataframe(df_etapas_gl, hide_index=True)
                    else:
                        st.info("Sem dados de 1ª volta para este piloto.")
                with col_foto:
                    st.image(
                        carregar_imagem_piloto(piloto_gl),
                        caption=piloto_gl,
                        width=150,
                    )

            elif modo_gl == "Geral":
                st.subheader("Média G/L corrida Sprint")
                df_s = ranking_medio_gl_corrida(df_gl, "Sprint")
                if not df_s.empty:
                    df_s.insert(0, "Ranking", range(1, len(df_s) + 1))
                    _exibir_dataframe(
                        df_s.style.apply(colorir_piloto, axis=1).format({
                            "Média G/L Corrida": "{:.1f}",
                            "Média Largada": "{:.1f}",
                        }),
                        hide_index=True,
                    )

                st.subheader("Média G/L corrida Principal")
                df_p = ranking_medio_gl_corrida(df_gl, "Principal")
                if not df_p.empty:
                    df_p.insert(0, "Ranking", range(1, len(df_p) + 1))
                    _exibir_dataframe(
                        df_p.style.apply(colorir_piloto, axis=1).format({
                            "Média G/L Corrida": "{:.1f}",
                            "Média Largada": "{:.1f}",
                        }),
                        hide_index=True,
                    )

                st.subheader("Média G/L 1ª volta")
                df_v1 = ranking_medio_gl_volta1(df_gl)
                if not df_v1.empty:
                    df_v1.insert(0, "Ranking", range(1, len(df_v1) + 1))
                    _exibir_dataframe(
                        df_v1.style.apply(colorir_piloto, axis=1).format({
                            "Média G/L 1ª Volta": "{:.1f}",
                        }),
                        hide_index=True,
                    )

            else:  # Pista
                st.caption(
                    "Nas tabelas por pista usamos só posições ganhas (G/L > 0), "
                    "para a média não se anular entre quem sobe e quem desce."
                )

                st.subheader("Posições ganhas — corrida Sprint por pista")
                df_ps = ranking_pista_gl_corrida(df_gl, "Sprint")
                if not df_ps.empty:
                    df_ps.insert(0, "Ranking", range(1, len(df_ps) + 1))
                    _exibir_dataframe(
                        df_ps.style.format({"Média posições ganhas": "{:.1f}"}),
                        hide_index=True,
                    )

                st.subheader("Posições ganhas — corrida Principal por pista")
                df_pp = ranking_pista_gl_corrida(df_gl, "Principal")
                if not df_pp.empty:
                    df_pp.insert(0, "Ranking", range(1, len(df_pp) + 1))
                    _exibir_dataframe(
                        df_pp.style.format({"Média posições ganhas": "{:.1f}"}),
                        hide_index=True,
                    )

                st.subheader("Posições ganhas — 1ª volta por pista")
                df_pv = ranking_pista_gl_volta1(df_gl)
                if not df_pv.empty:
                    df_pv.insert(0, "Ranking", range(1, len(df_pv) + 1))
                    _exibir_dataframe(
                        df_pv.style.format({"Média posições ganhas": "{:.1f}"}),
                        hide_index=True,
                    )
