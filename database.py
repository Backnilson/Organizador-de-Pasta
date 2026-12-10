import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / "acervo_dembass.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS faixas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caminho_origem TEXT UNIQUE NOT NULL,
    pasta_pai_origem TEXT,
    nome_arquivo_original TEXT,
    nome_limpo TEXT,
    extensao TEXT,
    tamanho_bytes INTEGER,
    hash_sha256 TEXT,
    duracao_segundos REAL,
    bitrate_kbps INTEGER,
    bpm REAL NULL,
    tag_artista TEXT,
    tag_titulo TEXT,
    tag_genero_original TEXT,
    tags_herdadas TEXT DEFAULT '',
    is_producao_sample BOOLEAN DEFAULT 0,
    is_duplicata BOOLEAN DEFAULT 0,
    duplicata_de_id INTEGER NULL,
    motivo_duplicata TEXT NULL,
    ritmo_sugerido TEXT NULL,
    subpasta_funk TEXT NULL,
    confianca_ia INTEGER DEFAULT 0,
    justificativa_ia TEXT NULL,
    status TEXT DEFAULT 'ESCANEADO',
    caminho_destino TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_faixas_hash ON faixas(hash_sha256);
CREATE INDEX IF NOT EXISTS idx_faixas_status ON faixas(status);
CREATE INDEX IF NOT EXISTS idx_faixas_duplicata ON faixas(is_duplicata);
CREATE INDEX IF NOT EXISTS idx_faixas_producao ON faixas(is_producao_sample);
"""


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path = DB_PATH) -> Path:
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    return db_path


if __name__ == "__main__":
    path = init_db()
    print(f"Banco SQLite inicializado em: {path}")
