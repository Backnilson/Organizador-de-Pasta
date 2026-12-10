import asyncio
import re
from collections import defaultdict

from rapidfuzz import fuzz
from shazamio import Shazam

from database import DB_PATH, get_connection

GENERIC_NAME_RE = re.compile(
    r"^(AUD|AUDIO|PTT|REC|WhatsAp|Track|Faixa)\s*[-_]?\d*", re.IGNORECASE
)

EXT_PRIORITY = {
    ".wav": 3,
    ".flac": 3,
    ".m4a": 2,
    ".aac": 1,
    ".mp3": 1,
    ".ogg": 0,
    ".wma": 0,
}


def merge_tags(*tag_strings: str) -> str:
    merged = set()
    for ts in tag_strings:
        if not ts:
            continue
        for tag in ts.split(","):
            t = tag.strip()
            if t:
                merged.add(t)
    return ",".join(sorted(merged))


def deduplicate_exact_hash(conn) -> int:
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT id, caminho_origem, nome_arquivo_original, hash_sha256,
               tags_herdadas, is_producao_sample
        FROM faixas
        WHERE is_duplicata = 0 AND hash_sha256 IS NOT NULL AND hash_sha256 != ''
        """
    ).fetchall()

    groups = defaultdict(list)
    for r in rows:
        groups[(r["is_producao_sample"], r["hash_sha256"])].append(dict(r))

    total_hash_dups = 0
    for (_, _), items in groups.items():
        if len(items) < 2:
            continue

        # Vencedor: caminho mais curto/limpo
        items.sort(
            key=lambda x: (
                len(x["caminho_origem"]),
                len(x["nome_arquivo_original"]),
                x["id"],
            )
        )
        winner = items[0]
        losers = items[1:]

        combined_tags = merge_tags(
            winner["tags_herdadas"], *(l["tags_herdadas"] for l in losers)
        )
        if combined_tags != (winner["tags_herdadas"] or ""):
            cur.execute(
                "UPDATE faixas SET tags_herdadas = ? WHERE id = ?",
                (combined_tags, winner["id"]),
            )

        for loser in losers:
            motivo = f"Hash idêntico ao ID {winner['id']}"
            cur.execute(
                """
                UPDATE faixas
                SET is_duplicata = 1,
                    duplicata_de_id = ?,
                    motivo_duplicata = ?,
                    status = 'DUPLICATA'
                WHERE id = ?
                """,
                (winner["id"], motivo, loser["id"]),
            )
            total_hash_dups += 1

    conn.commit()
    return total_hash_dups


def winner_rank(track: dict) -> tuple:
    bitrate = track["bitrate_kbps"] or 0
    ext_score = EXT_PRIORITY.get((track["extensao"] or "").lower(), 0)
    # Maior bitrate vence; empate -> melhor extensão; empate -> nome/caminho mais curto; menor id
    return (
        bitrate,
        ext_score,
        -len(track["nome_arquivo_original"] or ""),
        -len(track["caminho_origem"] or ""),
        -track["id"],
    )


def deduplicate_fuzzy(conn) -> tuple[int, list[dict]]:
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT id, caminho_origem, nome_arquivo_original, nome_limpo, extensao,
               duracao_segundos, bitrate_kbps, tags_herdadas
        FROM faixas
        WHERE is_duplicata = 0
          AND is_producao_sample = 0
          AND duracao_segundos IS NOT NULL
        ORDER BY duracao_segundos ASC, id ASC
        """
    ).fetchall()

    tracks = [dict(r) for r in rows]
    for t in tracks:
        t["_norm_name"] = (t["nome_limpo"] or "").lower().strip()

    eliminated = set()
    fuzzy_examples = []
    total_fuzzy_dups = 0

    n = len(tracks)
    for i in range(n):
        a = tracks[i]
        if a["id"] in eliminated or not a["_norm_name"]:
            continue

        dur_a = a["duracao_segundos"]
        for j in range(i + 1, n):
            b = tracks[j]
            if b["duracao_segundos"] - dur_a > 2.5:
                break
            if b["id"] in eliminated or not b["_norm_name"]:
                continue

            score = fuzz.token_sort_ratio(a["_norm_name"], b["_norm_name"])
            if score < 92:
                continue

            if winner_rank(a) >= winner_rank(b):
                winner, loser = a, b
            else:
                winner, loser = b, a

            # Mescla tags no vencedor
            combined_tags = merge_tags(winner["tags_herdadas"], loser["tags_herdadas"])
            winner["tags_herdadas"] = combined_tags
            cur.execute(
                "UPDATE faixas SET tags_herdadas = ? WHERE id = ?",
                (combined_tags, winner["id"]),
            )

            br_w = winner["bitrate_kbps"] or 0
            br_l = loser["bitrate_kbps"] or 0
            if br_l != br_w:
                motivo = f"Fuzzy {score:.0f}% - menor bitrate {br_l}k vs {br_w}k"
            elif (loser["extensao"] or "").lower() != (winner["extensao"] or "").lower():
                motivo = (
                    f"Fuzzy {score:.0f}% - empate bitrate {br_l}k "
                    f"({loser['extensao']} vs {winner['extensao']})"
                )
            else:
                motivo = f"Fuzzy {score:.0f}% - empate bitrate {br_l}k (nome menos limpo)"

            cur.execute(
                """
                UPDATE faixas
                SET is_duplicata = 1,
                    duplicata_de_id = ?,
                    motivo_duplicata = ?,
                    status = 'DUPLICATA'
                WHERE id = ?
                """,
                (winner["id"], motivo, loser["id"]),
            )
            eliminated.add(loser["id"])
            total_fuzzy_dups += 1

            if len(fuzzy_examples) < 5:
                fuzzy_examples.append(
                    {
                        "score": score,
                        "winner_name": winner["nome_arquivo_original"],
                        "winner_br": br_w,
                        "winner_ext": winner["extensao"],
                        "loser_name": loser["nome_arquivo_original"],
                        "loser_br": br_l,
                        "loser_ext": loser["extensao"],
                        "motivo": motivo,
                    }
                )

            if loser["id"] == a["id"]:
                break

    conn.commit()
    return total_fuzzy_dups, fuzzy_examples


async def rescue_generic_with_shazam(conn) -> tuple[int, list[dict]]:
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT id, caminho_origem, nome_arquivo_original, nome_limpo
        FROM faixas
        WHERE is_duplicata = 0 AND is_producao_sample = 0
        ORDER BY id ASC
        """
    ).fetchall()

    candidates = [dict(r) for r in rows if GENERIC_NAME_RE.match(r["nome_limpo"] or "")]
    if not candidates:
        return 0, []

    shazam = Shazam()
    identified = []

    for idx, track in enumerate(candidates):
        if idx > 0:
            await asyncio.sleep(1.5)
        try:
            out = await shazam.recognize(track["caminho_origem"])
            track_info = out.get("track") if isinstance(out, dict) else None
            if track_info:
                title = (track_info.get("title") or "").strip()
                artist = (track_info.get("subtitle") or "").strip()
                if title or artist:
                    new_clean = (
                        f"{artist} - {title}" if artist and title else (title or artist)
                    )
                    cur.execute(
                        """
                        UPDATE faixas
                        SET tag_artista = ?, tag_titulo = ?, nome_limpo = ?
                        WHERE id = ?
                        """,
                        (artist, title, new_clean, track["id"]),
                    )
                    conn.commit()
                    identified.append(
                        {
                            "id": track["id"],
                            "original": track["nome_arquivo_original"],
                            "descoberto": new_clean,
                        }
                    )
        except Exception as exc:
            print(f"  [Shazam aviso] ID {track['id']} ({track['nome_arquivo_original']}): {exc}")

    return len(candidates), identified


def main():
    conn = get_connection(DB_PATH)
    try:
        print("1/3 Executando deduplicação exata (SHA-256)...")
        hash_dups = deduplicate_exact_hash(conn)

        print("2/3 Executando deduplicação inteligente (Fuzzy + Duração/Bitrate)...")
        fuzzy_dups, fuzzy_examples = deduplicate_fuzzy(conn)

        print("3/3 Executando resgate de áudios sem nome via Shazam...")
        shazam_analyzed, shazam_identified = asyncio.run(
            rescue_generic_with_shazam(conn)
        )

        ready_for_ia = conn.execute(
            """
            SELECT COUNT(*) FROM faixas
            WHERE status = 'ESCANEADO' AND is_duplicata = 0 AND is_producao_sample = 0
            """
        ).fetchone()[0]
    finally:
        conn.close()

    print("\n======================================================================")
    print("RELATÓRIO — ETAPA 2: DEDUPLICAÇÃO E RESGATE SHAZAM")
    print("======================================================================")
    print(f"Total de duplicatas por hash idêntico: {hash_dups}")
    print(f"Total de duplicatas por fuzzy/bitrate: {fuzzy_dups}")
    print(f"Total geral de duplicatas marcadas:    {hash_dups + fuzzy_dups}")

    print("\n5 exemplos de deduplicação fuzzy/bitrate:")
    if not fuzzy_examples:
        print("  (Nenhuma duplicata fuzzy encontrada)")
    else:
        for idx, ex in enumerate(fuzzy_examples, 1):
            print(f"  {idx}. Venceu: {ex['winner_name']} ({ex['winner_br']}k {ex['winner_ext']})")
            print(f"     Perdeu: {ex['loser_name']} ({ex['loser_br']}k {ex['loser_ext']})")
            print(f"     Motivo: {ex['motivo']}")

    print(f"\nÁudios genéricos/WhatsApp analisados pelo Shazam: {shazam_analyzed}")
    print(f"Áudios identificados pelo Shazam:                {len(shazam_identified)}")
    if shazam_identified:
        print("Nomes descobertos:")
        for item in shazam_identified:
            print(f"  - [ID {item['id']}] {item['original']} -> {item['descoberto']}")

    print(f"\nTotal final de faixas únicas prontas para a Etapa 4 (Classificação IA): {ready_for_ia}")


if __name__ == "__main__":
    main()
