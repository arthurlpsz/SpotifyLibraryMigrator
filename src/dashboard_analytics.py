"""Análises da biblioteca musical (Dashboard) e comparador Spotify x Excel ordenado por artista."""

import collections
import datetime
import difflib
import io
import re
import unicodedata

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd


PRIMARY_COLOR = "1B365D"
ALT_ROW_COLOR = "F4F7FA"
BORDER_COLOR = "D0D7DE"

STATUS_STYLES = {
    "Completo": ("D1E7DD", "0F5132"),
    "Parcial na Playlist": ("FFF3CD", "664D03"),
    "Mais faixas no Spotify": ("CFF4FC", "055160"),
    "Edição/Nome Divergente": ("E2E3E5", "383D41"),
    "Não encontrado no Spotify": ("F8D7DA", "842029"),
}


def clean_punct(s: str) -> str:
    s = str(s or "").strip()
    s = s.replace("’", "'").replace("‘", "'").replace("´", "'").replace("`", "'")
    s = s.replace("“", '"').replace("”", '"').replace("…", "...").replace("–", "-").replace("—", "-")
    return s


def norm(s: str) -> str:
    s = clean_punct(s).lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\s*([:+])\s*", r" \1 ", s)
    s = re.sub(r"vol\.(\d)", r"vol. \1", s)
    if len(s) > 1:
        s = re.sub(r"[\.\!]+$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def sort_key_text(s: str) -> str:
    s = clean_punct(s).lower()
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.strip()


def base_title(s: str) -> str:
    s = norm(s)
    s = re.sub(r"\s*[\(\[].*?[\)\]]", "", s)
    s = re.sub(
        r"\s*[-:]\s*(remaster\w*|deluxe\w*|expanded\w*|live\w*|ao vivo|remix\w*|feat\.?.*|ft\.?.*|"
        r"bonus\w*|anniversary\w*|edition\w*|version\w*|radio edit|mono|stereo|single|ep|"
        r"acoustic\w*|acustico|sped up|slowed.*|from .*|explicit.*|special.*|international.*|"
        r"standard.*|complete.*|platinum.*|tenth.*|10th.*|20th.*|35th.*|the goddess.*|"
        r"brighter days.*|bonus track.*|fwd.*|p\.s\.?|track by track).*$",
        "",
        s,
    )
    s = re.sub(
        r"\s+(deluxe edition|deluxe version|deluxe|expanded edition|special edition|"
        r"bonus track version|remastered|track by track|ao vivo|live)$",
        "",
        s,
    )
    s = re.sub(r"[,:]+$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def artist_tokens(s: str) -> set[str]:
    s = norm(s)
    parts = re.split(r"[;,]|\bfeat\.?\b|\bft\.?\b|\bwith\b", s)
    tokens = set()
    for p in parts:
        p = p.strip()
        if p:
            tokens.add(p)
            if " & " in p:
                for sub in p.split(" & "):
                    if sub.strip():
                        tokens.add(sub.strip())
    return tokens


def artists_match(ex_art: str, sp_art: str, tipo: str = "") -> tuple[bool, str]:
    en = norm(ex_art)
    if tipo in ("Compilação", "Álbum") and any(
        k in en for k in ("varios interpretes", "various artists", "grand theft auto")
    ):
        return True, "compilation"
    t1, t2 = artist_tokens(ex_art), artist_tokens(sp_art)
    if not t1 or not t2:
        return False, ""
    if t1 & t2:
        return True, "exact"
    for a in t1:
        for b in t2:
            if len(a) >= 4 and len(b) >= 4 and (a in b or b in a):
                return True, "substring"
            if difflib.SequenceMatcher(None, a, b).ratio() >= 0.85:
                return True, "fuzzy"
    return False, ""


def parse_year(val) -> int | None:
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.year
    s = str(val or "").strip()
    m = re.match(r"(\d{4})", s)
    return int(m.group(1)) if m else None


def fmt_duration(ms_val) -> str:
    try:
        ms = int(float(ms_val))
        sec = ms // 1000
        return f"{sec // 60}:{sec % 60:02d}"
    except Exception:
        return ""


def load_excel_library(file_or_path) -> tuple[list[dict], pd.DataFrame]:
    """Lê todas as abas musicais de Musicas_Curtidas.xlsx e retorna lista de registros e DataFrame."""
    wb = openpyxl.load_workbook(file_or_path, data_only=True)
    rows = []
    for sname in wb.sheetnames:
        if sname.lower() == "dashboard":
            continue
        ws = wb[sname]
        for r in range(2, ws.max_row + 1):
            vals = [ws.cell(r, c).value for c in range(1, 7)]
            if all(v is None or str(v).strip() == "" for v in vals):
                continue
            tipo = str(vals[0] or "").strip()
            qtd = vals[3] if isinstance(vals[3], (int, float)) else 0
            rows.append(
                {
                    "id": f"{sname}!R{r}",
                    "sheet": sname,
                    "row": r,
                    "tipo": tipo,
                    "nome_raw": str(vals[1] or ""),
                    "artista_raw": str(vals[2] or ""),
                    "qtd": int(qtd) if isinstance(vals[3], (int, float)) else 0,
                    "estreia": vals[4],
                    "ano": parse_year(vals[4]),
                    "disco": vals[5],
                }
            )
    return rows, pd.DataFrame(rows)


def compute_excel_dashboard_stats(excel_df: pd.DataFrame) -> dict:
    """Calcula KPIs e séries para o Dashboard da planilha Excel."""
    if excel_df.empty:
        return {
            "total_registros": 0,
            "total_qtd": 0,
            "singles": 0,
            "colecoes": 0,
            "artistas_unicos": 0,
            "por_aba": pd.DataFrame(),
            "por_tipo": pd.DataFrame(),
            "por_ano": pd.DataFrame(),
            "top_artistas": pd.DataFrame(),
        }

    total_reg = len(excel_df)
    total_qtd = int(excel_df["qtd"].sum())
    singles = int((excel_df["tipo"] == "Single").sum())
    colecoes = total_reg - singles

    # Artistas únicos (separando vírgulas)
    art_counter = collections.Counter()
    for _, r in excel_df.iterrows():
        parts = [p.strip() for p in re.split(r"[,;]", str(r["artista_raw"])) if p.strip()]
        for p in parts:
            if norm(p) not in ("varios interpretes", "various artists"):
                art_counter[p] += 1

    por_aba = (
        excel_df.groupby("sheet", sort=False)
        .agg(
            Registros=("id", "count"),
            Singles=("tipo", lambda s: (s == "Single").sum()),
            Colecoes=("tipo", lambda s: (s != "Single").sum()),
            Faixas_QTD=("qtd", "sum"),
        )
        .reset_index()
        .rename(columns={"sheet": "Período (Aba)"})
    )

    por_tipo = (
        excel_df.groupby("tipo")
        .agg(Registros=("id", "count"), Faixas_QTD=("qtd", "sum"))
        .reset_index()
        .rename(columns={"tipo": "Tipo"})
    )

    anos_validos = excel_df.dropna(subset=["ano"]).copy()
    anos_validos["ano"] = anos_validos["ano"].astype(int)
    por_ano = (
        anos_validos.groupby("ano")
        .agg(Registros=("id", "count"), Faixas_QTD=("qtd", "sum"))
        .reset_index()
        .sort_values("ano")
        .rename(columns={"ano": "Ano"})
    )

    top_art = pd.DataFrame(art_counter.most_common(15), columns=["Artista", "Registros"])

    return {
        "total_registros": total_reg,
        "total_qtd": total_qtd,
        "singles": singles,
        "colecoes": colecoes,
        "artistas_unicos": len(art_counter),
        "por_aba": por_aba,
        "por_tipo": por_tipo,
        "por_ano": por_ano,
        "top_artistas": top_art,
    }


def compute_spotify_dashboard_stats(sp_df: pd.DataFrame) -> dict:
    """Calcula métricas do CSV/exportação do Spotify para o Dashboard."""
    if sp_df.empty:
        return {}

    total_tracks = len(sp_df)
    undefined_cnt = int((sp_df["Track Name"].astype(str).str.strip().str.lower() == "undefined").sum())
    dur_ms = pd.to_numeric(sp_df.get("Duration (ms)", 0), errors="coerce").fillna(0).sum()
    total_hours = round(dur_ms / 3_600_000, 1)

    explicit_col = sp_df.get("Explicit", pd.Series(dtype=str)).astype(str).str.lower()
    explicit_pct = round((explicit_col == "true").sum() / total_tracks * 100, 1) if total_tracks else 0.0

    art_counter = collections.Counter()
    for val in sp_df.get("Artist Name(s)", []):
        for a in str(val or "").split(";"):
            a = a.strip()
            if a and a.lower() != "undefined":
                art_counter[a] += 1

    years = sp_df.get("Release Date", pd.Series(dtype=str)).apply(parse_year).dropna().astype(int)
    por_ano = years.value_counts().sort_index().reset_index()
    por_ano.columns = ["Ano", "Faixas"]

    return {
        "total_faixas": total_tracks,
        "albuns_unicos": int(sp_df["Album Name"].nunique()) if "Album Name" in sp_df else 0,
        "artistas_unicos": len(art_counter),
        "duracao_horas": total_hours,
        "explicit_pct": explicit_pct,
        "undefined_cnt": undefined_cnt,
        "top_artistas": pd.DataFrame(art_counter.most_common(15), columns=["Artista", "Faixas"]),
        "por_ano": por_ano,
    }


def compare_libraries(excel_rows: list[dict], sp_df: pd.DataFrame) -> dict:
    """Cruza Excel x Spotify e devolve DataFrames ordenados por artista para todas as abas."""
    csv_rows = sp_df.fillna("").to_dict(orient="records")

    sp_alb_norm = collections.defaultdict(list)
    sp_alb_base = collections.defaultdict(list)
    sp_trk_norm = collections.defaultdict(list)
    sp_trk_base = collections.defaultdict(list)

    for i, r in enumerate(csv_rows):
        an = norm(r.get("Album Name", ""))
        ab = base_title(r.get("Album Name", ""))
        tn = norm(r.get("Track Name", ""))
        tb = base_title(r.get("Track Name", ""))
        if an and an != "undefined":
            sp_alb_norm[an].append(i)
        if ab and ab != "undefined":
            sp_alb_base[ab].append(i)
        if tn and tn != "undefined":
            sp_trk_norm[tn].append(i)
        if tb and tb != "undefined":
            sp_trk_base[tb].append(i)

    sp_matched_by = collections.defaultdict(list)
    ex_matches = {}
    unmatched_pass1 = []

    for x in excel_rows:
        is_alb = x["tipo"] in ("Álbum", "EP", "Compilação")
        xn = norm(x["nome_raw"])
        xb = base_title(x["nome_raw"])
        idx_norm = sp_alb_norm if is_alb else sp_trk_norm
        idx_base = sp_alb_base if is_alb else sp_trk_base

        found = []
        seen_i = set()
        for i in idx_norm.get(xn, []):
            ok_art, art_kind = artists_match(x["artista_raw"], csv_rows[i].get("Artist Name(s)", ""), x["tipo"])
            if ok_art:
                mtype = "exact" if art_kind in ("exact", "compilation") else f"artist_{art_kind}"
                found.append((i, mtype))
                seen_i.add(i)

        if not found and xb:
            for i in idx_base.get(xb, []):
                if i in seen_i:
                    continue
                ok_art, _ = artists_match(x["artista_raw"], csv_rows[i].get("Artist Name(s)", ""), x["tipo"])
                if ok_art:
                    found.append((i, "version_diff"))
                    seen_i.add(i)

        if found:
            ex_matches[x["id"]] = found
            for i, mtype in found:
                sp_matched_by[i].append((x["id"], mtype))
        else:
            unmatched_pass1.append(x)

    for x in unmatched_pass1:
        is_alb = x["tipo"] in ("Álbum", "EP", "Compilação")
        xn = norm(x["nome_raw"])
        xb = base_title(x["nome_raw"])
        found = []
        for i, r in enumerate(csv_rows):
            sp_field = r.get("Album Name", "") if is_alb else r.get("Track Name", "")
            sn = norm(sp_field)
            sb = base_title(sp_field)
            if not sn or sn == "undefined":
                continue
            ok_art, _ = artists_match(x["artista_raw"], r.get("Artist Name(s)", ""), x["tipo"])
            if not ok_art:
                continue
            if len(xn) >= 4 and len(sn) >= 4 and difflib.SequenceMatcher(None, xn, sn).ratio() >= 0.85:
                found.append((i, "fuzzy_title"))
            elif is_alb and len(xb) >= 3 and len(sb) >= 3 and (
                sb.startswith(xb + " ") or sb.startswith(xb + ":") or xb.startswith(sb + " ")
            ):
                found.append((i, "edition_prefix"))
            elif len(xb) >= 6 and len(sb) >= 6 and (xb in sb or sb in xb) and difflib.SequenceMatcher(None, xb, sb).ratio() >= 0.72:
                found.append((i, "partial_title"))
        ex_matches[x["id"]] = found
        for i, mtype in found:
            sp_matched_by[i].append((x["id"], mtype))

    # 1. Faltando no Excel
    uncovered_indices = [i for i in range(len(csv_rows)) if i not in sp_matched_by]
    uncov_alb_counts = collections.Counter(
        (csv_rows[i].get("Album Name", ""), csv_rows[i].get("Artist Name(s)", "")) for i in uncovered_indices
    )
    fe_rows = []
    for i in uncovered_indices:
        r = csv_rows[i]
        tname = str(r.get("Track Name", ""))
        aname = str(r.get("Artist Name(s)", ""))
        alb = str(r.get("Album Name", ""))
        if tname.strip().lower() == "undefined" or not r.get("Track URI"):
            obs = "Registro 'undefined' / sem Track URI no Spotify"
        elif uncov_alb_counts[(alb, aname)] >= 5:
            obs = f"Álbum com {uncov_alb_counts[(alb, aname)]} faixas na playlist"
        else:
            obs = "Faixa avulsa ou álbum não cadastrado"
        fe_rows.append(
            {
                "Faixa (Spotify)": tname,
                "Artista(s) (Spotify)": aname,
                "Álbum (Spotify)": alb,
                "Lançamento": str(r.get("Release Date", "")),
                "Duração": fmt_duration(r.get("Duration (ms)", 0)),
                "Adicionada em": str(r.get("Added At", ""))[:10],
                "ISRC": str(r.get("ISRC", "")),
                "Track URI": str(r.get("Track URI", "")),
                "Observação": obs,
            }
        )
    fe_rows.sort(key=lambda r: (sort_key_text(r["Artista(s) (Spotify)"]), sort_key_text(r["Álbum (Spotify)"]), sort_key_text(r["Faixa (Spotify)"])))

    # 2. Faltando no Spotify
    fs_rows = []
    for x in excel_rows:
        if not ex_matches[x["id"]]:
            obs = f"{x['tipo']} sem faixas encontradas na playlist" if x["tipo"] in ("Álbum", "EP", "Compilação") else "Nenhuma correspondência encontrada na playlist"
            est = x["estreia"].strftime("%Y-%m-%d") if isinstance(x["estreia"], (datetime.datetime, datetime.date)) else str(x["estreia"] or "")
            fs_rows.append(
                {
                    "Aba Excel": x["sheet"],
                    "Linha": x["row"],
                    "TIPO": x["tipo"],
                    "NOME (Excel)": x["nome_raw"],
                    "ARTISTAS/GRUPO (Excel)": x["artista_raw"],
                    "QTD": x["qtd"],
                    "ESTREIA": est,
                    "DISCO": x["disco"] if x["disco"] is not None else "",
                    "Observação": obs,
                }
            )
    fs_rows.sort(key=lambda r: (sort_key_text(r["ARTISTAS/GRUPO (Excel)"]), sort_key_text(r["NOME (Excel)"])))

    # 3. Duplicadas
    dup_rows = []
    ta_groups = collections.defaultdict(list)
    for idx, r in enumerate(csv_rows):
        ta_groups[(norm(r.get("Track Name", "")), norm(r.get("Artist Name(s)", "")))].append((idx + 2, r))
    for (tn, _), items in ta_groups.items():
        if len(items) > 1:
            if tn == "undefined":
                dup_rows.append(
                    {
                        "Origem": "Spotify",
                        "Tipo de Duplicidade": "Registros 'undefined' sem URI",
                        "Título / Faixa": "undefined",
                        "Artista(s)": "",
                        "Álbum / Aba": "Vários / Indisponível",
                        "Ocorrências": len(items),
                        "Detalhe": f"Linhas CSV: {', '.join(str(it[0]) for it in items)}",
                    }
                )
            else:
                dup_rows.append(
                    {
                        "Origem": "Spotify",
                        "Tipo de Duplicidade": "Mesma faixa e artista em álbuns/edições diferentes",
                        "Título / Faixa": items[0][1].get("Track Name", ""),
                        "Artista(s)": items[0][1].get("Artist Name(s)", ""),
                        "Álbum / Aba": " | ".join(f"{it[1].get('Album Name', '')} (L{it[0]})" for it in items),
                        "Ocorrências": len(items),
                        "Detalhe": " | ".join(str(it[1].get("Track URI", "")) for it in items),
                    }
                )
    dup_rows.sort(key=lambda r: (sort_key_text(r["Artista(s)"]), sort_key_text(r["Título / Faixa"])))

    # 4. Divergências
    div_rows = []
    for x in excel_rows:
        if x["nome_raw"] != x["nome_raw"].strip() or x["artista_raw"] != x["artista_raw"].strip():
            div_rows.append(
                {
                    "Categoria": "Espaço Extra (Excel)",
                    "Aba / Linha": x["id"],
                    "Tipo": x["tipo"],
                    "Nome no Excel": repr(x["nome_raw"]),
                    "Nome no Spotify": x["nome_raw"].strip(),
                    "Artista no Excel": repr(x["artista_raw"]),
                    "Artista no Spotify": x["artista_raw"].strip(),
                    "Detalhe": "Espaço extra no início ou fim da célula no Excel",
                }
            )
        matches = ex_matches[x["id"]]
        if not matches:
            continue
        is_alb = x["tipo"] in ("Álbum", "EP", "Compilação")
        r = csv_rows[matches[0][0]]
        mtype = matches[0][1]
        sp_name = r.get("Album Name", "") if is_alb else r.get("Track Name", "")
        sp_art = r.get("Artist Name(s)", "")
        if mtype != "exact":
            div_rows.append(
                {
                    "Categoria": "Versão / Grafia / Edição",
                    "Aba / Linha": x["id"],
                    "Tipo": x["tipo"],
                    "Nome no Excel": x["nome_raw"],
                    "Nome no Spotify": sp_name,
                    "Artista no Excel": x["artista_raw"],
                    "Artista no Spotify": sp_art,
                    "Detalhe": f"Correspondência por {mtype}",
                }
            )
    div_rows.sort(key=lambda r: (sort_key_text(r["Artista no Excel"]), sort_key_text(r["Nome no Excel"])))

    # 5. Conferência de álbuns
    alb_rows = []
    for x in excel_rows:
        if x["tipo"] not in ("Álbum", "EP", "Compilação"):
            continue
        matches = ex_matches[x["id"]]
        sp_cnt = len(matches)
        ex_qtd = x["qtd"]
        if sp_cnt == 0:
            sp_alb_name = "—"
            status = "Não encontrado no Spotify"
            obs = "Nenhuma faixa encontrada"
        else:
            sp_alb_name = " | ".join(sorted({str(csv_rows[i].get("Album Name", "")) for i, _ in matches}))
            has_ver_diff = any(mt != "exact" for _, mt in matches)
            if sp_cnt == ex_qtd:
                status = "Edição/Nome Divergente" if has_ver_diff else "Completo"
                obs = "Todas as faixas presentes"
            elif sp_cnt < ex_qtd:
                status = "Parcial na Playlist"
                obs = f"Faltam {ex_qtd - sp_cnt} faixas"
            else:
                status = "Mais faixas no Spotify"
                obs = f"Spotify tem {sp_cnt - ex_qtd} faixas a mais"
        alb_rows.append(
            {
                "Aba Excel": x["sheet"],
                "TIPO": x["tipo"],
                "Álbum (Excel)": x["nome_raw"],
                "Artista (Excel)": x["artista_raw"],
                "Álbum (Spotify)": sp_alb_name,
                "QTD (Excel)": ex_qtd,
                "Faixas no Spotify": sp_cnt,
                "Diferença": ex_qtd - sp_cnt,
                "Status": status,
                "Observação": obs,
            }
        )
    alb_rows.sort(key=lambda r: (sort_key_text(r["Artista (Excel)"]), sort_key_text(r["Álbum (Excel)"])))

    return {
        "cobertas_spotify": len(sp_matched_by),
        "faltando_excel": pd.DataFrame(fe_rows),
        "faltando_spotify": pd.DataFrame(fs_rows),
        "duplicadas": pd.DataFrame(dup_rows),
        "divergencias": pd.DataFrame(div_rows),
        "conferencia_albuns": pd.DataFrame(alb_rows),
    }


def build_comparison_excel_bytes(comp_result: dict, total_spotify: int, total_excel: int) -> bytes:
    """Gera o arquivo .xlsx formatado com as 6 abas ordenadas por artista."""
    wb = openpyxl.Workbook()
    ws_res = wb.active
    ws_res.title = "Resumo"
    ws_res.views.sheetView[0].showGridLines = True

    hdr_fill = PatternFill(start_color=PRIMARY_COLOR, end_color=PRIMARY_COLOR, fill_type="solid")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    ws_res["A1"] = "Resumo da Comparação (Ordenado por Artista)"
    ws_res["A1"].font = Font(name="Calibri", size=14, bold=True, color=PRIMARY_COLOR)

    summary_rows = [
        ("Faixas no Spotify", total_spotify),
        ("Registros no Excel", total_excel),
        ("Faixas no Spotify cobertas pelo Excel", comp_result["cobertas_spotify"]),
        ("Faltando no Excel", len(comp_result["faltando_excel"])),
        ("Faltando no Spotify", len(comp_result["faltando_spotify"])),
        ("Duplicadas", len(comp_result["duplicadas"])),
        ("Divergências", len(comp_result["divergencias"])),
        ("Álbuns/EPs conferidos", len(comp_result["conferencia_albuns"])),
    ]
    ws_res.cell(3, 1, "Indicador").fill = hdr_fill
    ws_res.cell(3, 1).font = hdr_font
    ws_res.cell(3, 2, "Quantidade").fill = hdr_fill
    ws_res.cell(3, 2).font = hdr_font
    for idx, (label, val) in enumerate(summary_rows, 4):
        ws_res.cell(idx, 1, label)
        c = ws_res.cell(idx, 2, val)
        c.number_format = "#,##0"
    ws_res.column_dimensions["A"].width = 40
    ws_res.column_dimensions["B"].width = 16

    tab_map = [
        ("Faltando no Excel", comp_result["faltando_excel"]),
        ("Faltando no Spotify", comp_result["faltando_spotify"]),
        ("Duplicadas", comp_result["duplicadas"]),
        ("Divergências", comp_result["divergencias"]),
        ("Conferência de álbuns", comp_result["conferencia_albuns"]),
    ]

    alt_fill = PatternFill(start_color=ALT_ROW_COLOR, end_color=ALT_ROW_COLOR, fill_type="solid")
    thin_b = Border(
        left=Side(style="thin", color=BORDER_COLOR),
        right=Side(style="thin", color=BORDER_COLOR),
        top=Side(style="thin", color=BORDER_COLOR),
        bottom=Side(style="thin", color=BORDER_COLOR),
    )

    for title, df in tab_map:
        ws = wb.create_sheet(title)
        ws.views.sheetView[0].showGridLines = True
        ws.freeze_panes = "A2"
        if df.empty:
            ws.cell(1, 1, "Nenhum registro encontrado")
            continue
        for c_idx, col_name in enumerate(df.columns, 1):
            c = ws.cell(1, c_idx, str(col_name))
            c.fill = hdr_fill
            c.font = hdr_font
        for r_idx, row in enumerate(df.itertuples(index=False), 2):
            for c_idx, val in enumerate(row, 1):
                c = ws.cell(r_idx, c_idx, val)
                c.border = thin_b
                if r_idx % 2 == 0:
                    c.fill = alt_fill
                if col_name := df.columns[c_idx - 1]:
                    if col_name == "Status" and str(val) in STATUS_STYLES:
                        bg, fg = STATUS_STYLES[str(val)]
                        c.fill = PatternFill(start_color=bg, end_color=bg, fill_type="solid")
                        c.font = Font(name="Calibri", size=10, bold=True, color=fg)
                        c.alignment = Alignment(horizontal="center")
        for c_idx, col_name in enumerate(df.columns, 1):
            max_len = max([len(str(col_name))] + [len(str(v)) for v in df[col_name].head(100)])
            ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 12), 40)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
