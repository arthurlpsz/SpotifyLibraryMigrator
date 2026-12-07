import os
import time
from getpass import getpass
from pathlib import Path

import keyring
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

SERVICE_NAME = "spotify-library-migrator"
DEFAULT_REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPES = (
    "user-library-read "
    "user-library-modify "
    "playlist-read-private "
    "playlist-read-collaborative"
)

TOKEN_DIR = Path.home() / ".spotify-library-migrator"
TOKEN_CACHE = TOKEN_DIR / "spotify_oauth_cache"
TOKEN_DIR.mkdir(parents=True, exist_ok=True)

_sp_instance = None


def _clean_value(value):
    """Remove espaços e aspas colocadas por engano."""
    if value is None:
        return None
    value = str(value).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1].strip()
    return value


def get_stored_credentials():
    """Retorna (client_id, client_secret, redirect_uri) do env ou keyring sem bloquear."""
    cid = _clean_value(os.getenv("SPOTIPY_CLIENT_ID")) or _clean_value(
        keyring.get_password(SERVICE_NAME, "SPOTIPY_CLIENT_ID")
    )
    csec = _clean_value(os.getenv("SPOTIPY_CLIENT_SECRET")) or _clean_value(
        keyring.get_password(SERVICE_NAME, "SPOTIPY_CLIENT_SECRET")
    )
    ruri = (
        _clean_value(os.getenv("SPOTIPY_REDIRECT_URI"))
        or _clean_value(keyring.get_password(SERVICE_NAME, "SPOTIPY_REDIRECT_URI"))
        or DEFAULT_REDIRECT_URI
    )
    return cid, csec, ruri


def has_saved_credentials():
    """Indica se Client ID e Client Secret já estão disponíveis."""
    cid, csec, _ = get_stored_credentials()
    return bool(cid and csec)


def save_credentials(client_id, client_secret, redirect_uri=DEFAULT_REDIRECT_URI):
    """Salva as credenciais no keyring e reinicia o cliente em memória."""
    global _sp_instance
    cid = _clean_value(client_id)
    csec = _clean_value(client_secret)
    ruri = _clean_value(redirect_uri) or DEFAULT_REDIRECT_URI

    if not cid or not csec:
        raise ValueError("Client ID e Client Secret não podem ficar vazios.")

    keyring.set_password(SERVICE_NAME, "SPOTIPY_CLIENT_ID", cid)
    keyring.set_password(SERVICE_NAME, "SPOTIPY_CLIENT_SECRET", csec)
    keyring.set_password(SERVICE_NAME, "SPOTIPY_REDIRECT_URI", ruri)
    _sp_instance = None
    return cid, csec, ruri


def clear_oauth_token():
    """Remove o token OAuth salvo em ~/.spotify-library-migrator/ e limpa a instância."""
    global _sp_instance
    _sp_instance = None
    removed = False
    if TOKEN_CACHE.exists():
        TOKEN_CACHE.unlink()
        removed = True
    local_cache = Path(".cache")
    if local_cache.exists():
        local_cache.unlink()
        removed = True
    return removed


def get_auth_manager(interactive=False, open_browser=False):
    """Cria o SpotifyOAuth manager usando as credenciais salvas."""
    if interactive:
        cid = _get_saved_credential("SPOTIPY_CLIENT_ID", "Spotify Client ID")
        csec = _get_saved_credential("SPOTIPY_CLIENT_SECRET", "Spotify Client Secret", secret=True)
        ruri = _get_saved_credential(
            "SPOTIPY_REDIRECT_URI",
            "Spotify Redirect URI",
            default=DEFAULT_REDIRECT_URI,
        )
    else:
        cid, csec, ruri = get_stored_credentials()
        if not cid or not csec:
            raise RuntimeError(
                "Credenciais do Spotify não configuradas. Salve o Client ID e Client Secret na aba Credenciais."
            )

    return SpotifyOAuth(
        client_id=cid,
        client_secret=csec,
        redirect_uri=ruri,
        scope=SCOPES,
        cache_path=str(TOKEN_CACHE),
        open_browser=open_browser,
    )


def has_valid_token():
    """Verifica se já existe um token OAuth válido ou renovável sem abrir navegador."""
    if not has_saved_credentials():
        return False
    try:
        auth_mgr = get_auth_manager(interactive=False, open_browser=False)
        token_info = auth_mgr.validate_token(auth_mgr.cache_handler.get_cached_token())
        return bool(token_info)
    except Exception:
        return False


def get_authorize_url():
    """Gera a URL oficial de autorização do Spotify para login pela interface."""
    auth_mgr = get_auth_manager(interactive=False, open_browser=False)
    return auth_mgr.get_authorize_url()


def complete_auth_from_url(redirect_response_url: str):
    """Conclui o login OAuth a partir da URL colada pelo usuário (aceita http:// ou https://)."""
    global _sp_instance
    url = str(redirect_response_url or "").strip()
    if not url:
        raise ValueError("Cole a URL completa retornada pelo Spotify.")

    auth_mgr = get_auth_manager(interactive=False, open_browser=False)
    code = auth_mgr.parse_response_code(url)
    if not code:
        raise ValueError("Não foi possível encontrar o parâmetro `?code=` na URL informada.")

    token_info = auth_mgr.get_access_token(code, as_dict=True, check_cache=False)
    _sp_instance = spotipy.Spotify(
        requests_timeout=30,
        retries=0,
        status_retries=0,
        auth_manager=auth_mgr,
    )
    return token_info


def _get_saved_credential(env_name, prompt, secret=False, default=None):
    """Obtém credencial via env, keyring ou prompt CLI (para execução em terminal)."""
    env_value = _clean_value(os.getenv(env_name))
    if env_value:
        keyring.set_password(SERVICE_NAME, env_name, env_value)
        return env_value

    saved_value = _clean_value(keyring.get_password(SERVICE_NAME, env_name))
    if saved_value:
        keyring.set_password(SERVICE_NAME, env_name, saved_value)
        return saved_value

    label = f"{prompt} [{default}]: " if default is not None else f"{prompt}: "
    value = getpass(label) if secret else input(label)
    value = _clean_value(value)

    if not value and default is not None:
        value = default
    if not value:
        raise ValueError(f"{env_name} não pode ficar vazio.")

    keyring.set_password(SERVICE_NAME, env_name, value)
    print(f"{env_name} salvo com segurança neste computador.")
    return value


def get_spotify_client(interactive=True, open_browser=True):
    """Retorna uma instância autenticada de spotipy.Spotify (inicialização sob demanda)."""
    global _sp_instance
    if _sp_instance is not None:
        return _sp_instance

    auth_mgr = get_auth_manager(interactive=interactive, open_browser=open_browser)
    if not interactive:
        token_info = auth_mgr.validate_token(auth_mgr.cache_handler.get_cached_token())
        if not token_info:
            raise RuntimeError(
                "Sessão do Spotify ainda não autorizada. Conecte sua conta na aba Exportar ou Credenciais."
            )

    _sp_instance = spotipy.Spotify(
        requests_timeout=30,
        retries=0,
        status_retries=0,
        auth_manager=auth_mgr,
    )
    return _sp_instance


class _LazySpotifyProxy:
    """Proxy compatível com importações antigas (`from src.spotify_client import sp`)."""

    def __getattr__(self, name):
        return getattr(get_spotify_client(interactive=True), name)


sp = _LazySpotifyProxy()


def spotify_call(func, *args, **kwargs):
    """Executa até seis tentativas, tratando rate-limit (429) e erros temporários."""
    for attempt in range(6):
        try:
            return func(*args, **kwargs)
        except SpotifyException as exc:
            status = getattr(exc, "http_status", None)
            if status not in (429, 500, 502, 503, 504):
                raise

            if attempt == 5:
                print("Limite de tentativas atingido. Operação interrompida.", flush=True)
                raise

            delay = min(5 * (2 ** attempt), 60)
            if status == 429:
                headers = getattr(exc, "headers", None) or {}
                try:
                    retry_after = float(headers.get("Retry-After", 0))
                    if retry_after > delay:
                        delay = retry_after
                except (TypeError, ValueError):
                    pass

            reason = "Limite de requisições" if status == 429 else "Erro temporário"
            print(
                f"{reason}. Aguardando {delay:g}s antes da tentativa {attempt + 2}/6...",
                flush=True,
            )
            remaining = delay
            while remaining > 0:
                interval = min(remaining, 30)
                time.sleep(interval)
                remaining -= interval
                if remaining > 0:
                    print(f"Aguardando Spotify: faltam {remaining:g}s.", flush=True)


def like_track(track_id):
    client = get_spotify_client(interactive=True)
    spotify_call(client.current_user_saved_tracks_add, [track_id])
    time.sleep(0.2)


def add_album(album_id, selected_discs=None):
    client = get_spotify_client(interactive=True)
    ids = []
    seen_tracks = set()
    offset = 0

    while True:
        results = spotify_call(client.album_tracks, album_id, limit=50, offset=offset)
        tracks = results.get("items", [])
        if not tracks:
            break

        for track in tracks:
            disc_number = track.get("disc_number", 1)
            if selected_discs is not None and disc_number not in selected_discs:
                continue

            track_id = track.get("id")
            if not track_id or track_id in seen_tracks:
                continue

            seen_tracks.add(track_id)
            ids.append((disc_number, track.get("track_number", 0), track_id, track.get("name", "")))

        if len(tracks) < 50:
            break
        offset += 50

    ids.sort(key=lambda item: (item[0], item[1]))

    if selected_discs is None:
        print("Discos selecionados: todos")
    else:
        print("Discos selecionados:", ", ".join(str(disc) for disc in sorted(selected_discs)))

    print("Faixas que serão adicionadas:", len(ids))

    for i in range(0, len(ids), 40):
        batch = [item[2] for item in ids[i : i + 40]]
        spotify_call(client.current_user_saved_tracks_add, batch)
        time.sleep(0.2)


def delete_all_saved_tracks():
    client = get_spotify_client(interactive=True)
    print("Apagando todas as músicas salvas do Spotify...", flush=True)
    removed = 0
    previous_ids = None
    repeated_pages = 0

    while True:
        print(f"Consultando músicas restantes ({removed} remoções enviadas)...", flush=True)
        results = spotify_call(client.current_user_saved_tracks, limit=40, offset=0)
        items = results.get("items", [])
        if not items:
            break

        ids = [
            item["track"]["id"]
            for item in items
            if item.get("track") and item["track"].get("id")
        ]
        if not ids:
            raise RuntimeError("Há itens salvos sem ID válido. A exclusão não foi concluída.")

        current_ids = tuple(ids)
        repeated_pages = repeated_pages + 1 if current_ids == previous_ids else 0
        if repeated_pages >= 3:
            raise RuntimeError(
                "O Spotify continua retornando as mesmas músicas após a exclusão. "
                "Operação interrompida para evitar um ciclo de requisições."
            )
        previous_ids = current_ids

        for start in range(0, len(ids), 40):
            batch = ids[start : start + 40]
            print(f"Removendo lote de {len(batch)} música(s)...", flush=True)
            spotify_call(client.current_user_saved_tracks_delete, batch)
            removed += len(batch)
            print(f"Remoções enviadas com sucesso: {removed}.", flush=True)
            time.sleep(1)

    print("Biblioteca de músicas curtidas apagada.", flush=True)
