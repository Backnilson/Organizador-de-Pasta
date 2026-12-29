import argparse
import csv
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rapidfuzz import fuzz, process
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

from database import DB_PATH, get_connection

BASE_DIR = Path(__file__).resolve().parent
CACHE_PATH = BASE_DIR / ".spotify_cache"
OUTPUT_DIR = BASE_DIR / "spotify_data"
M3U8_DIR = OUTPUT_DIR / "m3u8"

# Escopos ESTRITAMENTE somente leitura
READ_ONLY_SCOPES = (
    "playlist-read-private "
    "playlist-read-collaborative "
    "user-library-read"
)

INVALID_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
SPACE_RE = re.compile(r"\s+")

STATUS_RANK = {"FALTANDO": 0, "POSSIVEL_MATCH": 1, "JA_TENHO": 2}


def normalize_text(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    no_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = no_accents.lower()
    no_punct = PUNCT_RE.sub(" ", lowered)
    return SPACE_RE.sub(" ", no_punct).strip()


def sanitize_filename(name: str) -> str:
    cleaned = INVALID_FILENAME_RE.sub("_", name).strip().rstrip(".")
    return cleaned or "playlist_sem_nome"


def format_duration(seconds: float | None) -> str:
    if not seconds or seconds <= 0:
        return ""
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    return f"{mins}:{secs:02d}"


def build_spotify_client() -> spotipy.Spotify:
    load_dotenv(BASE_DIR / ".env")

    client_id = os.getenv("SPOTIPY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIPY_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("SPOTIPY_REDIRECT_URI", "").strip()

    missing = [
        name
        for name, val in (
            ("SPOTIPY_CLIENT_ID", client_id),
            ("SPOTIPY_CLIENT_SECRET", client_secret),
            ("SPOTIPY_REDIRECT_URI", redirect_uri),
        )
        if not val
    ]
    if missing:
        print(
            f"Erro: variáveis ausentes no .env: {', '.join(missing)}",
            file=sys.stderr,
        )
        sys.exit(1)

    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=READ_ONLY_SCOPES,
        cache_path=str(CACHE_PATH),
        open_browser=True,
    )
    return spotipy.Spotify(
        auth_manager=auth_manager,
        requests_timeout=20,
        retries=5,
        status_retries=5,
        backoff_factor=0.5,
    )


def extract_track_record(track_obj: dict | None, playlist_name: str) -> dict | None:
    if not track_obj or not isinstance(track_obj, dict):
        return None
    if track_obj.get("type") not in (None, "track"):
        return None

    title = (track_obj.get("name") or "").strip()
    if not title:
        return None

    artists_list = [
        (a.get("name") or "").strip()
        for a in (track_obj.get("artists") or [])
        if isinstance(a, dict) and (a.get("name") or "").strip()
    ]
    artists_str = ", ".join(artists_list)
    first_artist = artists_list[0] if artists_list else ""

    album_obj = track_obj.get("album") or {}
    album_name = (album_obj.get("name") or "").strip() if isinstance(album_obj, dict) else ""

    duration_ms = track_obj.get("duration_ms") or 0
    duration_sec = round(duration_ms / 1000.0, 2) if duration_ms else 0.0

    track_id = track_obj.get("id")
    track_uri = track_obj.get("uri") or ""
    dedup_key = track_id or track_uri or f"local::{artists_str}::{title}"

    return {
        "dedup_key": dedup_key,
        "track_id": track_id,
        "track_uri": track_uri,
        "titulo": title,
        "artistas": artists_str,
        "primeiro_artista": first_artist,
        "album": album_name,
        "duracao_segundos": duration_sec,
        "playlist_origem": playlist_name,
    }


def fetch_playlist_tracks(sp: spotipy.Spotify, playlist_id: str, playlist_name: str) -> list[dict]:
    tracks: list[dict] = []
    try:
        page = sp.playlist_items(
            playlist_id,
            limit=50,
            additional_types=("track",),
        )
    except SpotifyException as exc:
        print(
            f"Aviso: não foi possível ler a playlist '{playlist_name}' ({exc.http_status}). Pulando.",
            file=sys.stderr,
        )
        return tracks

    while page:
        for entry in page.get("items") or []:
            if not entry:
                continue
            # Compatível com schema atual ("item") e legado ("track") da Web API
            track_obj = entry.get("item") or entry.get("track")
            rec = extract_track_record(track_obj, playlist_name)
            if rec:
                tracks.append(rec)
        page = sp.next(page) if page.get("next") else None

    return tracks


def fetch_liked_tracks(sp: spotipy.Spotify) -> list[dict]:
    tracks: list[dict] = []
    playlist_name = "Músicas Curtidas"
    page = sp.current_user_saved_tracks(limit=50)
    while page:
        for entry in page.get("items") or []:
            if not entry:
                continue
            track_obj = entry.get("track") or entry.get("item")
            rec = extract_track_record(track_obj, playlist_name)
            if rec:
                tracks.append(rec)
        page = sp.next(page) if page.get("next") else None
    return tracks


def fetch_spotify_data(
    sp: spotipy.Spotify,
    apenas_minhas: bool,
    incluir_curtidas: bool,
) -> tuple[dict, list[dict], dict[str, dict]]:
    me = sp.current_user()
    user_id = me.get("id", "")
    display_name = me.get("display_name") or user_id

    playlists_meta: list[dict] = []
    page = sp.current_user_playlists(limit=50)
    while page:
        for pl in page.get("items") or []:
            if not pl:
                continue
            owner_id = (pl.get("owner") or {}).get("id", "")
            if apenas_minhas and owner_id != user_id:
                continue
            playlists_meta.append(
                {
                    "id": pl.get("id"),
                    "nome": (pl.get("name") or "Sem Nome").strip(),
                    "owner_id": owner_id,
                }
            )
        page = sp.next(page) if page.get("next") else None

    playlists_snapshot: list[dict] = []
    unique_tracks: dict[str, dict] = {}
    total_raw = 0

    def register_playlist(pl_id: str, pl_name: str, owner_id: str, items: list[dict]) -> None:
        nonlocal total_raw
        total_raw += len(items)
        playlists_snapshot.append(
            {
                "id": pl_id,
                "nome": pl_name,
                "owner_id": owner_id,
                "total_faixas": len(items),
                "faixas": [
                    {
                        "track_id": t["track_id"],
                        "track_uri": t["track_uri"],
                        "titulo": t["titulo"],
                        "artistas": t["artistas"],
                        "album": t["album"],
                        "duracao_segundos": t["duracao_segundos"],
                        "playlist_origem": t["playlist_origem"],
                    }
                    for t in items
                ],
                "_keys": [t["dedup_key"] for t in items],
            }
        )
        for t in items:
            key = t["dedup_key"]
            if key not in unique_tracks:
                unique_tracks[key] = {
                    **t,
                    "playlists": [pl_name],
                }
            elif pl_name not in unique_tracks[key]["playlists"]:
                unique_tracks[key]["playlists"].append(pl_name)

    for pl in playlists_meta:
        items = fetch_playlist_tracks(sp, pl["id"], pl["nome"])
        register_playlist(pl["id"], pl["nome"], pl["owner_id"], items)

    if incluir_curtidas:
        liked = fetch_liked_tracks(sp)
        register_playlist("liked_songs", "Músicas Curtidas", user_id, liked)

    user_info = {"id": user_id, "display_name": display_name}
    return user_info, playlists_snapshot, unique_tracks


def load_local_library() -> list[dict]:
    if not DB_PATH.exists():
        print(f"Erro: banco não encontrado em {DB_PATH}", file=sys.stderr)
        sys.exit(1)

    with get_connection(DB_PATH) as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                nome_limpo,
                nome_arquivo_original,
                tag_artista,
                tag_titulo,
                duracao_segundos,
                bitrate_kbps,
                status,
                caminho_destino
            FROM faixas
            WHERE is_duplicata = 0
              AND is_producao_sample = 0
              AND caminho_destino IS NOT NULL
              AND TRIM(caminho_destino) != ''
            """
        ).fetchall()

    tracks: list[dict] = []
    for r in rows:
        caminho_destino = r["caminho_destino"]
        status_raw = r["status"] or ""
        is_triagem = (
            status_raw == "REVISAO_MANUAL"
            or "_TRIAGEM" in caminho_destino.upper()
        )
        status_display = (
            f"{status_raw} (_TRIAGEM)"
            if is_triagem and status_raw != "REVISAO_MANUAL"
            else status_raw
        )

        nome_base = (r["nome_limpo"] or "").strip()
        if not nome_base and r["nome_arquivo_original"]:
            nome_base = Path(r["nome_arquivo_original"]).stem

        tag_artista = (r["tag_artista"] or "").strip()
        tag_titulo = (r["tag_titulo"] or "").strip()
        tag_full = f"{tag_artista} - {tag_titulo}" if (tag_artista and tag_titulo) else ""

        tracks.append(
            {
                "id": r["id"],
                "nome_no_hd": nome_base,
                "norm_nome": normalize_text(nome_base),
                "norm_tag_full": normalize_text(tag_full),
                "norm_tag_artista": normalize_text(tag_artista),
                "duracao_segundos": r["duracao_segundos"],
                "bitrate_kbps": r["bitrate_kbps"] or 0,
                "status_no_hd": status_display,
                "is_triagem": is_triagem,
                "caminho_destino": caminho_destino,
                "pasta_no_hd": str(Path(caminho_destino).parent),
            }
        )
    return tracks


def classify_match(score: float, sp_dur: float, db_dur: float | None) -> tuple[str, float | None]:
    has_db_dur = db_dur is not None and db_dur > 0
    has_sp_dur = sp_dur is not None and sp_dur > 0

    if has_db_dur and has_sp_dur:
        dur_diff = abs(sp_dur - db_dur)
        if score >= 86.0 and dur_diff <= 4.0:
            return "JA_TENHO", dur_diff
        if score >= 72.0:
            return "POSSIVEL_MATCH", dur_diff
        return "FALTANDO", dur_diff

    if score >= 93.0:
        return "JA_TENHO", None
    if score >= 72.0:
        return "POSSIVEL_MATCH", None
    return "FALTANDO", None


def match_tracks(
    unique_tracks: dict[str, dict],
    local_tracks: list[dict],
) -> dict[str, dict]:
    keys = list(unique_tracks.keys())
    if not keys:
        return {}

    if not local_tracks:
        return {
            k: {
                "status_match": "FALTANDO",
                "score": 0.0,
                "dur_diff": None,
                "local": None,
            }
            for k in keys
        }

    sp_full_list = [
        normalize_text(f"{unique_tracks[k]['artistas']} - {unique_tracks[k]['titulo']}")
        for k in keys
    ]
    sp_first_list = [
        normalize_text(
            f"{unique_tracks[k]['primeiro_artista']} - {unique_tracks[k]['titulo']}"
        )
        if unique_tracks[k]["primeiro_artista"]
        else sp_full_list[idx]
        for idx, k in enumerate(keys)
    ]
    sp_title_list = [normalize_text(unique_tracks[k]["titulo"]) for k in keys]
    sp_artists_list = [normalize_text(unique_tracks[k]["artistas"]) for k in keys]

    db_nome_list = [t["norm_nome"] for t in local_tracks]
    db_tag_full_list = [t["norm_tag_full"] for t in local_tracks]
    db_has_tag_full = [bool(s) for s in db_tag_full_list]

    # Matrizes vetorizadas via rapidfuzz (C++ SIMD)
    m_full_nome = process.cdist(sp_full_list, db_nome_list, scorer=fuzz.token_sort_ratio, workers=-1)
    m_first_nome = process.cdist(sp_first_list, db_nome_list, scorer=fuzz.token_sort_ratio, workers=-1)
    m_full_tag = process.cdist(sp_full_list, db_tag_full_list, scorer=fuzz.token_sort_ratio, workers=-1)
    m_first_tag = process.cdist(sp_first_list, db_tag_full_list, scorer=fuzz.token_sort_ratio, workers=-1)
    m_title_nome = process.cdist(sp_title_list, db_nome_list, scorer=fuzz.token_sort_ratio, workers=-1)

    results: dict[str, dict] = {}
    num_db = len(local_tracks)

    for i, key in enumerate(keys):
        sp_track = unique_tracks[key]
        sp_dur = sp_track["duracao_segundos"]
        sp_art = sp_artists_list[i]

        row_fn = m_full_nome[i]
        row_1n = m_first_nome[i]
        row_ft = m_full_tag[i]
        row_1t = m_first_tag[i]
        row_tn = m_title_nome[i]

        best_rank = (-1, -1.0, -1, float("-inf"))
        best_result = {
            "status_match": "FALTANDO",
            "score": 0.0,
            "dur_diff": None,
            "local": None,
        }

        for j in range(num_db):
            s = float(row_fn[j])
            s1n = float(row_1n[j])
            if s1n > s:
                s = s1n

            if db_has_tag_full[j]:
                sft = float(row_ft[j])
                if sft > s:
                    s = sft
                s1t = float(row_1t[j])
                if s1t > s:
                    s = s1t

            # Comparação por título apenas se o arquivo não tiver tag_artista conflitante
            stn = float(row_tn[j])
            if stn > s and stn >= 72.0:
                db_art = local_tracks[j]["norm_tag_artista"]
                if not db_art or (sp_art and fuzz.partial_ratio(db_art, sp_art) >= 70.0):
                    s = stn

            if s < 72.0 and best_rank[0] >= 1:
                continue

            local_t = local_tracks[j]
            status_match, dur_diff = classify_match(s, sp_dur, local_t["duracao_segundos"])
            score_rounded = round(s, 2)
            rank = (
                STATUS_RANK[status_match],
                score_rounded,
                local_t["bitrate_kbps"],
                -(dur_diff if dur_diff is not None else 9999.0),
            )
            if rank > best_rank:
                best_rank = rank
                best_result = {
                    "status_match": status_match,
                    "score": score_rounded,
                    "dur_diff": round(dur_diff, 2) if dur_diff is not None else None,
                    "local": local_t if status_match != "FALTANDO" else None,
                }

        results[key] = best_result

    return results


def save_outputs(
    user_info: dict,
    filtros: dict,
    playlists_snapshot: list[dict],
    unique_tracks: dict[str, dict],
    match_results: dict[str, dict],
    incluir_possiveis_m3u8: bool,
) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    M3U8_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Backup completo das playlists
    backup_payload = {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "usuario": user_info,
        "filtros": filtros,
        "total_playlists": len(playlists_snapshot),
        "total_faixas_brutas": sum(p["total_faixas"] for p in playlists_snapshot),
        "total_faixas_unicas": len(unique_tracks),
        "playlists": [
            {k: v for k, v in pl.items() if k != "_keys"}
            for pl in playlists_snapshot
        ],
    }
    with (OUTPUT_DIR / "backup_playlists.json").open("w", encoding="utf-8") as f:
        json.dump(backup_payload, f, ensure_ascii=False, indent=2)

    # Monta linhas ordenadas (FALTANDO -> POSSIVEL_MATCH -> JA_TENHO, maior score primeiro)
    rows_all: list[dict] = []
    rows_faltando: list[dict] = []
    rows_possiveis: list[dict] = []

    for key, sp_t in unique_tracks.items():
        res = match_results[key]
        local = res["local"]
        playlists_str = " | ".join(sp_t["playlists"])
        row = {
            "status_match": res["status_match"],
            "score": res["score"],
            "playlists_spotify": playlists_str,
            "artistas": sp_t["artistas"],
            "titulo": sp_t["titulo"],
            "duracao_spotify": format_duration(sp_t["duracao_segundos"]),
            "nome_no_hd": local["nome_no_hd"] if local else "",
            "status_no_hd": local["status_no_hd"] if local else "",
            "bitrate_kbps": local["bitrate_kbps"] if local else "",
            "pasta_no_hd": local["pasta_no_hd"] if local else "",
            "track_uri": sp_t["track_uri"],
            "_duracao_hd": format_duration(local["duracao_segundos"]) if local else "",
            "_dur_diff": res["dur_diff"] if res["dur_diff"] is not None else "",
        }
        rows_all.append(row)
        if res["status_match"] == "FALTANDO":
            rows_faltando.append(row)
        elif res["status_match"] == "POSSIVEL_MATCH":
            rows_possiveis.append(row)

    status_sort = {"FALTANDO": 0, "POSSIVEL_MATCH": 1, "JA_TENHO": 2}
    rows_all.sort(key=lambda r: (status_sort[r["status_match"]], -r["score"], r["artistas"].lower(), r["titulo"].lower()))
    rows_faltando.sort(key=lambda r: (r["playlists_spotify"].lower(), r["artistas"].lower(), r["titulo"].lower()))
    rows_possiveis.sort(key=lambda r: (-r["score"], r["artistas"].lower(), r["titulo"].lower()))

    # 2. relatorio_completo.csv
    full_fields = [
        "status_match",
        "score",
        "playlists_spotify",
        "artistas",
        "titulo",
        "duracao_spotify",
        "nome_no_hd",
        "status_no_hd",
        "bitrate_kbps",
        "pasta_no_hd",
        "track_uri",
    ]
    with (OUTPUT_DIR / "relatorio_completo.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=full_fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows_all)

    # 3. faltando.csv e faltando.txt
    faltando_fields = [
        "faixa",
        "artistas",
        "titulo",
        "duracao_spotify",
        "playlists_spotify",
        "track_uri",
    ]
    with (OUTPUT_DIR / "faltando.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=faltando_fields)
        writer.writeheader()
        for r in rows_faltando:
            faixa = f"{r['artistas']} - {r['titulo']}" if r["artistas"] else r["titulo"]
            writer.writerow(
                {
                    "faixa": faixa,
                    "artistas": r["artistas"],
                    "titulo": r["titulo"],
                    "duracao_spotify": r["duracao_spotify"],
                    "playlists_spotify": r["playlists_spotify"],
                    "track_uri": r["track_uri"],
                }
            )

    with (OUTPUT_DIR / "faltando.txt").open("w", encoding="utf-8") as f:
        for r in rows_faltando:
            faixa = f"{r['artistas']} - {r['titulo']}" if r["artistas"] else r["titulo"]
            f.write(f"{faixa}  [Playlists: {r['playlists_spotify']}]\n")

    # 4. possiveis_matches.csv
    poss_fields = full_fields + ["duracao_hd", "diferenca_duracao_s"]
    with (OUTPUT_DIR / "possiveis_matches.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=poss_fields)
        writer.writeheader()
        for r in rows_possiveis:
            out_r = {k: r[k] for k in full_fields}
            out_r["duracao_hd"] = r["_duracao_hd"]
            out_r["diferenca_duracao_s"] = r["_dur_diff"]
            writer.writerow(out_r)

    # 5. Arquivos .m3u8 por playlist
    allowed_statuses = {"JA_TENHO", "POSSIVEL_MATCH"} if incluir_possiveis_m3u8 else {"JA_TENHO"}
    used_names: defaultdict[str, int] = defaultdict(int)

    for pl in playlists_snapshot:
        entries: list[tuple[int, str, str]] = []
        seen_paths: set[str] = set()
        for key in pl["_keys"]:
            res = match_results.get(key)
            if not res or res["status_match"] not in allowed_statuses or not res["local"]:
                continue
            dest = res["local"]["caminho_destino"]
            if dest in seen_paths:
                continue
            seen_paths.add(dest)
            sp_t = unique_tracks[key]
            dur_int = int(round(res["local"]["duracao_segundos"] or sp_t["duracao_segundos"] or -1))
            label = f"{sp_t['artistas']} - {sp_t['titulo']}" if sp_t["artistas"] else sp_t["titulo"]
            entries.append((dur_int, label, dest))

        if not entries:
            continue

        base_name = sanitize_filename(pl["nome"])
        used_names[base_name.lower()] += 1
        suffix = f"_{used_names[base_name.lower()]}" if used_names[base_name.lower()] > 1 else ""
        m3u8_path = M3U8_DIR / f"{base_name}{suffix}.m3u8"

        with m3u8_path.open("w", encoding="utf-8") as f:
            f.write("#EXTM3U\n")
            for dur_int, label, dest in entries:
                f.write(f"#EXTINF:{dur_int},{label}\n")
                f.write(f"{dest}\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Compara playlists do Spotify (somente leitura) com o banco "
            "acervo_dembass.db e gera relatórios + playlists .m3u8."
        )
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--apenas-minhas",
        action="store_true",
        help="Lê apenas playlists criadas pelo próprio usuário (padrão).",
    )
    group.add_argument(
        "--todas",
        action="store_true",
        help="Inclui também playlists seguidas de outros usuários.",
    )
    parser.add_argument(
        "--incluir-curtidas",
        action="store_true",
        help="Inclui as Músicas Curtidas (Liked Songs).",
    )
    parser.add_argument(
        "--incluir-possiveis-m3u8",
        action="store_true",
        help="Inclui faixas POSSIVEL_MATCH nos arquivos .m3u8 gerados.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    apenas_minhas = not args.todas

    sp = build_spotify_client()
    user_info, playlists_snapshot, unique_tracks = fetch_spotify_data(
        sp=sp,
        apenas_minhas=apenas_minhas,
        incluir_curtidas=args.incluir_curtidas,
    )
    local_tracks = load_local_library()
    match_results = match_tracks(unique_tracks, local_tracks)

    save_outputs(
        user_info=user_info,
        filtros={
            "apenas_minhas": apenas_minhas,
            "incluir_curtidas": args.incluir_curtidas,
            "incluir_possiveis_m3u8": args.incluir_possiveis_m3u8,
        },
        playlists_snapshot=playlists_snapshot,
        unique_tracks=unique_tracks,
        match_results=match_results,
        incluir_possiveis_m3u8=args.incluir_possiveis_m3u8,
    )

    total_playlists = len(playlists_snapshot)
    total_brutas = sum(p["total_faixas"] for p in playlists_snapshot)
    total_unicas = len(unique_tracks)

    ja_tenho = sum(1 for r in match_results.values() if r["status_match"] == "JA_TENHO")
    ja_tenho_triagem = sum(
        1
        for r in match_results.values()
        if r["status_match"] == "JA_TENHO" and r["local"] and r["local"]["is_triagem"]
    )
    possiveis = sum(1 for r in match_results.values() if r["status_match"] == "POSSIVEL_MATCH")
    faltando = sum(1 for r in match_results.values() if r["status_match"] == "FALTANDO")

    print("\n=== RESUMO SPOTIFY x ACERVO LOCAL ===")
    print(f"Playlists lidas:       {total_playlists}")
    print(f"Faixas brutas:         {total_brutas}")
    print(f"Faixas únicas:         {total_unicas}")
    print(f"JA_TENHO:              {ja_tenho} ({ja_tenho_triagem} em _TRIAGEM)")
    print(f"POSSIVEL_MATCH:        {possiveis}")
    print(f"FALTANDO:              {faltando}")
    print(f"Arquivos salvos em:    {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
