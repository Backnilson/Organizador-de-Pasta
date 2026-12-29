import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field
import spotipy
from spotipy.exceptions import SpotifyException
from spotipy.oauth2 import SpotifyOAuth

from database import DB_PATH, get_connection

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "spotify_data"
RELATORIO_CSV = DATA_DIR / "relatorio_completo.csv"
BACKUP_JSON = DATA_DIR / "backup_playlists.json"
FALTANDO_CLASSIFICADO_CSV = DATA_DIR / "faltando_classificado.csv"
CACHE_WRITE_PATH = BASE_DIR / ".spotify_cache_write"

WRITE_SCOPES = (
    "playlist-read-private "
    "playlist-read-collaborative "
    "user-library-read "
    "playlist-modify-private"
)

VALID_TRACK_URI_RE = re.compile(r"^spotify:track:[A-Za-z0-9]+$")

RITMOS_VALIDOS = (
    "01_Funk",
    "02_Black_e_RnB",
    "03_HipHop_Internacional",
    "04_Rap_Nacional",
    "05_Trap_Nacional",
    "06_Pop",
    "07_Sertanejo",
    "08_Forro_e_Pisadinha",
    "09_Pagode",
    "10_Samba",
    "11_Axe",
    "12_Eletronica",
    "13_MPB_Rock_e_Reggae",
)

SUBPASTAS_FUNK = (
    "01_Reliquia_e_Antigas",
    "02_Consciente_e_Melodico",
    "03_Mandelao_Automotivo_Rave",
    "04_Famosinhas_TikTok_Baile",
    "05_150_BPM",
    "06_Brega_Funk",
    "07_Sets_e_Medleys",
)

CATEGORY_LABELS: dict[tuple[str, Optional[str]], str] = {
    ("01_Funk", "01_Reliquia_e_Antigas"): "Funk - Reliquia e Antigas",
    ("01_Funk", "02_Consciente_e_Melodico"): "Funk - Consciente e Melodico",
    ("01_Funk", "03_Mandelao_Automotivo_Rave"): "Funk - Mandelao Automotivo Rave",
    ("01_Funk", "04_Famosinhas_TikTok_Baile"): "Funk - Famosinhas TikTok Baile",
    ("01_Funk", "05_150_BPM"): "Funk - 150 BPM",
    ("01_Funk", "06_Brega_Funk"): "Funk - Brega Funk",
    ("01_Funk", "07_Sets_e_Medleys"): "Funk - Sets e Medleys",
    ("02_Black_e_RnB", None): "Black e RnB",
    ("03_HipHop_Internacional", None): "HipHop Internacional",
    ("04_Rap_Nacional", None): "Rap Nacional",
    ("05_Trap_Nacional", None): "Trap Nacional",
    ("06_Pop", None): "Pop",
    ("07_Sertanejo", None): "Sertanejo",
    ("08_Forro_e_Pisadinha", None): "Forro e Pisadinha",
    ("09_Pagode", None): "Pagode",
    ("10_Samba", None): "Samba",
    ("11_Axe", None): "Axe",
    ("12_Eletronica", None): "Eletronica",
    ("13_MPB_Rock_e_Reggae", None): "MPB Rock e Reggae",
}

TRIAGEM_LABEL = "_TRIAGEM"

RitmoLiteral = Literal[
    "01_Funk",
    "02_Black_e_RnB",
    "03_HipHop_Internacional",
    "04_Rap_Nacional",
    "05_Trap_Nacional",
    "06_Pop",
    "07_Sertanejo",
    "08_Forro_e_Pisadinha",
    "09_Pagode",
    "10_Samba",
    "11_Axe",
    "12_Eletronica",
    "13_MPB_Rock_e_Reggae",
]

SubpastaFunkLiteral = Literal[
    "01_Reliquia_e_Antigas",
    "02_Consciente_e_Melodico",
    "03_Mandelao_Automotivo_Rave",
    "04_Famosinhas_TikTok_Baile",
    "05_150_BPM",
    "06_Brega_Funk",
    "07_Sets_e_Medleys",
]


class ClassificacaoFaixa(BaseModel):
    id: int
    ritmo_sugerido: RitmoLiteral
    subpasta_funk: Optional[SubpastaFunkLiteral] = None
    confianca_ia: int = Field(ge=0, le=100)


class LoteClassificacao(BaseModel):
    faixas: list[ClassificacaoFaixa]


SYSTEM_PROMPT = """Você é um DJ brasileiro especialista em organização de acervo musical (Virtual DJ).
Classifique cada faixa recebida do Spotify usando EXCLUSIVAMENTE as categorias abaixo:

RITMOS VÁLIDOS (`ritmo_sugerido`):
- 01_Funk
- 02_Black_e_RnB (R&B, Soul, Hip-Hop comercial/romântico gringo e Black lento: Usher, Chris Brown, Ne-Yo, Akon, Rihanna R&B, Alicia Keys, Ja Rule)
- 03_HipHop_Internacional (Todo Rap e Trap gringo/internacional: 2Pac, Eminem, 50 Cent, 2 Chainz, Travis Scott, Future, Meek Mill, Wiz Khalifa, Snoop Dogg)
- 04_Rap_Nacional (Rap brasileiro raiz e contemporâneo: Racionais MC's, Hungria, Tribo da Periferia, Sabotage, Edi Rock, Trilha Sonora do Gueto)
- 05_Trap_Nacional (Trap brasileiro: Matuê, Teto, Wiu, Veigh, L7NNON, Chefin, Tz da Coronel, Oruam, Orochi, Kayblack)
- 06_Pop (Pop internacional e Dance Pop: Bruno Mars, Katy Perry, Lady Gaga, Britney Spears, Miley Cyrus, Coldplay, Ariana Grande)
- 07_Sertanejo (Sertanejo universitário, modão e sofrência: Jorge & Mateus, Marília Mendonça, Henrique & Juliano, Zé Neto & Cristiano)
- 08_Forro_e_Pisadinha (Piseiro, forró eletrônico/universitário e xote: João Gomes, Zé Vaqueiro, Barões da Pisadinha, Wesley Safadão, Tarcísio, Mari Fernandez, Falamansa)
- 09_Pagode (Pagode 90, romântico e atual: Péricles, Menos é Mais, Turma do Pagode, Sorriso Maroto, Pixote, Ferrugem)
- 10_Samba (Samba raiz, partido alto e rodas de samba: Zeca Pagodinho, Fundo de Quintal, Beth Carvalho, Alcione, Revelação)
- 11_Axe (Axé music, swingueira e clássicos de carnaval: É o Tchan, Asa de Águia, Ivete Sangalo, Chiclete com Banana, Banda Eva)
- 12_Eletronica (Psytrance, EDM, House, Tech House e remixes eletrônicos: Armin van Buuren, Vini Vici, Calvin Harris, Martin Garrix)
- 13_MPB_Rock_e_Reggae (Rock BR/gringo, MPB e Reggae: O Rappa, Charlie Brown Jr, Natiruts, Chimarruts, Skank, Titãs, Linkin Park)

SUBPASTAS DE FUNK (`subpasta_funk` — OBRIGATÓRIO se `ritmo_sugerido == "01_Funk"`, e `null` para qualquer outro ritmo):
- 01_Reliquia_e_Antigas (Anos 90/2000 até ~2017: Tigrão, Furacão 2000, Claudinho & Buchecha, Bonde do Canguru, Mc Luan, Catra)
- 02_Consciente_e_Melodico (Funk SP/RJ cantado/letra: Hariel, Kevin, Paulin da Capital, Ryan SP, IG, PH, Paiva, Daleste)
- 03_Mandelao_Automotivo_Rave (Fluxo, batidão pesado, bruxaria, automotivo, mandrake, beat forte, MTG pesada, rave funk)
- 04_Famosinhas_TikTok_Baile (Funk dançante/comercial, hits de festa e TikTok: Pedro Sampaio, Livinho, Anitta, Lucas Beat, trends)
- 05_150_BPM (Funk carioca acelerado/ritmado ~145-155 BPM, Baile da Gaiola, Kevin o Chris, Rennan da Penha, FP do Trem Bala, Gabriel do Borel, MC Lucy)
- 06_Brega_Funk (Brega funk e vertentes nordestinas: Anderson Neiff, Shevchenko e Elloco, Dadá Boladão, MC Loma, remixes brega funk)
- 07_Sets_e_Medleys (Sets longos de DJs e medleys completos com duração > 360 segundos)

REGRAS ESTRITAS:
1. Faixas de funk com `duracao_segundos > 360` DEVEM ir para `07_Sets_e_Medleys`.
2. Para qualquer ritmo diferente de `01_Funk`, `subpasta_funk` DEVE ser `null`.
3. Use `playlists_spotify` apenas como pista auxiliar quando o nome da playlist indicar gênero, mas priorize o artista e a faixa reais.
4. Retorne `confianca_ia` de 0 a 100. Se houver dúvida real ou artista desconhecido sem pista clara, atribua nota `< 85`.
5. Retorne exatamente um item por `id` enviado.
"""

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS spotify_faixas (
    track_uri TEXT PRIMARY KEY,
    artistas TEXT,
    titulo TEXT,
    duracao_segundos REAL,
    playlists_spotify TEXT,
    status_match TEXT,
    ritmo_sugerido TEXT NULL,
    subpasta_funk TEXT NULL,
    confianca_ia INTEGER NULL,
    origem_classificacao TEXT NULL
);
CREATE INDEX IF NOT EXISTS idx_spotify_faixas_status ON spotify_faixas(status_match);
CREATE INDEX IF NOT EXISTS idx_spotify_faixas_ritmo ON spotify_faixas(ritmo_sugerido, subpasta_funk);
"""


def init_spotify_table(conn) -> None:
    conn.executescript(CREATE_TABLE_SQL)
    conn.commit()


def parse_duration_mmss(val: str | None) -> float:
    if not val:
        return 0.0
    parts = val.strip().split(":")
    try:
        if len(parts) == 2:
            return float(int(parts[0]) * 60 + int(parts[1]))
        if len(parts) == 3:
            return float(int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2]))
        return float(val)
    except ValueError:
        return 0.0


def load_backup_durations() -> dict[str, float]:
    if not BACKUP_JSON.exists():
        return {}
    try:
        data = json.loads(BACKUP_JSON.read_text(encoding="utf-8"))
    except Exception:
        return {}
    durations: dict[str, float] = {}
    for pl in data.get("playlists") or []:
        for t in pl.get("faixas") or []:
            uri = t.get("track_uri")
            dur = t.get("duracao_segundos")
            if uri and dur:
                durations[uri] = float(dur)
    return durations


def load_approved_hd_lookup(conn) -> tuple[dict[tuple[str, str], tuple[str, Optional[str]]], dict[str, tuple[str, Optional[str]]]]:
    rows = conn.execute(
        """
        SELECT nome_limpo, nome_arquivo_original, caminho_destino,
               ritmo_sugerido, subpasta_funk, status, confianca_ia
        FROM faixas
        WHERE is_duplicata = 0
          AND is_producao_sample = 0
          AND ritmo_sugerido IS NOT NULL
          AND TRIM(ritmo_sugerido) != ''
          AND (
                status = 'APROVADO'
                OR (
                    status = 'MOVIDO'
                    AND caminho_destino IS NOT NULL
                    AND UPPER(caminho_destino) NOT LIKE '%_TRIAGEM%'
                )
              )
        """
    ).fetchall()

    by_name_folder: dict[tuple[str, str], tuple[str, Optional[str]]] = {}
    by_name_only: dict[str, tuple[str, Optional[str]]] = {}

    for r in rows:
        ritmo = r["ritmo_sugerido"]
        subpasta = r["subpasta_funk"]
        if ritmo not in RITMOS_VALIDOS:
            continue
        if ritmo == "01_Funk":
            if subpasta not in SUBPASTAS_FUNK:
                continue
        else:
            subpasta = None

        nome = (r["nome_limpo"] or "").strip()
        if not nome and r["nome_arquivo_original"]:
            nome = Path(r["nome_arquivo_original"]).stem
        pasta = str(Path(r["caminho_destino"]).parent).lower() if r["caminho_destino"] else ""
        key_pair = (nome.lower(), pasta)
        by_name_folder[key_pair] = (ritmo, subpasta)
        by_name_only.setdefault(nome.lower(), (ritmo, subpasta))

    return by_name_folder, by_name_only


def resolve_category_label(
    ritmo: Optional[str],
    subpasta: Optional[str],
    confianca: Optional[int],
) -> str:
    if confianca is None or confianca < 85:
        return TRIAGEM_LABEL
    if ritmo == "01_Funk":
        return CATEGORY_LABELS.get(("01_Funk", subpasta), TRIAGEM_LABEL)
    return CATEGORY_LABELS.get((ritmo or "", None), TRIAGEM_LABEL)


def call_gemini_batch(client, model_name: str, batch_payload: list[dict], max_retries: int = 8) -> list[dict]:
    from google.genai import types

    user_prompt = (
        "Classifique o lote de faixas abaixo e retorne o JSON no schema solicitado:\n"
        + json.dumps(batch_payload, ensure_ascii=False)
    )
    delays = [4, 8, 15, 25, 40, 60, 60, 60]

    for attempt in range(max_retries):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_PROMPT,
                    response_mime_type="application/json",
                    response_schema=LoteClassificacao,
                    temperature=0.1,
                ),
            )
            parsed = LoteClassificacao.model_validate_json(response.text)
            return [item.model_dump() for item in parsed.faixas]
        except Exception as exc:
            if attempt == max_retries - 1:
                raise
            wait = delays[min(attempt, len(delays) - 1)]
            print(f"  [Retry {attempt + 1}/{max_retries}] Erro Gemini ({exc}). Aguardando {wait}s...", flush=True)
            time.sleep(wait)
    return []


def run_classificar(batch_size: int = 50) -> None:
    load_dotenv(BASE_DIR / ".env")
    if not RELATORIO_CSV.exists():
        print(f"Erro: arquivo não encontrado: {RELATORIO_CSV}", file=sys.stderr)
        sys.exit(1)

    backup_durations = load_backup_durations()

    conn = get_connection(DB_PATH)
    init_spotify_table(conn)
    cur = conn.cursor()

    by_name_folder, by_name_only = load_approved_hd_lookup(conn)

    existing_rows = {
        r["track_uri"]: dict(r)
        for r in cur.execute("SELECT * FROM spotify_faixas").fetchall()
    }

    inherited_hd_new = 0
    csv_total = 0

    with RELATORIO_CSV.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            uri = (row.get("track_uri") or "").strip()
            if not uri:
                continue
            csv_total += 1

            artistas = (row.get("artistas") or "").strip()
            titulo = (row.get("titulo") or "").strip()
            playlists_spotify = (row.get("playlists_spotify") or "").strip()
            status_match = (row.get("status_match") or "").strip()
            duracao_seg = backup_durations.get(uri) or parse_duration_mmss(row.get("duracao_spotify"))

            nome_no_hd = (row.get("nome_no_hd") or "").strip()
            pasta_no_hd = (row.get("pasta_no_hd") or "").strip()
            status_no_hd = (row.get("status_no_hd") or "").strip()

            prev = existing_rows.get(uri)

            # Verifica herança do HD para JA_TENHO aprovado (fora de _TRIAGEM / REVISAO_MANUAL)
            hd_match = None
            if (
                status_match == "JA_TENHO"
                and "_TRIAGEM" not in status_no_hd.upper()
                and "REVISAO_MANUAL" not in status_no_hd.upper()
                and nome_no_hd
            ):
                hd_match = by_name_folder.get((nome_no_hd.lower(), pasta_no_hd.lower()))
                if not hd_match:
                    hd_match = by_name_only.get(nome_no_hd.lower())

            if prev is None:
                if hd_match:
                    ritmo, subpasta = hd_match
                    cur.execute(
                        """
                        INSERT INTO spotify_faixas (
                            track_uri, artistas, titulo, duracao_segundos,
                            playlists_spotify, status_match,
                            ritmo_sugerido, subpasta_funk, confianca_ia, origem_classificacao
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 100, 'HD')
                        """,
                        (uri, artistas, titulo, duracao_seg, playlists_spotify, status_match, ritmo, subpasta),
                    )
                    inherited_hd_new += 1
                else:
                    cur.execute(
                        """
                        INSERT INTO spotify_faixas (
                            track_uri, artistas, titulo, duracao_segundos,
                            playlists_spotify, status_match
                        ) VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (uri, artistas, titulo, duracao_seg, playlists_spotify, status_match),
                    )
            else:
                # Atualiza metadados sem perder classificação já salva (checkpoint)
                if prev["origem_classificacao"] is None and hd_match:
                    ritmo, subpasta = hd_match
                    cur.execute(
                        """
                        UPDATE spotify_faixas
                        SET artistas = ?, titulo = ?, duracao_segundos = ?,
                            playlists_spotify = ?, status_match = ?,
                            ritmo_sugerido = ?, subpasta_funk = ?,
                            confianca_ia = 100, origem_classificacao = 'HD'
                        WHERE track_uri = ?
                        """,
                        (artistas, titulo, duracao_seg, playlists_spotify, status_match, ritmo, subpasta, uri),
                    )
                    inherited_hd_new += 1
                else:
                    cur.execute(
                        """
                        UPDATE spotify_faixas
                        SET artistas = ?, titulo = ?, duracao_segundos = ?,
                            playlists_spotify = ?, status_match = ?
                        WHERE track_uri = ?
                        """,
                        (artistas, titulo, duracao_seg, playlists_spotify, status_match, uri),
                    )

    conn.commit()

    # Busca pendentes de classificação por IA
    def get_pending() -> list[dict]:
        return [
            dict(r)
            for r in cur.execute(
                """
                SELECT track_uri, artistas, titulo, duracao_segundos, playlists_spotify
                FROM spotify_faixas
                WHERE origem_classificacao IS NULL
                ORDER BY status_match, artistas, titulo
                """
            ).fetchall()
        ]

    pending = get_pending()
    if pending:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            conn.close()
            print("Erro: GEMINI_API_KEY não encontrada no .env.", file=sys.stderr)
            sys.exit(1)

        from google import genai

        client = genai.Client(api_key=api_key)
        model_name = os.getenv("GEMINI_MODEL_SPOTIFY", os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")).strip()

        # Até 2 passadas caso algum item isolado seja omitido em um lote
        for pass_num in (1, 2):
            pending = get_pending()
            if not pending:
                break
            total_batches = (len(pending) + batch_size - 1) // batch_size
            prefix = f"[Passada {pass_num}] " if pass_num > 1 else ""
            print(f"{prefix}Classificando {len(pending)} faixas via {model_name} ({total_batches} lotes de {batch_size})...", flush=True)

            for b_idx in range(total_batches):
                chunk = pending[b_idx * batch_size : (b_idx + 1) * batch_size]
                idx_to_track = {i: t for i, t in enumerate(chunk)}
                payload = [
                    {
                        "id": i,
                        "artistas": t["artistas"],
                        "titulo": t["titulo"],
                        "duracao_segundos": t["duracao_segundos"],
                        "playlists_spotify": t["playlists_spotify"],
                    }
                    for i, t in enumerate(chunk)
                ]

                results = call_gemini_batch(client, model_name, payload)

                for item in results:
                    idx = item["id"]
                    if idx not in idx_to_track:
                        continue
                    track = idx_to_track[idx]
                    ritmo = item["ritmo_sugerido"]
                    subpasta = item["subpasta_funk"]
                    confianca = int(item["confianca_ia"])

                    if ritmo == "01_Funk":
                        if (track["duracao_segundos"] or 0) > 360:
                            subpasta = "07_Sets_e_Medleys"
                        elif subpasta not in SUBPASTAS_FUNK:
                            subpasta = None
                            confianca = min(confianca, 70)
                    else:
                        subpasta = None

                    cur.execute(
                        """
                        UPDATE spotify_faixas
                        SET ritmo_sugerido = ?,
                            subpasta_funk = ?,
                            confianca_ia = ?,
                            origem_classificacao = 'IA'
                        WHERE track_uri = ?
                        """,
                        (ritmo, subpasta, confianca, track["track_uri"]),
                    )

                conn.commit()
                if (b_idx + 1) % 10 == 0 or (b_idx + 1) == total_batches:
                    print(f"  Lote {b_idx + 1}/{total_batches} salvo (checkpoint).", flush=True)

    # Exporta spotify_data/faltando_classificado.csv
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    faltando_rows = cur.execute(
        """
        SELECT artistas, titulo, ritmo_sugerido, subpasta_funk,
               confianca_ia, playlists_spotify, track_uri
        FROM spotify_faixas
        WHERE status_match = 'FALTANDO'
        ORDER BY
            COALESCE(ritmo_sugerido, 'ZZZ'),
            COALESCE(subpasta_funk, ''),
            LOWER(artistas),
            LOWER(titulo)
        """
    ).fetchall()

    with FALTANDO_CLASSIFICADO_CSV.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "artistas",
                "titulo",
                "ritmo_sugerido",
                "subpasta_funk",
                "confianca_ia",
                "playlists_spotify",
                "track_uri",
            ],
        )
        writer.writeheader()
        for r in faltando_rows:
            writer.writerow(dict(r))

    # Resumo por ritmo
    all_rows = cur.execute(
        """
        SELECT status_match, ritmo_sugerido, subpasta_funk, confianca_ia, origem_classificacao
        FROM spotify_faixas
        """
    ).fetchall()
    conn.close()

    stats: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "faltando": 0, "ja_tenho": 0, "possivel": 0})
    origem_counts: dict[str, int] = defaultdict(int)
    triagem_total = 0

    for r in all_rows:
        origem_counts[r["origem_classificacao"] or "PENDENTE"] += 1
        label = resolve_category_label(r["ritmo_sugerido"], r["subpasta_funk"], r["confianca_ia"])
        if label == TRIAGEM_LABEL:
            triagem_total += 1
        bucket = stats[label]
        bucket["total"] += 1
        sm = r["status_match"]
        if sm == "FALTANDO":
            bucket["faltando"] += 1
        elif sm == "JA_TENHO":
            bucket["ja_tenho"] += 1
        elif sm == "POSSIVEL_MATCH":
            bucket["possivel"] += 1

    ordered_labels = list(CATEGORY_LABELS.values()) + [TRIAGEM_LABEL]
    print("\n=== RESUMO CLASSIFICAÇÃO SPOTIFY ===")
    print(
        f"Total CSV: {csv_total} | Origem HD: {origem_counts['HD']} | "
        f"Origem IA: {origem_counts['IA']} | Triagem (<85%): {triagem_total}"
    )
    print(f"\n{'Categoria':<34} {'Total':>6} {'Já Tenho':>9} {'Possível':>9} {'Faltando':>9}")
    print("-" * 71)
    for label in ordered_labels:
        b = stats.get(label)
        if not b or b["total"] == 0:
            continue
        print(f"{label:<34} {b['total']:>6} {b['ja_tenho']:>9} {b['possivel']:>9} {b['faltando']:>9}")
    print(f"\nExportado: {FALTANDO_CLASSIFICADO_CSV} ({len(faltando_rows)} faixas faltando)")


def build_spotify_write_client() -> spotipy.Spotify:
    load_dotenv(BASE_DIR / ".env")
    client_id = os.getenv("SPOTIPY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIPY_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("SPOTIPY_REDIRECT_URI", "").strip()

    missing = [
        k
        for k, v in (
            ("SPOTIPY_CLIENT_ID", client_id),
            ("SPOTIPY_CLIENT_SECRET", client_secret),
            ("SPOTIPY_REDIRECT_URI", redirect_uri),
        )
        if not v
    ]
    if missing:
        print(f"Erro: variáveis ausentes no .env: {', '.join(missing)}", file=sys.stderr)
        sys.exit(1)

    auth_manager = SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        scope=WRITE_SCOPES,
        cache_path=str(CACHE_WRITE_PATH),
        open_browser=True,
    )
    return spotipy.Spotify(
        auth_manager=auth_manager,
        requests_timeout=20,
        retries=5,
        status_retries=5,
        backoff_factor=0.5,
    )


def spotify_call_with_429_retry(fn, *args, max_retries: int = 8, **kwargs):
    for attempt in range(max_retries):
        try:
            return fn(*args, **kwargs)
        except SpotifyException as exc:
            if exc.http_status == 429 and attempt < max_retries - 1:
                retry_after = 2
                if exc.headers and "Retry-After" in exc.headers:
                    try:
                        retry_after = int(exc.headers["Retry-After"]) + 1
                    except ValueError:
                        retry_after = 2 ** (attempt + 1)
                else:
                    retry_after = min(60, 2 ** (attempt + 1))
                time.sleep(retry_after)
                continue
            raise


def fetch_existing_private_playlists(sp: spotipy.Spotify, user_id: str) -> dict[str, str]:
    existing: dict[str, str] = {}
    page = spotify_call_with_429_retry(sp.current_user_playlists, limit=50)
    while page:
        for pl in page.get("items") or []:
            if not pl:
                continue
            owner_id = (pl.get("owner") or {}).get("id", "")
            is_public = pl.get("public")
            name = (pl.get("name") or "").strip()
            if owner_id == user_id and is_public is False and name:
                existing.setdefault(name, pl["id"])
        page = spotify_call_with_429_retry(sp.next, page) if page.get("next") else None
    return existing


def fetch_playlist_track_uris(sp: spotipy.Spotify, playlist_id: str) -> set[str]:
    uris: set[str] = set()
    page = spotify_call_with_429_retry(
        sp.playlist_items,
        playlist_id,
        limit=50,
        additional_types=("track",),
    )
    while page:
        for entry in page.get("items") or []:
            if not entry:
                continue
            track_obj = entry.get("item") or entry.get("track")
            if isinstance(track_obj, dict):
                uri = track_obj.get("uri")
                if uri:
                    uris.add(uri)
        page = spotify_call_with_429_retry(sp.next, page) if page.get("next") else None
    return uris


def run_aplicar(faltando_por_ritmo: bool = False) -> None:
    conn = get_connection(DB_PATH)
    init_spotify_table(conn)
    rows = conn.execute(
        """
        SELECT track_uri, status_match, ritmo_sugerido, subpasta_funk, confianca_ia, origem_classificacao
        FROM spotify_faixas
        ORDER BY LOWER(artistas), LOWER(titulo)
        """
    ).fetchall()
    conn.close()

    if not rows:
        print("Erro: tabela spotify_faixas vazia. Rode primeiro com --classificar.", file=sys.stderr)
        sys.exit(1)

    unclassified = sum(1 for r in rows if not r["origem_classificacao"])
    if unclassified:
        print(
            f"Erro: existem {unclassified} faixas sem classificação. Rode --classificar antes de --aplicar.",
            file=sys.stderr,
        )
        sys.exit(1)

    # Monta mapa de playlists alvo (somente URIs spotify:track:...)
    target_playlists: dict[str, list[str]] = defaultdict(list)
    skipped_invalid_uris: list[str] = []

    for r in rows:
        uri = (r["track_uri"] or "").strip()
        if not VALID_TRACK_URI_RE.match(uri):
            skipped_invalid_uris.append(uri)
            continue

        label = resolve_category_label(r["ritmo_sugerido"], r["subpasta_funk"], r["confianca_ia"])
        target_playlists[f"[DJ] {label}"].append(uri)

        if r["status_match"] == "FALTANDO":
            target_playlists["[DJ] _FALTANDO NO HD"].append(uri)
            if faltando_por_ritmo:
                target_playlists[f"[COMPRAR] {label}"].append(uri)

    # Ordem previsível de criação
    ordered_names = [f"[DJ] {lbl}" for lbl in CATEGORY_LABELS.values()]
    ordered_names.append(f"[DJ] {TRIAGEM_LABEL}")
    ordered_names.append("[DJ] _FALTANDO NO HD")
    if faltando_por_ritmo:
        ordered_names.extend(f"[COMPRAR] {lbl}" for lbl in CATEGORY_LABELS.values())
        ordered_names.append(f"[COMPRAR] {TRIAGEM_LABEL}")

    sp = build_spotify_write_client()
    user_id = spotify_call_with_429_retry(sp.current_user)["id"]
    existing_private = fetch_existing_private_playlists(sp, user_id)

    created_count = 0
    updated_count = 0
    unchanged_count = 0
    total_inserted = 0

    for pl_name in ordered_names:
        uris = list(dict.fromkeys(target_playlists.get(pl_name, [])))
        if not uris:
            continue

        if pl_name in existing_private:
            pl_id = existing_private[pl_name]
            already_in = fetch_playlist_track_uris(sp, pl_id)
            to_add = [u for u in uris if u not in already_in]
            is_new = False
        else:
            created = spotify_call_with_429_retry(
                sp.current_user_playlist_create,
                name=pl_name,
                public=False,
                description="Organizado automaticamente pelo Organizador DJ Dembass",
            )
            pl_id = created["id"]
            existing_private[pl_name] = pl_id
            to_add = uris
            is_new = True
            created_count += 1
            time.sleep(0.3)

        if not to_add:
            if not is_new:
                unchanged_count += 1
            continue

        for i in range(0, len(to_add), 100):
            chunk = to_add[i : i + 100]
            spotify_call_with_429_retry(sp.playlist_add_items, pl_id, chunk)
            total_inserted += len(chunk)
            time.sleep(0.3)

        if not is_new:
            updated_count += 1

    print("\n=== RESUMO APLICAÇÃO NO SPOTIFY ===")
    print(f"Playlists criadas:          {created_count}")
    print(f"Playlists atualizadas:      {updated_count}")
    print(f"Playlists já em dia:        {unchanged_count}")
    print(f"Total de faixas inseridas:  {total_inserted}")
    if skipped_invalid_uris:
        print(f"URIs locais/inválidas puladas: {len(skipped_invalid_uris)} ({', '.join(skipped_invalid_uris[:5])})")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Classifica faixas do Spotify e organiza em playlists privadas [DJ] sem alterar playlists existentes."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--classificar",
        action="store_true",
        help="Classifica as faixas no SQLite (HD + Gemini) e exporta faltando_classificado.csv.",
    )
    mode.add_argument(
        "--aplicar",
        action="store_true",
        help="Cria/atualiza playlists privadas [DJ] na conta do Spotify (idempotente).",
    )
    parser.add_argument(
        "--faltando-por-ritmo",
        action="store_true",
        help="(Usado com --aplicar) Cria também playlists [COMPRAR] <Ritmo> para faixas faltando.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=50,
        help="(Usado com --classificar) Tamanho do lote enviado à IA (padrão: 50).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.classificar:
        run_classificar(batch_size=args.batch_size)
    elif args.aplicar:
        run_aplicar(faltando_por_ritmo=args.faltando_por_ritmo)


if __name__ == "__main__":
    main()
