import argparse
import json
import shutil
from pathlib import Path

from database import DB_PATH, get_connection

MANIFEST_PATH = Path(__file__).resolve().parent / "rollback_manifest.json"


def main():
    parser = argparse.ArgumentParser(description="Desfazer movimentação da Etapa 5")
    parser.add_argument(
        "--confirmar",
        action="store_true",
        help="Executa o rollback sem solicitar confirmação interativa",
    )
    args = parser.parse_args()

    if not MANIFEST_PATH.exists():
        print(f"Manifesto não encontrado: {MANIFEST_PATH}")
        return

    if not args.confirmar:
        resp = input('DIGITE "DESFAZER" PARA RESTAURAR OS ARQUIVOS: ').strip()
        if resp != "DESFAZER":
            print("Rollback cancelado.")
            return

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    conn = get_connection(DB_PATH)
    cur = conn.cursor()

    restored = 0
    missing = 0
    errors = 0
    remaining = []

    for entry in reversed(manifest):
        src = Path(entry["destino"])
        orig = Path(entry["origem"])
        if not src.exists():
            missing += 1
            remaining.append(entry)
            continue
        try:
            orig.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(orig))
            cur.execute(
                "UPDATE faixas SET caminho_destino = NULL, status = ? WHERE id = ?",
                (entry["status_anterior"], entry["id"]),
            )
            restored += 1
            if restored % 200 == 0:
                conn.commit()
        except Exception as exc:
            errors += 1
            remaining.append(entry)
            print(f"[ERRO] ID {entry['id']} ({src} -> {orig}): {exc}")

    conn.commit()
    conn.close()

    MANIFEST_PATH.write_text(
        json.dumps(list(reversed(remaining)), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Rollback concluído! Restaurados: {restored} | Ausentes: {missing} | Erros: {errors}")


if __name__ == "__main__":
    main()
