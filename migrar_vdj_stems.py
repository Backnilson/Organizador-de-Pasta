import html
import json
import os
import re
import shutil
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

BASE_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = BASE_DIR / "rollback_manifest.json"
STEMS_ROLLBACK_PATH = BASE_DIR / "rollback_vdjstems_manifest.json"

IGNORED_DIRS = {"$recycle.bin", "system volume information"}
IGNORED_ABS = {os.path.normcase(os.path.abspath(r"D:\Biblioteca_Organizada"))}

SCAN_ROOTS = [
    Path("D:\\"),
    Path(r"C:\Users\Denilson\AppData\Local\VirtualDJ"),
]

VDJ_XML_DIRS = [
    Path(r"D:\VirtualDJ"),
    Path(r"C:\Users\Denilson\AppData\Local\VirtualDJ"),
]

FILEPATH_ATTR_RE = re.compile(r'FilePath="([^"]+)"')


def find_vdjstems(roots: list[Path]) -> list[Path]:
    found = []
    for root in roots:
        if not root.exists():
            continue
        stack = [str(root)]
        while stack:
            current = stack.pop()
            if os.path.normcase(os.path.abspath(current)) in IGNORED_ABS:
                continue
            try:
                with os.scandir(current) as it:
                    entries = list(it)
            except (PermissionError, OSError):
                continue
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() in IGNORED_DIRS:
                            continue
                        if os.path.normcase(os.path.abspath(entry.path)) in IGNORED_ABS:
                            continue
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        if entry.name.lower().endswith(".vdjstems"):
                            found.append(Path(entry.path))
                except (PermissionError, OSError):
                    continue
    return found


def migrate_stems(manifest: list[dict]) -> tuple[int, int]:
    migrated = 0
    errors = 0
    stems_log = []

    for entry in manifest:
        orig = Path(entry["origem"])
        dest = Path(entry["destino"])

        candidates = [
            (Path(f"{orig}.vdjstems"), Path(f"{dest}.vdjstems")),
            (orig.with_suffix(".vdjstems"), dest.with_suffix(".vdjstems")),
        ]

        for src_stem, dst_stem in candidates:
            if not src_stem.exists():
                continue
            try:
                dst_stem.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src_stem), str(dst_stem))
                stems_log.append({"origem": str(src_stem), "destino": str(dst_stem)})
                migrated += 1
            except Exception as exc:
                errors += 1
                print(f"[ERRO STEM] {src_stem} -> {dst_stem}: {exc}")

    if stems_log:
        STEMS_ROLLBACK_PATH.write_text(
            json.dumps(stems_log, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return migrated, errors


def update_vdj_databases(manifest: list[dict]) -> list[dict]:
    path_map = {}
    for entry in manifest:
        key = os.path.normcase(os.path.normpath(entry["origem"]))
        path_map[key] = entry["destino"]

    xml_files = []
    for base in VDJ_XML_DIRS:
        if not base.exists():
            continue
        direct = base / "database.xml"
        if direct.exists():
            xml_files.append(direct)

    results = []
    for xml_path in xml_files:
        bak_path = Path(f"{xml_path}.bak")
        if not bak_path.exists():
            shutil.copy2(xml_path, bak_path)

        raw_bytes = xml_path.read_bytes()
        encoding = "utf-8-sig" if raw_bytes.startswith(b"\xef\xbb\xbf") else "utf-8"
        try:
            text = raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            encoding = "cp1252"
            text = raw_bytes.decode(encoding, errors="replace")

        is_d_drive = str(xml_path).upper().startswith("D:\\")
        updated_count = 0

        def repl(match: re.Match) -> str:
            nonlocal updated_count
            raw_val = match.group(1)
            unesc = html.unescape(raw_val)

            norm_full = os.path.normcase(os.path.normpath(unesc))
            if norm_full in path_map:
                new_val = path_map[norm_full]
                updated_count += 1
                return f'FilePath="{xml_escape(new_val, {chr(34): "&quot;"})}"'

            # VirtualDJ em D:\VirtualDJ\database.xml pode usar caminhos relativos sem letra (ex: \Musicas 2.0\...)
            if is_d_drive and unesc.startswith("\\"):
                norm_d = os.path.normcase(os.path.normpath("D:" + unesc))
                if norm_d in path_map:
                    new_full = path_map[norm_d]
                    new_rel = new_full[2:] if len(new_full) >= 2 and new_full[1] == ":" else new_full
                    updated_count += 1
                    return f'FilePath="{xml_escape(new_rel, {chr(34): "&quot;"})}"'

            return match.group(0)

        new_text = FILEPATH_ATTR_RE.sub(repl, text)
        if updated_count > 0:
            xml_path.write_text(new_text, encoding=encoding)

        results.append(
            {
                "xml": str(xml_path),
                "backup": str(bak_path),
                "atualizados": updated_count,
            }
        )
    return results


def main():
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Manifesto não encontrado: {MANIFEST_PATH}")

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    stems_found = find_vdjstems(SCAN_ROOTS)
    migrated, stem_errors = migrate_stems(manifest)
    xml_results = update_vdj_databases(manifest)

    print("======================================================================")
    print("RESUMO — MIGRAÇÃO VDJ STEMS & DATABASE.XML")
    print("======================================================================")
    print(f".vdjstems encontrados na varredura: {len(stems_found)}")
    print(f".vdjstems migrados/renomeados:      {migrated} (erros: {stem_errors})")

    if not xml_results:
        print("database.xml: nenhum arquivo encontrado em D:\\VirtualDJ\\ ou AppData\\Local\\VirtualDJ\\")
    else:
        print("database.xml:")
        for r in xml_results:
            print(f"  - {r['xml']} | backup: {r['backup']} | FilePath atualizados: {r['atualizados']}")


if __name__ == "__main__":
    main()
