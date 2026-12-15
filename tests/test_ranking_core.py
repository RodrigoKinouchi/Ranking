import pandas as pd

from ranking_core import (
    _piloto_qualifying_de_tokens,
    _tempo_q1_endurance,
    carregar_ignorar_qualifying,
    colunas_protegidas_descarte,
    corridas_logicas_da_etapa,
    detectar_ultima_corrida,
    normalizar_pdf_stockcar_2026,
)


def test_detectar_ultima_corrida():
    df = pd.DataFrame({
        "1": [80, 0, "."],
        "2": [55, 0, "."],
        "3": [pd.NA, pd.NA, "."],
    })
    assert detectar_ultima_corrida(df, fallback=1) == 2


def test_normalizar_pdf_colunas_corridas():
    raw = pd.DataFrame([[1, 2, 3, 4, 5, ".", 80, 55, "", 200]])
    raw.columns = list(range(10))
    out = normalizar_pdf_stockcar_2026(raw)
    assert "pole_1" in out.columns
    assert "1" in out.columns


def test_normalizar_pdf_descarte_antes_da_etapa_final():
    """Descarte entre o penúltimo fim de semana e a etapa final (ex.: pós-etapa 12)."""
    raw = pd.DataFrame(
        [[1, 2, "A", "B", "Q", ".", 10, 20, 13, ".", 32, 10, 100]]
    )
    raw.columns = ["titulo"] + [float("nan")] * 12
    out = normalizar_pdf_stockcar_2026(raw)
    assert list(out.columns) == [
        "Posição", "Numeral", "Piloto", "Equipe", "Modelo",
        "pole_1", "1", "2", "Descarte", "pole_2", "3", "4", "Soma",
    ]
    assert out.iloc[0]["3"] == 32
    assert out.iloc[0]["4"] == 10
    assert out.iloc[0]["Descarte"] == 13


def test_normalizar_pdf_descarte_no_fim_sem_etapa_final():
    """Antes da etapa final, o Descarte é a última coluna antes da Soma."""
    raw = pd.DataFrame([[1, 2, "A", "B", "Q", ".", 42, 51, 13, 964]])
    raw.columns = ["titulo"] + [float("nan")] * 9
    out = normalizar_pdf_stockcar_2026(raw)
    assert list(out.columns)[-5:] == ["pole_1", "1", "2", "Descarte", "Soma"]
    assert out.iloc[0]["Descarte"] == 13
    assert out.iloc[0]["2"] == 51


def test_normalizar_pdf_soma_com_cabecalho_nan():
    raw = pd.DataFrame([[1, 2, "A", "B", "Q", ".", 80, 55, 135]])
    raw.columns = ["titulo"] + [float("nan")] * 8
    out = normalizar_pdf_stockcar_2026(raw)
    assert list(out.columns)[-4:] == ["pole_1", "1", "2", "Soma"]


def test_etapa_9_sao_corridas_17_e_18():
    assert corridas_logicas_da_etapa(9) == (17, 18)


def test_descarte_2026_protege_endurance_quando_ja_correu():
    cols = colunas_protegidas_descarte(
        endurance_etapas=[9],
        proteger_ultimas_concluidas=False,
        ultima_corrida=18,
        total_corridas_ano=24,
        coluna_fn=str,
    )
    assert "17" in cols
    assert "18" in cols
    assert "16" not in cols
    assert "23" not in cols


def test_descarte_2026_ainda_sem_endurance():
    cols = colunas_protegidas_descarte(
        endurance_etapas=[9],
        proteger_ultimas_concluidas=False,
        ultima_corrida=14,
        total_corridas_ano=24,
        coluna_fn=str,
    )
    assert cols == set()


def test_qualifying_endurance_so_titular_e_tempo_q1():
    tokens = "CESAR RAMOS / NICOLAS COSTA MERCADO LIVRE RACING S 3:52.936 1:56.691 1:56.245".split()
    assert _piloto_qualifying_de_tokens(tokens) == "Cesar Ramos"
    assert _tempo_q1_endurance(tokens) == "1:56.691"


def test_carregar_ignorar_qualifying_xlsx():
    ign = carregar_ignorar_qualifying("qualifying2026")
    if not ign:
        return
    assert 10 in ign
    assert 30 in ign[10]
    assert 1 in ign
    assert 121 in ign[1]
    assert 0 in ign[7]  # Cacá Bueno (#0)
