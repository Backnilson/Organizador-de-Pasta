import hashlib
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path

import mutagen

from database import DB_PATH, get_connection, init_db

ROOT_DIR = "D:\\"
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".wma"}
IGNORED_SYSTEM_DIRS = {"$recycle.bin", "system volume information"}
IGNORED_ROOT_SUBDIRS = {os.path.normcase(os.path.abspath("D:\\Biblioteca_Organizada"))}

EXCLUDED_TAG_FOLDERS = {
    "aniversario",
    "aniversario 07",
    "aniversario lais",
    "baixadas",
    "nova pasta",
    "encher linguiça",
    "encher linguica",
    "musicas role",
    "sitio da melhora",
    "musicas 2.0",
    "2026 - dj dembass",
}

PRODUCAO_PREFIXES = (
    os.path.normcase(os.path.abspath("D:\\Produção")),
    os.path.normcase(os.path.abspath("D:\\Backup Virtual Dj[]")),
    os.path.normcase(os.path.abspath("D:\\Musicas 2.0\\Sample")),
)

PRODUCAO_TERMS = (
    "dj dembass",
    "dj dembas",
    "acapella",
    "kitdepontos",
    "sample",
    "ponto -",
    "rec-20",
)

CLEAN_PATTERNS = [
    re.compile(r"_spotdown\.org(\s*\(\d+\))?", re.IGNORECASE),
    re.compile(r"\(SPOTISAVER\)", re.IGNORECASE),
    re.compile(r"y2meta\.com\s*-\s*", re.IGNORECASE),
    re.compile(r"\(via Skyload\)(\.audio)?", re.IGNORECASE),
    re.compile(r"_(128|160|192|256|320)k\b", re.IGNORECASE),
    re.compile(r"\((MP3_)?(128|160|320)(K|\s*kbps)\)(_\d+)?", re.IGNORECASE),
    re.compile(r"-\s*(128|160|320)K\s*MP3", re.IGNORECASE),
    re.compile(r"\[(Official|Clipe|Letra|Audio|Video).*?\]", re.IGNORECASE),
    re.compile(
        r"\((Clipe Oficial|CLIPE OFICIAL|Letra Oficial|Audio Oficial|Official Video|Official Audio|Official Music Video|youtube|KondZilla|GR6 Explode)\)",
        re.IGNORECASE,
    ),
]


def normalize_text(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().strip()


def clean_filename(filename: str) -> str:
    stem, _ = os.path.splitext(filename)
    cleaned = stem
    for pattern in CLEAN_PATTERNS:
        cleaned = pattern.sub("", cleaned)

    # Normalizar underscores soltos e espaços múltiplos
    cleaned = re.sub(r"_+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.strip("-_ ").strip()
    return cleaned if cleaned else stem


def extract_inherited_tags(file_path: str) -> str:
    parent = os.path.dirname(file_path)
    parts = Path(parent).parts
    tags = set()

    for part in parts:
        if part.endswith("\\") or part.endswith(":"):
            continue
        seg_lower = part.strip().lower()
        seg_norm = normalize_text(part)

        if seg_lower in EXCLUDED_TAG_FOLDERS or seg_norm in EXCLUDED_TAG_FOLDERS:
            continue

        if "boas fortes" in seg_norm or "forte" in seg_norm:
            tags.add("#Forte")
            tags.add("#Boa")
        if any(k in seg_norm for k in ("boa", "boas", "melhores", "melhora", "daora", "top")):
            tags.add("#Boa")
        if "mais ou menos" in seg_norm:
            tags.add("#MaisOuMenos")
        if "inicio" in seg_norm:
            tags.add("#Inicio")
        if "virada" in seg_norm:
            tags.add("#Virada")
        if "pra elas" in seg_norm:
            tags.add("#PraElas")
        if "muito lenta" in seg_norm or "lenta" in seg_norm:
            tags.add("#Lenta")
        if any(k in seg_norm for k in ("tiktok", "famosinha", "famosinhas", "conhecidas", "conhecidos")):
            tags.add("#Hit")
        if "mae" in seg_norm:
            tags.add("#Mae")
        if "nilton" in seg_norm:
            tags.add("#Nilton")
        if "danilo" in seg_norm:
            tags.add("#Danilo")
        if "aline" in seg_norm:
            tags.add("#Aline")

    return ",".join(sorted(tags))


def check_is_producao_sample(
    file_path: str, filename: str, tag_artista: str, tag_titulo: str
) -> bool:
    norm_path = os.path.normcase(os.path.abspath(file_path))
    for prefix in PRODUCAO_PREFIXES:
        if norm_path == prefix or norm_path.startswith(prefix + os.sep):
            return True

    parent_parts = [p.strip().lower() for p in Path(os.path.dirname(file_path)).parts]
    if "minhas" in parent_parts:
        return True

    haystack = " ".join(filter(None, [filename, tag_artista, tag_titulo])).lower()
    for term in PRODUCAO_TERMS:
        if term in haystack:
            return True

    return False


def compute_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def parse_bpm(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    try:
        s = str(value).strip().replace(",", ".")
        match = re.search(r"\d+(\.\d+)?", s)
        return float(match.group(0)) if match else None
    except (ValueError, TypeError):
        return None


def extract_metadata(file_path: str) -> dict:
    meta = {
        "duracao_segundos": None,
        "bitrate_kbps": None,
        "bpm": None,
        "tag_artista": "",
        "tag_titulo": "",
        "tag_genero_original": "",
    }
    try:
        audio = mutagen.File(file_path, easy=True)
        if audio is None:
            return meta
        if audio.info is not None:
            if getattr(audio.info, "length", None) is not None:
                meta["duracao_segundos"] = round(float(audio.info.length), 2)
            if getattr(audio.info, "bitrate", None):
                meta["bitrate_kbps"] = int(round(audio.info.bitrate / 1000))

        tags = audio.tags or {}

        def first_tag(key: str) -> str:
            val = tags.get(key)
            if isinstance(val, list) and val:
                return str(val[0]).strip()
            if val is not None:
                return str(val).strip()
            return ""

        meta["tag_artista"] = first_tag("artist")
        meta["tag_titulo"] = first_tag("title")
        meta["tag_genero_original"] = first_tag("genre")
        meta["bpm"] = parse_bpm(tags.get("bpm"))

        if meta["bpm"] is None:
            raw_audio = mutagen.File(file_path, easy=False)
            if raw_audio is not None and raw_audio.tags:
                for key in ("TBPM", "tmpo", "BPM"):
                    if key in raw_audio.tags:
                        meta["bpm"] = parse_bpm(raw_audio.tags[key])
                        if meta["bpm"] is not None:
                            break
    except Exception:
        pass
    return meta


def scan_drive(root_path: str):
    init_db(DB_PATH)
    conn = get_connection(DB_PATH)
    cur = conn.cursor()

    stack = [root_path]
    scanned = 0
    inserted = 0
    errors = 0
    batch = []

    insert_sql = """
        INSERT OR IGNORE INTO faixas (
            caminho_origem, pasta_pai_origem, nome_arquivo_original, nome_limpo,
            extensao, tamanho_bytes, hash_sha256, duracao_segundos, bitrate_kbps,
            bpm, tag_artista, tag_titulo, tag_genero_original, tags_herdadas,
            is_producao_sample, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ESCANEADO')
    """

    while stack:
        current_dir = stack.pop()
        norm_current = os.path.normcase(os.path.abspath(current_dir))
        if norm_current in IGNORED_ROOT_SUBDIRS:
            continue

        try:
            with os.scandir(current_dir) as it:
                entries = list(it)
        except (PermissionError, OSError):
            errors += 1
            continue

        subdirs = []
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() in IGNORED_SYSTEM_DIRS:
                        continue
                    norm_sub = os.path.normcase(os.path.abspath(entry.path))
                    if norm_sub in IGNORED_ROOT_SUBDIRS:
                        continue
                    subdirs.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    _, ext = os.path.splitext(entry.name)
                    ext_lower = ext.lower()
                    if ext_lower not in AUDIO_EXTS:
                        continue

                    file_path = entry.path
                    tamanho = entry.stat(follow_symlinks=False).st_size
                    nome_limpo = clean_filename(entry.name)
                    meta = extract_metadata(file_path)
                    tags_herdadas = extract_inherited_tags(file_path)
                    is_prod = 1 if check_is_producao_sample(
                        file_path, entry.name, meta["tag_artista"], meta["tag_titulo"]
                    ) else 0
                    file_hash = compute_sha256(file_path)

                    batch.append((
                        file_path,
                        current_dir,
                        entry.name,
                        nome_limpo,
                        ext_lower,
                        tamanho,
                        file_hash,
                        meta["duracao_segundos"],
                        meta["bitrate_kbps"],
                        meta["bpm"],
                        meta["tag_artista"],
                        meta["tag_titulo"],
                        meta["tag_genero_original"],
                        tags_herdadas,
                        is_prod,
                    ))
                    scanned += 1

                    if len(batch) >= 200:
                        cur.executemany(insert_sql, batch)
                        inserted += cur.rowcount
                        conn.commit()
                        batch.clear()
            except (PermissionError, OSError):
                errors += 1
                continue

        stack.extend(subdirs)

    if batch:
        cur.executemany(insert_sql, batch)
        inserted += cur.rowcount
        conn.commit()
        batch.clear()

    # Gerar resumo a partir do banco
    total_db = cur.execute("SELECT COUNT(*) FROM faixas").fetchone()[0]
    total_prod = cur.execute(
        "SELECT COUNT(*) FROM faixas WHERE is_producao_sample = 1"
    ).fetchone()[0]

    tag_counter = Counter()
    for row in cur.execute("SELECT tags_herdadas FROM faixas WHERE tags_herdadas != ''"):
        for tag in row[0].split(","):
            if tag:
                tag_counter[tag] += 1

    examples = cur.execute(
        """
        SELECT nome_arquivo_original, nome_limpo, tags_herdadas, pasta_pai_origem
        FROM faixas
        WHERE tags_herdadas != '' AND is_producao_sample = 0
        ORDER BY id
        LIMIT 5
        """
    ).fetchall()

    conn.close()

    print("======================================================================")
    print("RESUMO DO SCAN DE INVENTÁRIO (MODO SOMENTE LEITURA)")
    print("======================================================================")
    print(f"Arquivos escaneados nesta execução: {scanned}")
    print(f"Total de registros no banco (acervo_dembass.db): {total_db}")
    print(f"Total marcado como Produção/Samples: {total_prod}")
    print(f"Total comercial (elegível para dedup/IA): {total_db - total_prod}")
    print(f"Erros de leitura ignorados: {errors}")
    print("\nDistribuição das hashtags extraídas:")
    for tag, count in tag_counter.most_common():
        print(f"  {tag}: {count}")

    print("\n5 exemplos de nomes limpos com suas hashtags:")
    for i, ex in enumerate(examples, 1):
        print(f"  {i}. Original: {ex['nome_arquivo_original']}")
        print(f"     Limpo:    {ex['nome_limpo']}")
        print(f"     Tags:     {ex['tags_herdadas']}")
        print(f"     Pasta:    {ex['pasta_pai_origem']}")


if __name__ == "__main__":
    if not os.path.exists(ROOT_DIR):
        raise FileNotFoundError(f"Drive não encontrado: {ROOT_DIR}")
    scan_drive(ROOT_DIR)
