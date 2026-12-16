"""Interface Web Local — Gestão, Exportação, Comparação e Dashboard de Biblioteca Musical."""

from pathlib import Path
import pandas as pd
import plotly.express as px
import streamlit as st

from src.dashboard_analytics import (
    build_comparison_excel_bytes,
    compare_libraries,
    compute_excel_dashboard_stats,
    compute_spotify_dashboard_stats,
    load_excel_library,
)
from src.migrator import run_migration
from src.exporter import (
    dataframe_to_csv_bytes,
    dataframe_to_excel_bytes,
    export_liked_tracks,
    export_playlist_tracks,
    list_user_playlists,
)
from src.spotify_client import (
    DEFAULT_REDIRECT_URI,
    TOKEN_CACHE,
    clear_oauth_token,
    complete_auth_from_url,
    get_authorize_url,
    get_spotify_client,
    get_stored_credentials,
    has_saved_credentials,
    has_valid_token,
    save_credentials,
)

st.set_page_config(
    page_title="sieve",
    page_icon="assets/sieve-icon.png",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    .block-container {
        padding-top: 3.2rem;
        padding-bottom: 2rem;
    }
    [data-testid="stHeaderActionElements"] {
        display: none;
    }
    div[data-testid="stMetricValue"] {
        font-size: 1.75rem;
        font-weight: 700;
        color: #38BDF8;
    }
    .sieve-status-ok {
        background: rgba(56, 189, 248, 0.10);
        border: 1px solid rgba(56, 189, 248, 0.35);
        color: #E0F2FE;
        padding: 0.55rem 0.85rem;
        border-radius: 0.5rem;
        font-size: 0.88rem;
        font-weight: 500;
    }
    div[data-testid="stMetricLabel"] {
        font-size: 0.9rem;
        color: #B3B3B3;
    }
    .stTabs [data-baseweb="tab-list"] {
        gap: 1.2rem;
    }
    .stTabs [data-baseweb="tab"] {
        font-size: 0.98rem;
        font-weight: 600;
        padding-top: 0.6rem;
        padding-bottom: 0.6rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

DEFAULT_XLSX = Path("Musicas_Curtidas.xlsx")

if "exported_df" not in st.session_state:
    st.session_state["exported_df"] = None
if "exported_label" not in st.session_state:
    st.session_state["exported_label"] = ""
if "user_playlists" not in st.session_state:
    st.session_state["user_playlists"] = None


def style_chart(fig, title: str):
    """Padroniza o visual dos gráficos Plotly para máxima legibilidade no tema escuro."""
    fig.update_layout(
        template="plotly_dark",
        title=dict(text=title, font=dict(size=16, color="#FFFFFF")),
        paper_bgcolor="rgba(255,255,255,0.02)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(size=13, color="#E2E8F0"),
        margin=dict(t=55, b=45, l=45, r=25),
        legend=dict(orientation="h", yanchor="bottom", y=-0.22, xanchor="center", x=0.5, title_text=""),
        hoverlabel=dict(bgcolor="#1E293B", font_size=13),
    )
    fig.update_xaxes(showgrid=False, title_font=dict(size=12, color="#94A3B8"))
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.08)", title_font=dict(size=12, color="#94A3B8"))
    return fig


def render_spotify_auth_box(key_prefix: str = "default"):
    """Login OAuth direto na interface em 2 passos."""
    st.info("Conecte sua conta do Spotify em 2 passos para liberar a exportação automática:")
    try:
        auth_url = get_authorize_url()
        st.markdown(f"**Passo 1:** [Clique aqui para autorizar no Spotify]({auth_url})")
    except Exception as exc:
        st.error(f"Erro ao gerar link de login: {exc}")
        return

    with st.form(f"oauth_paste_form_{key_prefix}"):
        callback_url = st.text_input(
            "Passo 2: Cole a URL completa que abriu no navegador (com ?code=...)",
            placeholder="http://127.0.0.1:8888/callback?code=...",
        )
        ok = st.form_submit_button("Concluir Conexão", type="primary")
        if ok:
            try:
                complete_auth_from_url(callback_url)
                st.success("Conectado com sucesso.")
                st.rerun()
            except Exception as exc:
                st.error(f"Não foi possível concluir o login: {exc}")


# ==============================================================================
# SIDEBAR
# ==============================================================================
with st.sidebar:
    st.image("assets/sieve-logo.svg", width=138)
    st.caption("Processamento 100% local — sem envio de dados a sites externos.")

    if has_valid_token():
        st.markdown('<div class="sieve-status-ok">Spotify conectado</div>', unsafe_allow_html=True)
    elif has_saved_credentials():
        st.info("Credenciais salvas (login pendente)")
    else:
        st.warning("Credenciais não configuradas")

    st.divider()
    st.subheader("Arquivos da Biblioteca")

    uploaded_xlsx = st.file_uploader(
        "Planilha Excel (Musicas_Curtidas.xlsx)",
        type=["xlsx"],
        help="Se não enviar, usa o arquivo Musicas_Curtidas.xlsx da pasta do projeto.",
    )
    xlsx_source = uploaded_xlsx if uploaded_xlsx is not None else (DEFAULT_XLSX if DEFAULT_XLSX.exists() else None)

    uploaded_csv = st.file_uploader(
        "CSV do Spotify (opcional)",
        type=["csv"],
        help="Envie um CSV salvo ou exporte direto na aba Exportar do Spotify.",
    )

    if uploaded_csv is not None:
        st.session_state["exported_df"] = pd.read_csv(uploaded_csv)
        st.session_state["exported_label"] = uploaded_csv.name

excel_rows = []
excel_df = pd.DataFrame()
if xlsx_source is not None:
    try:
        excel_rows, excel_df = load_excel_library(xlsx_source)
    except Exception as exc:
        st.sidebar.error(f"Erro ao ler Excel: {exc}")

spotify_df = st.session_state.get("exported_df")

# ==============================================================================
# ABAS PRINCIPAIS
# ==============================================================================
tab_dash, tab_export, tab_compare, tab_migrate, tab_creds = st.tabs(
    [
        "Dashboard",
        "Exportar do Spotify",
        "Comparar Biblioteca",
        "Migrar para o Spotify",
        "Credenciais e Cache",
    ]
)

# ------------------------------------------------------------------------------
# ABA 1: DASHBOARD DA BIBLIOTECA
# ------------------------------------------------------------------------------
with tab_dash:
    st.header("Dashboard da Biblioteca Musical")

    if excel_df.empty and (spotify_df is None or spotify_df.empty):
        st.info("Carregue `Musicas_Curtidas.xlsx` ou exporte uma playlist do Spotify para visualizar as estatísticas.")
    else:
        if not excel_df.empty:
            st.subheader("Planilha (Musicas_Curtidas.xlsx)")
            stats_ex = compute_excel_dashboard_stats(excel_df)

            with st.container(border=True):
                c1, c2, c3, c4, c5 = st.columns(5)
                c1.metric("Registros no Excel", f"{stats_ex['total_registros']:,}".replace(",", "."))
                c2.metric("Faixas (Soma QTD)", f"{stats_ex['total_qtd']:,}".replace(",", "."))
                c3.metric("Singles", f"{stats_ex['singles']:,}".replace(",", "."))
                c4.metric("Álbuns / EPs / Comp.", f"{stats_ex['colecoes']:,}".replace(",", "."))
                c5.metric("Artistas Únicos", f"{stats_ex['artistas_unicos']:,}".replace(",", "."))

            col_a, col_b = st.columns(2)
            with col_a:
                df_aba = stats_ex["por_aba"].rename(columns={"Colecoes": "Álbuns / EPs"})
                fig_aba = px.bar(
                    df_aba,
                    x="Período (Aba)",
                    y=["Singles", "Álbuns / EPs"],
                    barmode="group",
                    text_auto=True,
                    labels={"value": "Registros", "variable": ""},
                    color_discrete_sequence=["#38BDF8", "#818CF8"],
                )
                fig_aba.update_traces(textposition="outside")
                st.plotly_chart(style_chart(fig_aba, "Registros por Período (Abas do Excel)"), width="stretch")

            with col_b:
                fig_tipo = px.pie(
                    stats_ex["por_tipo"],
                    names="Tipo",
                    values="Registros",
                    hole=0.52,
                    color_discrete_sequence=["#38BDF8", "#818CF8", "#22D3EE", "#94A3B8"],
                )
                fig_tipo.update_traces(
                    texttemplate="%{label} %{percent:.1%}",
                    textfont_size=12,
                )
                st.plotly_chart(style_chart(fig_tipo, "Distribuição por Tipo"), width="stretch")

            col_c, col_d = st.columns(2)
            with col_c:
                if not stats_ex["por_ano"].empty:
                    fig_ano = px.area(
                        stats_ex["por_ano"],
                        x="Ano",
                        y="Registros",
                        color_discrete_sequence=["#38BDF8"],
                    )
                    fig_ano.update_traces(line=dict(width=2.5))
                    st.plotly_chart(style_chart(fig_ano, "Evolução por Ano de Estreia"), width="stretch")

            with col_d:
                if not stats_ex["top_artistas"].empty:
                    fig_art = px.bar(
                        stats_ex["top_artistas"].sort_values("Registros"),
                        x="Registros",
                        y="Artista",
                        orientation="h",
                        text_auto=True,
                        color_discrete_sequence=["#38BDF8"],
                    )
                    fig_art.update_traces(textposition="outside")
                    st.plotly_chart(style_chart(fig_art, "Top 15 Artistas na Planilha"), width="stretch")

        if spotify_df is not None and not spotify_df.empty:
            st.divider()
            st.subheader(f"Spotify — {st.session_state['exported_label'] or 'Exportação Atual'}")
            stats_sp = compute_spotify_dashboard_stats(spotify_df)

            with st.container(border=True):
                s1, s2, s3, s4, s5 = st.columns(5)
                s1.metric("Faixas no Spotify", f"{stats_sp['total_faixas']:,}".replace(",", "."))
                s2.metric("Álbuns Únicos", f"{stats_sp['albuns_unicos']:,}".replace(",", "."))
                s3.metric("Artistas Únicos", f"{stats_sp['artistas_unicos']:,}".replace(",", "."))
                s4.metric("Duração Total", f"{stats_sp['duracao_horas']} h")
                s5.metric("Faixas Explicit", f"{stats_sp['explicit_pct']}%")

            if stats_sp["undefined_cnt"] > 0:
                st.warning(f"Detectados {stats_sp['undefined_cnt']} registro(s) `undefined` (arquivos locais ou faixas indisponíveis).")

            sc1, sc2 = st.columns(2)
            with sc1:
                if not stats_sp["top_artistas"].empty:
                    fig_sp_art = px.bar(
                        stats_sp["top_artistas"].sort_values("Faixas"),
                        x="Faixas",
                        y="Artista",
                        orientation="h",
                        text_auto=True,
                        color_discrete_sequence=["#38BDF8"],
                    )
                    fig_sp_art.update_traces(textposition="outside")
                    st.plotly_chart(style_chart(fig_sp_art, "Top 15 Artistas no Spotify"), width="stretch")
            with sc2:
                if not stats_sp["por_ano"].empty:
                    fig_sp_yr = px.bar(
                        stats_sp["por_ano"],
                        x="Ano",
                        y="Faixas",
                        color_discrete_sequence=["#38BDF8"],
                    )
                    st.plotly_chart(style_chart(fig_sp_yr, "Faixas por Ano de Lançamento (Spotify)"), width="stretch")

# ------------------------------------------------------------------------------
# ABA 2: EXPORTAÇÃO PRÓPRIA DO SPOTIFY
# ------------------------------------------------------------------------------
with tab_export:
    st.header("Exportação Direta do Spotify")
    st.write(
        "Exporte todas as suas Músicas Curtidas ou qualquer Playlist pela Spotify Web API, "
        "sem limite de 1.000 faixas e sem compartilhar dados com terceiros."
    )

    if not has_saved_credentials():
        st.warning("Configure primeiro seu `Client ID` e `Client Secret` na aba **Credenciais e Cache**.")
    elif not has_valid_token():
        render_spotify_auth_box("export")
    else:
        # Carrega automaticamente as playlists na primeira abertura da aba autenticada
        if st.session_state["user_playlists"] is None:
            try:
                with st.spinner("Buscando suas playlists no Spotify..."):
                    sp_client = get_spotify_client(interactive=False, open_browser=False)
                    st.session_state["user_playlists"] = list_user_playlists(sp_client)
            except Exception as exc:
                st.error(f"Erro ao carregar playlists automaticamente: {exc}")

        modo = st.radio(
            "Fonte para exportação:",
            ["Playlist da minha conta", "Músicas Curtidas (Saved Tracks)", "Playlist por Link / ID"],
            horizontal=True,
        )

        selected_playlist_id = None
        selected_playlist_name = "Musicas_Curtidas_Spotify"

        if modo == "Playlist da minha conta":
            pls = st.session_state.get("user_playlists") or []
            col_sel, col_ref = st.columns([5, 1])
            with col_ref:
                st.write("")
                if st.button("Atualizar lista"):
                    try:
                        sp_client = get_spotify_client(interactive=False, open_browser=False)
                        st.session_state["user_playlists"] = list_user_playlists(sp_client)
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Erro ao atualizar: {exc}")

            if pls:
                options = {f"{p['name']} ({p['tracks_total']} faixas)": p for p in pls}
                with col_sel:
                    choice = st.selectbox("Selecione a playlist:", list(options.keys()))
                chosen = options[choice]
                selected_playlist_id = chosen["id"]
                selected_playlist_name = chosen["name"]

                with st.container(border=True):
                    img_col, info_col = st.columns([1, 5])
                    with img_col:
                        if chosen.get("image_url"):
                            st.image(chosen["image_url"], width=110)
                        else:
                            st.caption("Sem capa")
                    with info_col:
                        st.subheader(chosen["name"])
                        st.write(f"**Faixas:** {chosen['tracks_total']}  |  **Criador:** {chosen['owner'] or 'Você'}")
                        vis = "Pública" if chosen["public"] else "Privada"
                        ext_url = chosen.get("external_url", "")
                        if ext_url:
                            st.caption(f"Visibilidade: {vis}  •  [Abrir no Spotify]({ext_url})")
                        else:
                            st.caption(f"Visibilidade: {vis}")

        elif modo == "Playlist por Link / ID":
            pl_input = st.text_input("Cole o link ou ID da playlist do Spotify:")
            if pl_input:
                selected_playlist_id = pl_input
                selected_playlist_name = "Playlist_Spotify"

        if st.button("Iniciar Exportação Completa", type="primary"):
            try:
                sp_client = get_spotify_client(interactive=False, open_browser=False)
                prog = st.progress(0, text="Conectando ao Spotify...")

                def on_progress(done, total):
                    pct = min(done / max(total, 1), 1.0)
                    prog.progress(pct, text=f"Exportando... {done} de {total} faixas")

                if modo == "Músicas Curtidas (Saved Tracks)":
                    df_out = export_liked_tracks(sp_client, progress_callback=on_progress)
                    label = "Músicas Curtidas (Spotify)"
                else:
                    if not selected_playlist_id:
                        st.error("Selecione ou informe uma playlist antes de exportar.")
                        st.stop()
                    df_out = export_playlist_tracks(sp_client, selected_playlist_id, progress_callback=on_progress)
                    label = selected_playlist_name

                prog.progress(1.0, text=f"Concluído: {len(df_out)} faixas exportadas.")
                st.session_state["exported_df"] = df_out
                st.session_state["exported_label"] = label
                st.session_state["export_just_done"] = len(df_out)
                st.rerun()
            except Exception as exc:
                st.error(f"Erro durante a exportação: {exc}")

    exported_count = st.session_state.pop("export_just_done", None)
    if exported_count is not None:
        st.success(f"{exported_count} faixas exportadas com sucesso.")

    spotify_df = st.session_state.get("exported_df")
    if spotify_df is not None and not spotify_df.empty:
        st.divider()
        st.subheader(f"Prévia: {st.session_state['exported_label']} ({len(spotify_df)} faixas)")
        st.dataframe(spotify_df.head(100), width="stretch")

        dl1, dl2 = st.columns(2)
        with dl1:
            st.download_button(
                "Baixar CSV (.csv)",
                data=dataframe_to_csv_bytes(spotify_df),
                file_name="Playlist.csv",
                mime="text/csv",
            )
        with dl2:
            st.download_button(
                "Baixar Excel (.xlsx)",
                data=dataframe_to_excel_bytes(spotify_df),
                file_name="Spotify_Export.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

# ------------------------------------------------------------------------------
# ABA 3: COMPARAÇÃO INTEGRADA
# ------------------------------------------------------------------------------
with tab_compare:
    st.header("Comparar Musicas_Curtidas.xlsx × Spotify")

    if excel_df.empty or spotify_df is None or spotify_df.empty:
        st.info("Carregue `Musicas_Curtidas.xlsx` e uma exportação/CSV do Spotify para comparar.")
    else:
        if st.button("Executar Comparação Completa (Ordenada por Artista)", type="primary"):
            with st.spinner("Cruzando faixas, álbuns, versões e duplicidades..."):
                st.session_state["comp_result"] = compare_libraries(excel_rows, spotify_df)

        comp = st.session_state.get("comp_result")
        if comp:
            with st.container(border=True):
                m1, m2, m3, m4, m5 = st.columns(5)
                m1.metric("Cobertas no Excel", comp["cobertas_spotify"])
                m2.metric("Faltando no Excel", len(comp["faltando_excel"]))
                m3.metric("Faltando no Spotify", len(comp["faltando_spotify"]))
                m4.metric("Duplicadas", len(comp["duplicadas"]))
                m5.metric("Divergências", len(comp["divergencias"]))

            xlsx_bytes = build_comparison_excel_bytes(comp, len(spotify_df), len(excel_rows))
            st.download_button(
                "Baixar Relatório Completo (.xlsx com 6 abas)",
                data=xlsx_bytes,
                file_name="Comparacao_Spotify_Musicas_Curtidas_Por_Artista.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )

            sub_tabs = st.tabs(
                [
                    f"Faltando no Excel ({len(comp['faltando_excel'])})",
                    f"Faltando no Spotify ({len(comp['faltando_spotify'])})",
                    f"Duplicadas ({len(comp['duplicadas'])})",
                    f"Divergências ({len(comp['divergencias'])})",
                    f"Conferência de Álbuns ({len(comp['conferencia_albuns'])})",
                ]
            )
            keys = ["faltando_excel", "faltando_spotify", "duplicadas", "divergencias", "conferencia_albuns"]
            for st_tab, key in zip(sub_tabs, keys):
                with st_tab:
                    st.dataframe(comp[key], width="stretch")

# ------------------------------------------------------------------------------
# ABA 4: MIGRAR PARA O SPOTIFY
# ------------------------------------------------------------------------------
with tab_migrate:
    st.header("Migrar Musicas_Curtidas.xlsx para o Spotify")
    st.write(
        "Busca e adiciona as faixas e álbuns da sua planilha às **Músicas Curtidas** do Spotify, "
        "salvando o andamento em `progress.json`."
    )
    if excel_df.empty:
        st.info("Carregue `Musicas_Curtidas.xlsx` para habilitar a migração.")
    elif not has_saved_credentials():
        st.warning("Configure suas credenciais na aba **Credenciais e Cache** antes de migrar.")
    elif not has_valid_token():
        render_spotify_auth_box("migrate")
    else:
        escopo_opcoes = ["Planilha inteira (Musicas_Curtidas.xlsx)"]
        df_faltando_sp = pd.DataFrame()
        if spotify_df is not None and not spotify_df.empty:
            comp_mig = compare_libraries(excel_df, spotify_df)
            df_faltando_sp = comp_mig["faltando_spotify"]
            if not df_faltando_sp.empty:
                escopo_opcoes.insert(0, f"Apenas o que falta no Spotify ({len(df_faltando_sp)} registros)")

        escopo = st.radio("O que você deseja enviar:", escopo_opcoes, horizontal=True)

        c_opt1, c_opt2, c_opt3 = st.columns(3)
        with c_opt1:
            use_progress = st.checkbox("Pular itens já salvos em progress.json", value=True)
        with c_opt2:
            dry_run = st.checkbox("Modo simulação (apenas testar buscas)", value=False)
        with c_opt3:
            clear_first = st.checkbox("Apagar curtidas atuais antes", value=False)

        if clear_first and not dry_run:
            st.warning("Atenção: todas as suas Músicas Curtidas atuais no Spotify serão removidas antes de iniciar.")

        if escopo.startswith("Apenas o que falta"):
            # Reconstrói as linhas originais do excel_df correspondentes ao que falta no Spotify
            chaves_faltando = set(
                zip(
                    df_faltando_sp["Nome"].astype(str).str.strip(),
                    df_faltando_sp["Artista"].astype(str).str.strip(),
                )
            )
            df_target = excel_df[
                excel_df.apply(
                    lambda r: (str(r.get("NOME", "")).strip(), str(r.get("ARTISTAS/GRUPO", "")).strip()) in chaves_faltando,
                    axis=1,
                )
            ].copy()
        else:
            df_target = excel_df.copy()

        st.caption(f"Registros selecionados para processamento: **{len(df_target)}**")

        if st.button("Iniciar Migração para o Spotify", type="primary"):
            if df_target.empty:
                st.info("Nenhum registro pendente para enviar.")
            else:
                prog_bar = st.progress(0, text="Preparando migração...")

                def on_mig_progress(done: int, total: int, label: str):
                    pct = min(done / max(total, 1), 1.0)
                    prog_bar.progress(pct, text=f"Processando {done} de {total}: {label}")

                res_mig = run_migration(
                    df_target,
                    use_progress=use_progress,
                    dry_run=dry_run,
                    clear_library_first=clear_first,
                    progress_callback=on_mig_progress,
                )
                st.session_state["migration_result"] = res_mig

        res_mig = st.session_state.get("migration_result")
        if res_mig:
            st.divider()
            prefixo = "[Simulação] " if res_mig["dry_run"] else ""
            st.subheader(f"{prefixo}Resumo da Migração")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Singles Adicionados", res_mig["added_tracks"])
            m2.metric("Álbuns Adicionados", res_mig["added_albums"])
            m3.metric("Pulados (progress.json)", res_mig["skipped"])
            m4.metric("Não Encontrados", len(res_mig["not_found"]))

            if not res_mig["not_found"].empty:
                with st.expander(f"Ver itens não encontrados ({len(res_mig['not_found'])})"):
                    st.dataframe(res_mig["not_found"], width="stretch")

            if not res_mig["errors"].empty:
                with st.expander(f"Ver erros durante o envio ({len(res_mig['errors'])})"):
                    st.dataframe(res_mig["errors"], width="stretch")

# ------------------------------------------------------------------------------
# ABA 5: CREDENCIAIS & CACHE
# ------------------------------------------------------------------------------
with tab_creds:
    st.header("Credenciais do Spotify e Cache Local")
    cid_cur, csec_cur, ruri_cur = get_stored_credentials()

    with st.form("creds_form"):
        cid_in = st.text_input("Spotify Client ID", value=cid_cur or "")
        csec_in = st.text_input("Spotify Client Secret", value=csec_cur or "", type="password")
        ruri_in = st.text_input("Redirect URI", value=ruri_cur or DEFAULT_REDIRECT_URI)
        submitted = st.form_submit_button("Salvar no Keyring Local")
        if submitted:
            try:
                save_credentials(cid_in, csec_in, ruri_in)
                st.success("Credenciais salvas com segurança.")
                st.rerun()
            except Exception as exc:
                st.error(f"Erro ao salvar: {exc}")

    st.divider()
    st.subheader("Token OAuth e Cache")
    st.caption(f"Local do token atual: `{TOKEN_CACHE}`")
    c_tok, c_a, c_b = st.columns(3)
    with c_tok:
        if st.button("Resetar Token OAuth"):
            if clear_oauth_token():
                st.session_state["user_playlists"] = None
                st.success("Token OAuth removido.")
                st.rerun()
            else:
                st.info("Nenhum token OAuth salvo encontrado.")
    with c_a:
        if st.button("Limpar spotify_cache.json"):
            p = Path("spotify_cache.json")
            if p.exists():
                p.unlink()
                st.success("spotify_cache.json removido.")
            else:
                st.info("spotify_cache.json não encontrado.")
    with c_b:
        if st.button("Limpar progress.json"):
            p = Path("progress.json")
            if p.exists():
                p.unlink()
                st.success("progress.json removido.")
            else:
                st.info("progress.json não encontrado.")
