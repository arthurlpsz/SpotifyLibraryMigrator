"""Exportação completa de músicas curtidas e playlists diretamente pela Spotify Web API."""

import io
import re
import pandas as pd

from src.spotify_client import spotify_call


EXPORT_COLUMNS = [
    "Track URI",
    "ISRC",
    "Track Name",
    "Album Name",
    "Artist Name(s)",
    "Release Date",
    "Duration (ms)",
    "Popularity",
    "Explicit",
    "Added By",
    "Added At",
    "Disc Number",
    "Track Number",
]


def extract_playlist_id(url_or_id: str) -> str:
    """Extrai o ID de uma playlist a partir de URL do Spotify, URI ou ID direto."""
    text = str(url_or_id or "").strip()
    if not text:
        raise ValueError("Informe o link ou ID da playlist.")

    m = re.search(r"playlist[/:]([A-Za-z0-9]+)", text)
    if m:
        return m.group(1)

    return text.split("?")[0].strip()


def _normalize_track_item(item: dict) -> dict:
    """Converte um item retornado pela API do Spotify para o formato tabular padrão."""
    track = item.get("track") or {}
    if not track:
        return {
            "Track URI": "",
            "ISRC": "",
            "Track Name": "undefined",
            "Album Name": "undefined",
            "Artist Name(s)": "undefined",
            "Release Date": "",
            "Duration (ms)": 0,
            "Popularity": 0,
            "Explicit": False,
            "Added By": (item.get("added_by") or {}).get("id", ""),
            "Added At": item.get("added_at", ""),
            "Disc Number": "",
            "Track Number": "",
        }

    album = track.get("album") or {}
    artists = track.get("artists") or []
    ext_ids = track.get("external_ids") or {}
    added_by = item.get("added_by") or {}

    return {
        "Track URI": track.get("uri") or "",
        "ISRC": ext_ids.get("isrc") or "",
        "Track Name": track.get("name") or "undefined",
        "Album Name": album.get("name") or "",
        "Artist Name(s)": ";".join(a.get("name", "") for a in artists if a.get("name")),
        "Release Date": album.get("release_date") or "",
        "Duration (ms)": track.get("duration_ms") or 0,
        "Popularity": track.get("popularity") or 0,
        "Explicit": bool(track.get("explicit", False)),
        "Added By": added_by.get("id", ""),
        "Added At": item.get("added_at", ""),
        "Disc Number": track.get("disc_number", ""),
        "Track Number": track.get("track_number", ""),
    }


def list_user_playlists(sp_client) -> list[dict]:
    """Lista todas as playlists do usuário autenticado (com capa e sem limite fixo)."""
    playlists = []
    offset = 0
    while True:
        res = spotify_call(sp_client.current_user_playlists, limit=50, offset=offset)
        items = res.get("items", [])
        if not items:
            break
        for pl in items:
            images = pl.get("images") or []
            image_url = images[0].get("url", "") if images else ""
            playlists.append(
                {
                    "id": pl.get("id", ""),
                    "name": pl.get("name", "Sem nome"),
                    "tracks_total": (pl.get("tracks") or {}).get("total", 0),
                    "owner": (pl.get("owner") or {}).get("display_name", ""),
                    "public": pl.get("public", False),
                    "image_url": image_url,
                    "external_url": (pl.get("external_urls") or {}).get("spotify", ""),
                }
            )
        if not res.get("next"):
            break
        offset += 50
    return playlists


def export_liked_tracks(sp_client, progress_callback=None) -> pd.DataFrame:
    """Exporta TODAS as Músicas Curtidas da conta sem limite de 1.000 faixas."""
    rows = []
    offset = 0
    total = None

    while True:
        res = spotify_call(sp_client.current_user_saved_tracks, limit=50, offset=offset)
        if total is None:
            total = res.get("total", 0)
        items = res.get("items", [])
        if not items:
            break

        for item in items:
            rows.append(_normalize_track_item(item))

        if progress_callback:
            progress_callback(len(rows), total or len(rows))

        if not res.get("next"):
            break
        offset += 50

    return pd.DataFrame(rows, columns=EXPORT_COLUMNS)


def export_playlist_tracks(sp_client, playlist_url_or_id: str, progress_callback=None) -> pd.DataFrame:
    """Exporta TODAS as faixas de uma playlist sem limite de 1.000 faixas."""
    playlist_id = extract_playlist_id(playlist_url_or_id)
    rows = []
    offset = 0
    total = None

    while True:
        res = spotify_call(
            sp_client.playlist_items,
            playlist_id,
            limit=100,
            offset=offset,
            additional_types=("track",),
        )
        if total is None:
            total = res.get("total", 0)
        items = res.get("items", [])
        if not items:
            break

        for item in items:
            rows.append(_normalize_track_item(item))

        if progress_callback:
            progress_callback(len(rows), total or len(rows))

        if not res.get("next"):
            break
        offset += 100

    return pd.DataFrame(rows, columns=EXPORT_COLUMNS)


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serializa o DataFrame exportado para CSV UTF-8 com BOM (compatível com Excel)."""
    return df.to_csv(index=False).encode("utf-8-sig")


def dataframe_to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Spotify Export") -> bytes:
    """Serializa o DataFrame exportado para arquivo .xlsx em memória."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name[:31])
    return buf.getvalue()
