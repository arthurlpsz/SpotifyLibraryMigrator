"""Serviço de migração de faixas e álbuns da planilha para as Músicas Curtidas do Spotify."""

from typing import Callable, Optional
import pandas as pd

from src.album_matcher import choose_best_album, search_album, search_album_fallback
from src.spotify_client import add_album, delete_all_saved_tracks, like_track
from src.storage import (
    album_search_cache,
    load_progress,
    save_cache,
    save_progress,
    search_cache,
)
from src.track_matcher import choose_best, search_spotify, search_spotify_fallback
from src.utils import is_collection, parse_discs


def build_progress_id(row: dict) -> str:
    """Cria um identificador único para o progresso (incluindo seleção de discos)."""
    progress_discs = parse_discs(row.get("DISCO"))
    if progress_discs is None:
        disco_progress = ""
    else:
        disco_progress = ",".join(str(disc) for disc in sorted(progress_discs))
    return f"{row['NOME']}|{row['ARTISTAS/GRUPO']}|{disco_progress}"


def find_best_match(row: dict):
    """Decide se a linha é faixa ou coleção e busca a melhor correspondência no Spotify."""
    tipo = str(row.get("TIPO", "")).lower()

    if is_collection(tipo):
        results = search_album(
            row["NOME"],
            row["ARTISTAS/GRUPO"],
            tipo,
            album_search_cache=album_search_cache,
        )
        best = choose_best_album(row, results, debug=False)
        if not best:
            fallback_results = search_album_fallback(
                row["NOME"],
                album_search_cache=album_search_cache,
            )
            merged = {a.get("id"): a for a in results if a.get("id")}
            merged.update({a.get("id"): a for a in fallback_results if a.get("id")})
            best = choose_best_album(row, list(merged.values()), debug=False)
        return ("album", best["id"]) if best else None

    results = search_spotify(
        row["NOME"],
        row["ARTISTAS/GRUPO"],
        allow_compilation=False,
        search_cache=search_cache,
        debug=False,
    )
    best, _ = choose_best(row, results, debug=False)
    if not best:
        fallback_results = search_spotify_fallback(
            row["NOME"],
            allow_compilation=False,
            search_cache=search_cache,
        )
        merged = {t.get("id"): t for t in results if t.get("id")}
        merged.update({t.get("id"): t for t in fallback_results if t.get("id")})
        best, _ = choose_best(row, list(merged.values()), debug=False)
    return ("track", best["id"]) if best else None


def run_migration(
    df: pd.DataFrame,
    use_progress: bool = True,
    dry_run: bool = False,
    clear_library_first: bool = False,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
) -> dict:
    """Executa a migração de um DataFrame (formato Excel) para o Spotify."""
    if clear_library_first and not dry_run:
        delete_all_saved_tracks()

    progress = load_progress() if use_progress else set()
    records = df.to_dict(orient="records")
    total = len(records)

    added_tracks = 0
    added_albums = 0
    skipped = 0
    not_found = []
    errors = []

    try:
        for idx, row in enumerate(records, start=1):
            nome = str(row.get("NOME", "")).strip()
            artista = str(row.get("ARTISTAS/GRUPO", "")).strip()
            pid = build_progress_id(row)

            if progress_callback:
                progress_callback(idx - 1, total, f"{nome} — {artista}")

            if use_progress and pid in progress:
                skipped += 1
                continue

            try:
                match = find_best_match(row)
                if not match:
                    not_found.append(
                        {
                            "Aba": row.get("__aba", ""),
                            "Tipo": row.get("TIPO", ""),
                            "Nome": nome,
                            "Artista": artista,
                        }
                    )
                    continue

                kind, spotify_id = match
                if not dry_run:
                    if kind == "track":
                        like_track(spotify_id)
                        added_tracks += 1
                    else:
                        selected_discs = parse_discs(row.get("DISCO"))
                        add_album(spotify_id, selected_discs=selected_discs)
                        added_albums += 1

                    if use_progress:
                        progress.add(pid)
                else:
                    if kind == "track":
                        added_tracks += 1
                    else:
                        added_albums += 1

                if idx % 10 == 0:
                    save_cache()
                    if use_progress and not dry_run:
                        save_progress(progress)

            except Exception as exc:
                errors.append(
                    {
                        "Nome": nome,
                        "Artista": artista,
                        "Erro": str(exc),
                    }
                )

        if progress_callback:
            progress_callback(total, total, "Concluído")
    finally:
        save_cache()
        if use_progress and not dry_run:
            save_progress(progress)

    return {
        "total": total,
        "added_tracks": added_tracks,
        "added_albums": added_albums,
        "skipped": skipped,
        "not_found": pd.DataFrame(not_found),
        "errors": pd.DataFrame(errors),
        "dry_run": dry_run,
    }
