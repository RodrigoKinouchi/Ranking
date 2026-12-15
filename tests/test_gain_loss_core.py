from pathlib import Path

from gain_loss_core import (
    ETAPAS_GAIN_LOSS_2026,
    IGNORAR_GL_VOLTA1,
    _resolve_grid_path,
    _resolve_lap_path,
    carregar_gain_loss_2026,
    dataframe_registros,
    extrair_grid_pdf,
    extrair_lap_chart_csv,
    metricas_piloto,
    ranking_medio_gl_volta1,
    ranking_pista_gl_volta1,
    tabela_piloto_por_etapa,
)


PASTA = Path("gainlossfirstlap")


def test_etapas_excluem_endurance():
    assert 9 not in ETAPAS_GAIN_LOSS_2026
    assert 11 in ETAPAS_GAIN_LOSS_2026
    assert 12 in ETAPAS_GAIN_LOSS_2026


def test_grid_pole_bate_com_lap1_na_maioria():
    if not PASTA.is_dir():
        return
    ok = 0
    total = 0
    for etapa in ETAPAS_GAIN_LOSS_2026:
        for prova, sprint in ((1, True), (2, False)):
            gp = _resolve_grid_path(PASTA, etapa, prova)
            lp = _resolve_lap_path(PASTA, etapa, sprint)
            if not gp or not lp:
                continue
            total += 1
            pole = next(
                (n for n, p in extrair_grid_pdf(gp).items() if p == 1), None
            )
            leader = next(
                (n for n, p in extrair_lap_chart_csv(lp).get(1, {}).items() if p == 1),
                None,
            )
            if pole == leader:
                ok += 1
    # Divergências reais (pole não lidera a volta 1):
    # ET6 Principal #38 x #121; ET11 Principal #83 x #7.
    assert total >= 20
    assert ok >= total - 2


def test_etapa12_tem_chegada_oficial():
    """Resultado ET12 não vem em tabela; a chegada sai do texto do PDF."""
    if not PASTA.is_dir():
        return
    df = dataframe_registros(carregar_gain_loss_2026(PASTA, {}))
    sprint = df[(df["Etapa"] == 12) & (df["Tipo"] == "Sprint") & (df["Numeral"] == 19)]
    principal = df[(df["Etapa"] == 12) & (df["Tipo"] == "Principal") & (df["Numeral"] == 85)]
    assert not sprint.empty and int(sprint.iloc[0]["Chegada"]) == 1
    assert not principal.empty and int(principal.iloc[0]["Chegada"]) == 1
    assert (df["Etapa"] == 11).any()
    assert set(df.loc[df["Etapa"] == 11, "Pista"]) == {"Velopark"}
    assert set(df.loc[df["Etapa"] == 12, "Pista"]) == {"Interlagos"}


def test_carregar_gera_gl_volta1():
    if not PASTA.is_dir():
        return
    regs = carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={30: "Cesar Ramos"})
    assert regs
    df = dataframe_registros(regs)
    assert "G/L Volta 1" in df.columns
    assert df["Etapa"].isin(ETAPAS_GAIN_LOSS_2026).all()
    assert not (df["Etapa"] == 9).any()
    ranking = ranking_medio_gl_volta1(df)
    assert not ranking.empty


def test_exclui_numerais_e_usa_nomes():
    if not PASTA.is_dir():
        return
    regs = carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={})
    df = dataframe_registros(regs)
    assert not df["Numeral"].isin([54, 72]).any()
    assert not df["Piloto"].astype(str).str.startswith("#").any()
    # Aliases pedidos
    por_num = df.drop_duplicates("Numeral").set_index("Numeral")["Piloto"]
    if 111 in por_num.index:
        assert por_num.loc[111] == "Rubens Barrichello"
    if 33 in por_num.index:
        assert por_num.loc[33] == "Nelson Piquet Jr"
    if 51 in por_num.index:
        assert por_num.loc[51] == "Atila Abreu"


def test_dnf_nao_entra_gl_corrida():
    """NC conhecidos (ex.: Cesar #30 na Principal Cuiabá) sem G/L de corrida."""
    if not PASTA.is_dir():
        return
    regs = carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={30: "Cesar Ramos"})
    df = dataframe_registros(regs)
    row = df[(df["Etapa"] == 5) & (df["Tipo"] == "Principal") & (df["Numeral"] == 30)]
    assert not row.empty
    assert row["G/L Corrida"].isna().all()


def test_pista_usa_apenas_gl_positivo():
    if not PASTA.is_dir():
        return
    df = dataframe_registros(carregar_gain_loss_2026(PASTA, {}))
    ranking = ranking_pista_gl_volta1(df)
    assert "Média posições ganhas" in ranking.columns
    assert "Total posições ganhas" in ranking.columns
    assert (ranking["Média posições ganhas"] >= 0).all()
    assert (ranking["Total posições ganhas"] >= 0).all()


def _assert_piloto_v1_ignoradas(df, numeral: int, piloto: str, chaves: set[tuple[int, str]], celulas: list[tuple[int, str]]):
    """Valida * na tabela e exclusão das amostras da média/ranking V1."""
    sub = df[df["Numeral"] == numeral]
    assert not sub.empty
    marcadas = sub[sub["Ignorar V1"]]
    assert len(marcadas) == len(chaves)
    assert set(zip(marcadas["Etapa"], marcadas["Tipo"])) == chaves

    tabela = tabela_piloto_por_etapa(df, piloto)
    for etapa, col in celulas:
        assert str(tabela[tabela["Etapa"] == etapa].iloc[0][col]).endswith("*")

    mets = metricas_piloto(df, piloto)
    validas = sub.loc[~sub["Ignorar V1"] & sub["G/L Volta 1"].notna(), "G/L Volta 1"]
    assert mets["Média G/L 1ª volta"] == float(validas.mean())

    ranking = ranking_medio_gl_volta1(df)
    row_rank = ranking[ranking["Piloto"] == piloto]
    assert not row_rank.empty
    assert int(row_rank.iloc[0]["Amostras"]) == len(validas)


def test_camilo_incidentes_fora_da_media_com_asterisco():
    """Sprint ET2/ET4 e Principal ET5 do #21 ficam na tabela com * e fora da média."""
    if not PASTA.is_dir():
        return
    assert (21, 2, "Sprint") in IGNORAR_GL_VOLTA1
    assert (21, 4, "Sprint") in IGNORAR_GL_VOLTA1
    assert (21, 5, "Principal") in IGNORAR_GL_VOLTA1

    df = dataframe_registros(
        carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={21: "Thiago Camilo"})
    )
    _assert_piloto_v1_ignoradas(
        df,
        21,
        "Thiago Camilo",
        {(2, "Sprint"), (4, "Sprint"), (5, "Principal")},
        [(2, "G/L V1 Sprint"), (4, "G/L V1 Sprint"), (5, "G/L V1 Principal")],
    )


def test_massa_incidentes_fora_da_media_com_asterisco():
    """Sprint ET6 e Principal ET7 do #19 ficam na tabela com * e fora da média."""
    if not PASTA.is_dir():
        return
    assert (19, 6, "Sprint") in IGNORAR_GL_VOLTA1
    assert (19, 7, "Principal") in IGNORAR_GL_VOLTA1

    df = dataframe_registros(
        carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={19: "Felipe Massa"})
    )
    _assert_piloto_v1_ignoradas(
        df,
        19,
        "Felipe Massa",
        {(6, "Sprint"), (7, "Principal")},
        [(6, "G/L V1 Sprint"), (7, "G/L V1 Principal")],
    )


def test_bartz_velopark_principal_fora_da_media():
    """Corrida 2 do Velopark (#24) fica na tabela com * e fora da média de 1ª volta."""
    if not PASTA.is_dir():
        return
    assert (24, 11, "Principal") in IGNORAR_GL_VOLTA1

    df = dataframe_registros(
        carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={24: "Felipe Bartz"})
    )
    _assert_piloto_v1_ignoradas(
        df,
        24,
        "Felipe Bartz",
        {(11, "Principal")},
        [(11, "G/L V1 Principal")],
    )


def test_salas_incidentes_fora_da_media_com_asterisco():
    """Principal ET5 e ET7 do #85 ficam na tabela com * e fora da média."""
    if not PASTA.is_dir():
        return
    assert (85, 5, "Principal") in IGNORAR_GL_VOLTA1
    assert (85, 7, "Principal") in IGNORAR_GL_VOLTA1

    df = dataframe_registros(
        carregar_gain_loss_2026(PASTA, mapa_numeral_piloto={85: "Guilherme Salas"})
    )
    _assert_piloto_v1_ignoradas(
        df,
        85,
        "Guilherme Salas",
        {(5, "Principal"), (7, "Principal")},
        [(5, "G/L V1 Principal"), (7, "G/L V1 Principal")],
    )
