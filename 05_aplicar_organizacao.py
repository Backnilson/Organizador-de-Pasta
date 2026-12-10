import argparse
import json
import os
import re
import shutil
from collections import Counter
from pathlib import Path

from mutagen.id3 import COMM, ID3, ID3NoHeaderError, TCON

from database import DB_PATH, get_connection

DEST_BASE = Path(r"D:\Biblioteca_Organizada")
MANIFEST_PATH = Path(__file__).resolve().parent / "rollback_manifest.json"
INVALID_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_name(name: str, fallback: str = "Sem_Nome") -> str:
    cleaned = INVALID_CHARS_RE.sub(" ", name or "").strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    # Limita tamanho para evitar MAX_PATH no Windows
    return cleaned[:160].strip(" .") or fallback


def resolve_collision(dest_dir: Path, stem: str, ext: str) -> Path:
    candidate = dest_dir / f"{stem}{ext}"
    if not candidate.exists():
        return candidate
    idx = 2
    while True:
        candidate = dest_dir / f"{stem} ({idx}){ext}"
        if not candidate.exists():
            return candidate
        idx += 1


def clean_genre_label(ritmo: str | None, is_prod: int) -> str:
    if is_prod:
        return "Producao e Samples"
    if not ritmo:
        return "Triagem"
    parts = ritmo.split("_", 1)
    label = parts[1] if len(parts) == 2 else ritmo
    return label.replace("_", " ")


def write_id3_tags(mp3_path: Path, ritmo: str | None, vertente: str | None, tags_herdadas: str, is_prod: int):
    try:
        try:
            tags = ID3(str(mp3_path))
        except ID3NoHeaderError:
            tags = ID3()

        genre_txt = clean_genre_label(ritmo, is_prod)
        tags.delall("TCON")
        tags.add(TCON(encoding=3, text=[genre_txt]))

        ritmo_val = "00_Producao_e_Samples" if is_prod else (ritmo or "TRIAGEM")
        vert_val = vertente or ""
        tags_val = tags_herdadas or ""
        comm_text = f"DJDembass_Ritmo={ritmo_val};Vertente={vert_val};Tags={tags_val}"

        # Remove apenas comentário técnico anterior da nossa chave
        tags.delall("COMM:DJDembass")
        tags.add(COMM(encoding=3, lang="por", desc="DJDembass", text=[comm_text]))
        tags.save(str(mp3_path))
    except Exception:
        pass


def determine_target(row) -> tuple[Path, str, str]:
    ext = (row["extensao"] or os.path.splitext(row["nome_arquivo_original"])[1]).lower()
    if row["is_duplicata"]:
        rel = "_QUARENTENA_DUPLICATAS"
        orig_stem = os.path.splitext(row["nome_arquivo_original"] or f"faixa_{row['id']}")[0]
        stem = sanitize_name(f"ID{row['id']}_{orig_stem}", f"ID{row['id']}")
        return DEST_BASE / rel, stem, rel

    if row["is_producao_sample"]:
        rel = "00_Producao_e_Samples"
        stem = sanitize_name(row["nome_limpo"], f"faixa_{row['id']}")
        return DEST_BASE / rel, stem, rel

    if row["status"] == "REVISAO_MANUAL" or not row["ritmo_sugerido"]:
        rel = "_TRIAGEM"
        stem = sanitize_name(row["nome_limpo"], f"faixa_{row['id']}")
        return DEST_BASE / rel, stem, rel

    ritmo = row["ritmo_sugerido"]
    if ritmo == "01_Funk" and row["subpasta_funk"]:
        rel = f"01_Funk\\{row['subpasta_funk']}"
    else:
        rel = ritmo
    stem = sanitize_name(row["nome_limpo"], f"faixa_{row['id']}")
    return DEST_BASE / rel, stem, rel


def main():
    parser = argparse.ArgumentParser(description="Aplicar organização física no D:\\ (Etapa 5)")
    parser.add_argument(
        "--confirmar",
        action="store_true",
        help="Executa sem solicitar confirmação interativa no terminal",
    )
    args = parser.parse_args()

    if not args.confirmar:
        resp = input('DIGITE "EXECUTAR" PARA MOVER OS ARQUIVOS: ').strip()
        if resp != "EXECUTAR":
            print("Operação cancelada.")
            return

    manifest = []
    if MANIFEST_PATH.exists():
        try:
            manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        except Exception:
            manifest = []

    conn = get_connection(DB_PATH)
    cur = conn.cursor()
    rows = cur.execute(
        """
        SELECT id, caminho_origem, nome_arquivo_original, nome_limpo, extensao,
               tags_herdadas, is_producao_sample, is_duplicata,
               ritmo_sugerido, subpasta_funk, status
        FROM faixas
        WHERE status != 'MOVIDO'
        ORDER BY id ASC
        """
    ).fetchall()

    moved_counts = Counter()
    missing_count = 0
    error_count = 0
    id3_updated = 0
    total_moved = 0

    for idx, row in enumerate(rows, 1):
        src = Path(row["caminho_origem"])
        dest_dir, stem, rel_folder = determine_target(row)
        ext = (row["extensao"] or src.suffix).lower()

        if not src.exists():
            expected_dest = dest_dir / f"{stem}{ext}"
            if expected_dest.exists():
                manifest.append(
                    {
                        "id": row["id"],
                        "origem": str(src),
                        "destino": str(expected_dest),
                        "status_anterior": row["status"],
                    }
                )
                cur.execute(
                    "UPDATE faixas SET caminho_destino = ?, status = 'MOVIDO' WHERE id = ?",
                    (str(expected_dest), row["id"]),
                )
                moved_counts[rel_folder] += 1
                total_moved += 1
                continue
            missing_count += 1
            continue

        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_path = resolve_collision(dest_dir, stem, ext)
            shutil.move(str(src), str(dest_path))

            if ext == ".mp3" and not row["is_duplicata"]:
                write_id3_tags(
                    dest_path,
                    row["ritmo_sugerido"],
                    row["subpasta_funk"],
                    row["tags_herdadas"] or "",
                    int(row["is_producao_sample"] or 0),
                )
                id3_updated += 1

            manifest.append(
                {
                    "id": row["id"],
                    "origem": str(src),
                    "destino": str(dest_path),
                    "status_anterior": row["status"],
                }
            )
            cur.execute(
                "UPDATE faixas SET caminho_destino = ?, status = 'MOVIDO' WHERE id = ?",
                (str(dest_path), row["id"]),
            )
            moved_counts[rel_folder] += 1
            total_moved += 1

            if total_moved % 25 == 0:
                conn.commit()
                MANIFEST_PATH.write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        except Exception as exc:
            error_count += 1
            print(f"[ERRO] ID {row['id']} ({src}): {exc}")

    conn.commit()
    conn.close()

    MANIFEST_PATH.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("======================================================================")
    print("RESUMO DA ORGANIZAÇÃO FÍSICA (D:\\Biblioteca_Organizada)")
    print("======================================================================")
    print(f"Total movido com sucesso: {total_moved}")
    print(f"Tags ID3 gravadas (.mp3): {id3_updated}")
    print(f"Arquivos ausentes:        {missing_count}")
    print(f"Erros ao mover:           {error_count}")
    print(f"Manifesto de rollback:    {MANIFEST_PATH}")
    print("\nArquivos movidos por pasta:")
    for folder in sorted(moved_counts.keys()):
        print(f"  {folder}: {moved_counts[folder]}")


if __name__ == "__main__":
    main()
