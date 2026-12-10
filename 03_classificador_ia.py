import argparse
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field

from database import DB_PATH, get_connection

load_dotenv(Path(__file__).resolve().parent / ".env")

GENERIC_UNIDENTIFIED_RE = re.compile(
    r"^(?:(?:AUD|AUDIO|PTT|REC|Track|Faixa)(?:\s*[-_]?\s*(?:\d+|WA\d+))+(?:\s*\(\d+\))?$|WhatsAp.*$)",
    re.IGNORECASE,
)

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
    justificativa_ia: str


class LoteClassificacao(BaseModel):
    faixas: list[ClassificacaoFaixa]


SYSTEM_PROMPT = """Você é um DJ brasileiro especialista em organização de acervo musical (Virtual DJ).
Classifique cada faixa recebida usando EXCLUSIVAMENTE as categorias abaixo:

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
- 05_150_BPM (Funk carioca acelerado/ritmado ~145-155 BPM, Baile da Gaiola, Kevin o Chris, Rennan da Penha, FP do Trem Bala, Gabriel do Borel, MC Lucy, ou vindo da pasta 150 BPM)
- 06_Brega_Funk (Brega funk e vertentes nordestinas: Anderson Neiff, Shevchenko e Elloco, Dadá Boladão, MC Loma, remixes brega funk)
- 07_Sets_e_Medleys (Sets longos de DJs e medleys completos com duração > 360 segundos)

REGRAS ESTRITAS:
1. Faixas de funk com `duracao_segundos > 360` DEVEM ir para `07_Sets_e_Medleys`.
2. Para qualquer ritmo diferente de `01_Funk`, `subpasta_funk` DEVE ser `null`.
3. Retorne `confianca_ia` de 0 a 100. Se houver dúvida real ou artista desconhecido sem pista clara, atribua nota `< 85`.
4. REGRA DE CAUTELA OBRIGATÓRIA: Se o título da faixa for vago/genérico (ex: apenas 1 ou 2 palavras sem nome de MC/artista em `nome_limpo` nem em `tag_artista`) E vier de uma pasta genérica (`Nova pasta`, `Baixadas`, `Encher linguiça`, `Musicas role`, `Sitio Da Melhora`), atribua obrigatoriamente `confianca_ia < 85` (ex: 50 a 75) para enviar à revisão manual em vez de chutar.
5. Retorne exatamente um item por `id` enviado, com `justificativa_ia` curta (máximo 1 frase em português).
"""


def call_gemini(batch_payload: list[dict], api_key: str) -> list[dict]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    user_prompt = (
        "Classifique o lote de faixas abaixo e retorne o JSON no schema solicitado:\n"
        + json.dumps(batch_payload, ensure_ascii=False)
    )

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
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


def call_groq(batch_payload: list[dict], api_key: str) -> list[dict]:
    from groq import Groq

    client = Groq(api_key=api_key)
    user_prompt = (
        'Retorne um objeto JSON com a chave "faixas" contendo a lista de objetos '
        '{"id", "ritmo_sugerido", "subpasta_funk", "confianca_ia", "justificativa_ia"}.\n'
        + json.dumps(batch_payload, ensure_ascii=False)
    )

    completion = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        response_format={"type": "json_object"},
        temperature=0.1,
    )
    raw = completion.choices[0].message.content
    parsed = LoteClassificacao.model_validate_json(raw)
    return [item.model_dump() for item in parsed.faixas]


def classify_batch_with_retry(
    batch_payload: list[dict], provider: str, api_key: str, max_retries: int = 10
) -> list[dict]:
    delays = [5, 10, 15, 25, 35, 45, 60, 60, 60, 60]
    for attempt in range(max_retries):
        try:
            if provider == "gemini":
                return call_gemini(batch_payload, api_key)
            return call_groq(batch_payload, api_key)
        except Exception as exc:
            if attempt == max_retries - 1:
                raise
            wait = delays[min(attempt, len(delays) - 1)]
            print(f"  [Retry {attempt + 1}/{max_retries}] Erro na API ({exc}). Aguardando {wait}s...")
            time.sleep(wait)
    return []


def select_provider(requested: str) -> tuple[str, str]:
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if requested == "gemini":
        if not gemini_key:
            raise RuntimeError("GEMINI_API_KEY não encontrada no ambiente ou arquivo .env.")
        return "gemini", gemini_key
    if requested == "groq":
        if not groq_key:
            raise RuntimeError("GROQ_API_KEY não encontrada no ambiente ou arquivo .env.")
        return "groq", groq_key

    if gemini_key:
        return "gemini", gemini_key
    if groq_key:
        return "groq", groq_key
    raise RuntimeError(
        "Nenhuma chave de API encontrada. Defina GEMINI_API_KEY ou GROQ_API_KEY no arquivo .env ou variáveis de ambiente."
    )


def main():
    parser = argparse.ArgumentParser(description="Classificador IA em lote (Etapa 3)")
    parser.add_argument("--limit", type=int, default=None, help="Limita a N faixas aleatórias (modo teste)")
    parser.add_argument("--batch-size", type=int, default=50, help="Tamanho do lote por requisição")
    parser.add_argument(
        "--provider", choices=("auto", "gemini", "groq"), default="auto", help="Provedor LLM"
    )
    args = parser.parse_args()

    provider, api_key = select_provider(args.provider)
    print(f"Provedor selecionado: {provider.upper()}")

    conn = get_connection(DB_PATH)
    cur = conn.cursor()

    if args.limit:
        rows = cur.execute(
            """
            SELECT id, nome_limpo, pasta_pai_origem, duracao_segundos, bpm,
                   tag_artista, tag_titulo
            FROM faixas
            WHERE status = 'ESCANEADO' AND is_duplicata = 0 AND is_producao_sample = 0
            ORDER BY RANDOM()
            LIMIT ?
            """,
            (args.limit,),
        ).fetchall()
    else:
        rows = cur.execute(
            """
            SELECT id, nome_limpo, pasta_pai_origem, duracao_segundos, bpm,
                   tag_artista, tag_titulo
            FROM faixas
            WHERE status = 'ESCANEADO' AND is_duplicata = 0 AND is_producao_sample = 0
            ORDER BY id ASC
            """
        ).fetchall()

    selected = [dict(r) for r in rows]
    if not selected:
        print("Nenhuma faixa elegível (status='ESCANEADO', comercial, não duplicata) encontrada.")
        conn.close()
        return

    processed_ids = [t["id"] for t in selected]
    generic_tracks = []
    api_tracks = []

    for t in selected:
        if GENERIC_UNIDENTIFIED_RE.match((t["nome_limpo"] or "").strip()):
            generic_tracks.append(t)
        else:
            api_tracks.append(t)

    if generic_tracks:
        for t in generic_tracks:
            cur.execute(
                """
                UPDATE faixas
                SET confianca_ia = 0,
                    justificativa_ia = 'Nome genérico sem identificação (economia de API)',
                    status = 'REVISAO_MANUAL'
                WHERE id = ?
                """,
                (t["id"],),
            )
        conn.commit()
        print(f"Faixas genéricas enviadas direto para REVISAO_MANUAL (sem API): {len(generic_tracks)}")

    tracks_by_id = {t["id"]: t for t in api_tracks}
    total_batches = (len(api_tracks) + args.batch_size - 1) // args.batch_size

    for b_idx in range(total_batches):
        chunk = api_tracks[b_idx * args.batch_size : (b_idx + 1) * args.batch_size]
        payload = [
            {
                "id": t["id"],
                "nome_limpo": t["nome_limpo"],
                "pasta_pai_origem": t["pasta_pai_origem"],
                "duracao_segundos": t["duracao_segundos"],
                "bpm": t["bpm"],
                "tag_artista": t["tag_artista"],
                "tag_titulo": t["tag_titulo"],
            }
            for t in chunk
        ]
        print(f"Processando lote {b_idx + 1}/{total_batches} ({len(chunk)} faixas)...")
        results = classify_batch_with_retry(payload, provider, api_key)

        for item in results:
            tid = item["id"]
            if tid not in tracks_by_id:
                continue
            track = tracks_by_id[tid]
            ritmo = item["ritmo_sugerido"]
            subpasta = item["subpasta_funk"]
            confianca = int(item["confianca_ia"])
            justificativa = (item["justificativa_ia"] or "").strip()

            if ritmo == "01_Funk":
                if (track["duracao_segundos"] or 0) > 360:
                    subpasta = "07_Sets_e_Medleys"
                elif subpasta not in SUBPASTAS_FUNK:
                    subpasta = None
                    confianca = min(confianca, 70)
            else:
                subpasta = None

            status = "APROVADO" if confianca >= 85 else "REVISAO_MANUAL"
            cur.execute(
                """
                UPDATE faixas
                SET ritmo_sugerido = ?,
                    subpasta_funk = ?,
                    confianca_ia = ?,
                    justificativa_ia = ?,
                    status = ?
                WHERE id = ?
                """,
                (ritmo, subpasta, confianca, justificativa, status, tid),
            )

        conn.commit()

    # Relatório das faixas processadas nesta execução
    placeholders = ",".join("?" for _ in processed_ids)
    final_rows = cur.execute(
        f"""
        SELECT id, nome_limpo, pasta_pai_origem, ritmo_sugerido, subpasta_funk,
               confianca_ia, status
        FROM faixas
        WHERE id IN ({placeholders})
        """,
        processed_ids,
    ).fetchall()
    conn.close()

    ritmo_counts = Counter()
    funk_sub_counts = Counter()
    status_counts = Counter()

    for r in final_rows:
        status_counts[r["status"]] += 1
        ritmo_counts[r["ritmo_sugerido"] or "(Sem ritmo / Genérico)"] += 1
        if r["ritmo_sugerido"] == "01_Funk":
            funk_sub_counts[r["subpasta_funk"] or "(Sem subpasta)"] += 1

    print("\n======================================================================")
    print(f"RELATÓRIO — CLASSIFICAÇÃO IA ({len(final_rows)} FAIXAS)")
    print("======================================================================")
    print(f"APROVADO (>= 85%):       {status_counts.get('APROVADO', 0)}")
    print(f"REVISAO_MANUAL (< 85%):  {status_counts.get('REVISAO_MANUAL', 0)}")

    print("\nDistribuição por ritmo_sugerido:")
    for ritmo, cnt in ritmo_counts.most_common():
        print(f"  {ritmo}: {cnt}")

    if funk_sub_counts:
        print("\nDistribuição por subpasta_funk (dentro de 01_Funk):")
        for sub, cnt in funk_sub_counts.most_common():
            print(f"  {sub}: {cnt}")

    # 15 exemplos variados (tentando diversificar por ritmo)
    seen_ritmos = set()
    varied = []
    remaining = []
    for r in final_rows:
        key = (r["ritmo_sugerido"], r["subpasta_funk"])
        if key not in seen_ritmos and len(varied) < 15:
            seen_ritmos.add(key)
            varied.append(r)
        else:
            remaining.append(r)
    for r in remaining:
        if len(varied) >= 15:
            break
        varied.append(r)

    print("\n15 exemplos variados:")
    for idx, r in enumerate(varied, 1):
        sub_txt = r["subpasta_funk"] if r["subpasta_funk"] else "-"
        print(
            f"  {idx:2d}. {r['nome_limpo']} | {r['pasta_pai_origem']} -> "
            f"{r['ritmo_sugerido']} / {sub_txt} ({r['confianca_ia']}%)"
        )


if __name__ == "__main__":
    main()
