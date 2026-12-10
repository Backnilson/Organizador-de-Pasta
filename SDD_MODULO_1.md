# SDD — Sistema de Gestão Musical DJ Dembass (Módulo 1: Faxineiro & Classificador)

## 1. Visão Geral e Objetivo
Construir um pipeline local em Python para inventariar, limpar nomes, extrair hashtags de contexto das pastas antigas, deduplicar por qualidade de áudio, classificar por ritmo/vertente via IA em lote e reorganizar de forma segura e reversível todo o acervo de áudio localizado em `D:\` (~5.143 arquivos, ~24.9 GB), preparando uma base limpa (pastas + tags ID3 + SQLite) para um futuro aplicativo mobile integrado ao Virtual DJ.

## 2. Regras Invioláveis de Segurança (Blindagem de Acervo)
1. **PROIBIDO DELETAR ARQUIVOS:** Nenhuma rotina pode usar `os.remove`, `os.unlink` ou `shutil.rmtree` em arquivos de mídia. Duplicatas devem ser movidas exclusivamente para `D:\Biblioteca_Organizada\_QUARENTENA_DUPLICATAS`.
2. **EXECUÇÃO EM FASES DESACOPLADAS:** Nenhuma movimentação física ocorre durante a leitura ou classificação. Tudo é gravado primeiro no banco `acervo_dembass.db` (SQLite) e só aplicado fisicamente na Etapa 5 após aprovação explícita.
3. **PRESERVAÇÃO DE ORIGINAIS:** Até a execução da Etapa 5, a estrutura original de `D:\` permanece intacta. A organização final será criada em `D:\Biblioteca_Organizada\`.
4. **ROLLBACK OBRIGATÓRIO:** A Etapa 5 deve gerar `rollback_manifest.json` registrando `caminho_origem` e `caminho_destino` de cada arquivo movido, acompanhado de um script `rollback.py` capaz de desfazer toda a operação.
5. **PROTEÇÃO DE PRODUÇÃO E SAMPLES:** Arquivos oriundos de `D:\Produção`, `D:\Backup Virtual Dj[]`, `D:\Musicas 2.0\Sample`, pastas chamadas `Minhas` ou que contenham no nome/tag termos como `Dj Dembass`, `Dj Dembas`, `ACAPELLA`, `KITDEPONTOS`, `SAMPLE`, `PONTO -`, `REC-20` devem ser marcados como `00_Producao_e_Samples` e **ignorados** pela IA de classificação comercial.

---

## 3. Stack Tecnológica
- **Linguagem:** Python 3.11+
- **Banco de Dados:** SQLite (`acervo_dembass.db` via `sqlite3`)
- **Metadados & Áudio:** `mutagen` (leitura de duração, bitrate, BPM e tags ID3 + gravação de tags finais)
- **Deduplicação Fuzzy:** `rapidfuzz` + `hashlib` (SHA-256)
- **Identificação de Áudio Sem Nome (WhatsApp):** `shazamio` (assíncrono, com controle de rate-limit)
- **Classificação Inteligente em Lote:** SDK oficial `google-genai` (modelo `gemini-2.5-flash` com Structured Outputs / JSON Schema) ou `groq` (`llama-3.3-70b-versatile`) via variável de ambiente `GEMINI_API_KEY` / `GROQ_API_KEY`
- **Interface Gráfica de Triagem:** `flet` (Desktop App leve com player de áudio embutido e atalhos de teclado)

---

## 4. Taxonomia Alvo (`D:\Biblioteca_Organizada\`)
Estrutura rasa por ritmo/idioma para reprodução aleatória consistente, com subdivisão por vertente **exclusivamente** dentro de `01_Funk/`:

- `00_Producao_e_Samples/` *(Beats próprios, acapellas, pontos, FL Studio, sampler VDJ)*
- `01_Funk/`
  - `01_Reliquia_e_Antigas/` *(Anos 90/2000 até ~2017: Tigrão, Furacão 2000, Claudinho & Buchecha, Bonde do Canguru, Mc Luan, Catra)*
  - `02_Consciente_e_Melodico/` *(Funk SP/RJ cantado/letra: Hariel, Kevin, Paulin da Capital, Ryan SP, IG, PH, Paiva, Daleste)*
  - `03_Mandelao_Automotivo_Rave/` *(Fluxo, batidão pesado, bruxaria, automotivo, mandrake, beat forte, MTG pesada, rave funk)*
  - `04_Famosinhas_TikTok_Baile/` *(Funk dançante/comercial, hits de festa e TikTok: Pedro Sampaio, Livinho, Anitta, Lucas Beat, trends)*
  - `05_150_BPM/` *(Funk carioca acelerado 150 BPM, Baile da Gaiola, ritmado RJ: Kevin o Chris, Rennan da Penha, FP do Trem Bala, Gabriel do Borel, MC Lucy)*
  - `06_Brega_Funk/` *(Brega funk e vertentes nordestinas: Anderson Neiff, Shevchenko e Elloco, Dadá Boladão, MC Loma, remixes brega funk)*
  - `07_Sets_e_Medleys/` *(Sets longos de DJs e medleys completos com duração > 360 segundos)*
- `02_Black_e_RnB/` *(R&B, Soul, Hip-Hop comercial/romântico gringo e Black lento: Usher, Chris Brown, Ne-Yo, Akon, Rihanna R&B, Alicia Keys, Ja Rule)*
- `03_HipHop_Internacional/` *(Rap e Trap gringo/internacional: 2Pac, Eminem, 50 Cent, 2 Chainz, Travis Scott, Future, Meek Mill, Wiz Khalifa, Snoop Dogg)*
- `04_Rap_Nacional/` *(Rap brasileiro raiz e contemporâneo: Racionais MC's, Hungria, Tribo da Periferia, Sabotage, Edi Rock, Trilha Sonora do Gueto)*
- `05_Trap_Nacional/` *(Trap brasileiro: Matuê, Teto, Wiu, Veigh, L7NNON, Chefin, Tz da Coronel, Oruam, Orochi, Kayblack)*
- `06_Pop/` *(Pop internacional e Dance Pop: Bruno Mars, Katy Perry, Lady Gaga, Britney Spears, Miley Cyrus, Coldplay, Ariana Grande)*
- `07_Sertanejo/` *(Sertanejo universitário, modão e sofrência: Jorge & Mateus, Marília Mendonça, Henrique & Juliano, Zé Neto & Cristiano)*
- `08_Forro_e_Pisadinha/` *(Piseiro, forró eletrônico/universitário e xote: João Gomes, Zé Vaqueiro, Barões da Pisadinha, Tarcísio, Mari Fernandez, Falamansa)*
- `09_Pagode/` *(Pagode 90, romântico e atual: Péricles, Menos é Mais, Turma do Pagode, Sorriso Maroto, Pixote, Ferrugem)*
- `10_Samba/` *(Samba raiz, partido alto e rodas de samba: Zeca Pagodinho, Fundo de Quintal, Beth Carvalho, Alcione, Revelação)*
- `11_Axe/` *(Axé music, swingueira e clássicos de carnaval: É o Tchan, Asa de Águia, Ivete Sangalo, Chiclete com Banana, Banda Eva)*
- `12_Eletronica/` *(Psytrance, EDM, House, Tech House e remixes eletrônicos: Armin van Buuren, Vini Vici, Calvin Harris, Martin Garrix)*
- `13_MPB_Rock_e_Reggae/` *(Rock BR/gringo, MPB e Reggae: O Rappa, Charlie Brown Jr, Natiruts, Chimarruts, Skank, Titãs, Linkin Park)*
- `_TRIAGEM/` *(Arquivos com confiança da IA < 85% ou áudios sem identificação)*
- `_QUARENTENA_DUPLICATAS/` *(Cópias duplicadas de menor qualidade/bitrate)*

---

## 5. Extração Automática de Hashtags das Pastas Antigas
Antes de mover os arquivos, o scanner deve analisar os segmentos do caminho original (`caminho_origem`) para extrair tags de gosto pessoal e momento de pista, salvando-as na coluna `tags_herdadas` (ex: `#Boa,#PraElas`) e gravando nas tags ID3 do arquivo final:

- **Regras de Mapeamento (Case-Insensitive):**
  - Segmento contém `boas fortes` ou `forte` -> adicionar `#Forte`, `#Boa`
  - Segmento contém `boa`, `boas`, `melhores`, `melhora`, `daora` ou `top` -> adicionar `#Boa`
  - Segmento contém `mais ou menos` -> adicionar `#MaisOuMenos`
  - Segmento contém `inicio` -> adicionar `#Inicio`
  - Segmento contém `virada` -> adicionar `#Virada`
  - Segmento contém `pra elas` -> adicionar `#PraElas`
  - Segmento contém `muito lenta` ou `lenta` -> adicionar `#Lenta`
  - Segmento contém `tiktok`, `famosinha`, `famosinhas`, `conhecidas` ou `conhecidos` -> adicionar `#Hit`
  - Segmento contém `mãe` ou `mae` -> adicionar `#Mae`
  - Segmento contém `nilton` -> adicionar `#Nilton`
  - Segmento contém `danilo` -> adicionar `#Danilo`
  - Segmento contém `aline` -> adicionar `#Aline`
- **Exclusões Obrigatórias (NÃO gerar hashtag):**
  - Ignorar completamente pastas de eventos temporários ou genéricas: `Aniversario`, `Aniversario 07`, `Aniversario lais`, `Baixadas`, `Nova pasta`, `Encher linguiça`, `Musicas role`, `Sitio Da Melhora`, `Musicas 2.0`, `2026 - Dj Dembass`.
- **União na Deduplicação:** Quando uma música duplicada for descartada para quarentena, suas `tags_herdadas` devem ser mescladas (união sem duplicatas) com as `tags_herdadas` da faixa vencedora para não perder nenhuma marcação.

---

## 6. Modelo de Dados (`acervo_dembass.db`)

Tabela `faixas`:
- `id` (INTEGER PK AUTOINCREMENT)
- `caminho_origem` (TEXT UNIQUE NOT NULL)
- `pasta_pai_origem` (TEXT)
- `nome_arquivo_original` (TEXT)
- `nome_limpo` (TEXT)
- `extensao` (TEXT)
- `tamanho_bytes` (INTEGER)
- `hash_sha256` (TEXT)
- `duracao_segundos` (REAL)
- `bitrate_kbps` (INTEGER)
- `bpm` (REAL NULL)
- `tag_artista` (TEXT)
- `tag_titulo` (TEXT)
- `tag_genero_original` (TEXT)
- `tags_herdadas` (TEXT DEFAULT '')
- `is_producao_sample` (BOOLEAN DEFAULT 0)
- `is_duplicata` (BOOLEAN DEFAULT 0)
- `duplicata_de_id` (INTEGER NULL)
- `motivo_duplicata` (TEXT NULL)
- `ritmo_sugerido` (TEXT NULL)
- `subpasta_funk` (TEXT NULL)
- `confianca_ia` (INTEGER DEFAULT 0)
- `justificativa_ia` (TEXT NULL)
- `status` (TEXT DEFAULT 'ESCANEADO') -- Valores: `ESCANEADO`, `DUPLICATA`, `CLASSIFICADO`, `REVISAO_MANUAL`, `APROVADO`, `MOVIDO`
- `caminho_destino` (TEXT NULL)

---

## 7. Especificação dos Scripts do Pipeline

### Etapa 1: `01_scan_inventario.py`
1. Percorre `D:\` recursivamente ignorando `$RECYCLE.BIN`, `System Volume Information` e `D:\Biblioteca_Organizada`.
2. Filtra extensões: `.mp3`, `.wav`, `.flac`, `.m4a`, `.aac`, `.ogg`, `.wma`.
3. Extrai metadados técnicos via `mutagen` (duração em segundos, bitrate em kbps, tag `TBPM`/BPM se existir, `artist`, `title`, `genre`).
4. Gera `nome_limpo` aplicando regex para remover sufixos de download sem destruir informações de remix/DJ:
   - Remover: `_spotdown\.org(\s*\(\d+\))?`, `\(SPOTISAVER\)`, `y2meta\.com\s*-\s*`, `\(via Skyload\)(\.audio)?`, `_(128|160|192|256|320)k`, `\((MP3_)?(128|160|320)(K|\s*kbps)\)(_\d+)?`, `-\s*(128|160|320)K\s*MP3`, `\[(Official|Clipe|Letra|Audio|Video).*?\]`, `\((Clipe Oficial|CLIPE OFICIAL|Letra Oficial|Audio Oficial|Official Video|Official Audio|Official Music Video|youtube|KondZilla|GR6 Explode)\)`.
   - Normalizar underscores soltos e espaços múltiplos.
5. Extrai `tags_herdadas` conforme Seção 5 e aplica a regra de `is_producao_sample = 1` conforme Seção 2.5.
6. Calcula `hash_sha256` e insere no SQLite (`INSERT OR IGNORE`).

### Etapa 2: `02_dedup_e_shazam.py`
1. **Deduplicação Exata (Hash):** Agrupa faixas por `hash_sha256`. Mantém ativa a faixa com o caminho mais limpo/curto, mescla `tags_herdadas` de todas as cópias no registro vencedor e marca as demais como `is_duplicata = 1`, `status = 'DUPLICATA'`.
2. **Deduplicação Inteligente (Fuzzy + Duração):** Compara faixas não duplicadas cuja `duracao_segundos` difira em no máximo `2.5s` e cujo `rapidfuzz.fuzz.token_sort_ratio(nome_limpo_A, nome_limpo_B) >= 92`.
   - **Critério de Vitória:** Maior `bitrate_kbps` vence. Em caso de empate, `.wav`/`.m4a` vence `.mp3`; persistindo empate, vence o nome mais limpo.
   - As perdedoras transferem suas `tags_herdadas` para o vencedor e recebem `is_duplicata = 1`, `duplicata_de_id = vencedor.id`, `status = 'DUPLICATA'`.
3. **Resgate de Áudios Sem Nome (`shazamio`):**
   - Seleciona faixas com `is_duplicata = 0` e `is_producao_sample = 0` cujo `nome_limpo` bata com padrão genérico (`^(AUD|AUDIO|PTT|REC|WhatsAp|Track|Faixa)\s*[-_]?\d*`).
   - Consulta `Shazam().recognize()` com intervalo de `1.5s` entre requisições. Se identificar, atualiza `tag_artista`, `tag_titulo` e `nome_limpo`.

### Etapa 3: `03_classificador_ia.py`
1. Busca no SQLite faixas com `status = 'ESCANEADO'`, `is_duplicata = 0` e `is_producao_sample = 0`.
2. Agrupa em **lotes de 50 faixas** por requisição (checkpoint salvo no SQLite a cada lote concluído).
3. Envia para a API de LLM (`gemini-2.5-flash` com `response_schema` JSON obrigatório) contendo: `id`, `nome_limpo`, `pasta_pai_origem`, `duracao_segundos`, `bpm`, `tag_artista`, `tag_titulo`.
4. **Regras Estritas de Prompt do Classificador:**
   - Usar exclusivamente as categorias da Seção 4.
   - Se `ritmo_sugerido == "01_Funk"`, preencher obrigatoriamente `subpasta_funk` (`01_Reliquia_e_Antigas`, `02_Consciente_e_Melodico`, `03_Mandelao_Automotivo_Rave`, `04_Famosinhas_TikTok_Baile`, `05_150_BPM`, `06_Brega_Funk` ou `07_Sets_e_Medleys`). Faixas de funk com `duracao_segundos > 360` vão para `07_Sets_e_Medleys`.
   - Dar atenção especial a `05_150_BPM` para funks cariocas acelerados/ritmados (~145–155 BPM, Baile da Gaiola, Kevin o Chris, Rennan da Penha, FP do Trem Bala, Gabriel do Borel, MC Lucy, ou vindos da pasta `150 BPM`).
   - Para os demais ritmos, `subpasta_funk = null`.
   - **Separação Rap/Trap/Black:**
     - `02_Black_e_RnB`: R&B, Soul, Hip-Hop comercial/romântico gringo (Usher, Ne-Yo, Chris Brown, Akon, Rihanna R&B, Alicia Keys).
     - `03_HipHop_Internacional`: Todo Rap e Trap **gringo/internacional** (2Pac, Eminem, 50 Cent, 2 Chainz, Travis Scott, Future, Meek Mill, Wiz Khalifa).
     - `04_Rap_Nacional`: Rap **brasileiro** (Racionais MC's, Hungria, Tribo da Periferia, Sabotage, Edi Rock, Trilha Sonora do Gueto).
     - `05_Trap_Nacional`: Trap **brasileiro** (Matuê, Teto, Wiu, Veigh, L7NNON, Chefin, Tz da Coronel, Oruam, Orochi).
   - **Separação Brasileira:** Distinguir claramente `08_Forro_e_Pisadinha` (João Gomes, Zé Vaqueiro, Barões da Pisadinha, Wesley Safadão, Falamansa), `09_Pagode` (Péricles, Menos é Mais, Sorriso Maroto), `10_Samba` (Zeca Pagodinho, Fundo de Quintal, Alcione) e `11_Axe` (É o Tchan, Asa de Águia, Ivete Sangalo).
   - **Regra de Confiança:** Retornar `confianca_ia` (0 a 100). Se houver dúvida real ou artista desconhecido sem pista clara, atribuir nota `< 85`.
5. Atualiza o banco: `confianca_ia >= 85` -> `status = 'APROVADO'`; `confianca_ia < 85` -> `status = 'REVISAO_MANUAL'`.

### Etapa 4: `04_triagem_ui.py` (App Desktop Flet)
1. Interface local em Python (`flet`) conectada ao `acervo_dembass.db`.
2. Painel superior com contadores em tempo real: Total, Aprovadas, Revisão Manual, Duplicatas, Produção/Samples.
3. Aba **Triagem Rápida (`REVISAO_MANUAL`)**:
   - Exibe `nome_limpo`, `pasta_pai_origem`, `tags_herdadas`, sugestão da IA e `justificativa_ia`.
   - Player de áudio embutido (`ft.Audio`) com botão para pular direto para **35% da música** (onde entra a batida/refrão).
   - Botões rápidos e atalhos de teclado para atribuir o ritmo/vertente com 1 toque, mudando `status` para `'APROVADO'` e avançando automaticamente para a próxima faixa.
4. Aba **Auditoria de Duplicatas**: Permite visualizar pares duplicados lado a lado (bitrate e caminho) e inverter o vencedor se necessário.

### Etapa 5: `05_aplicar_organizacao.py`
1. Exige confirmação explícita no terminal (`DIGITE "EXECUTAR" PARA MOVER OS ARQUIVOS`).
2. Cria a árvore `D:\Biblioteca_Organizada\...`.
3. Para cada faixa:
   - Se `is_duplicata == 1`: move para `_QUARENTENA_DUPLICATAS/` preservando prefixo de ID para evitar colisão.
   - Se `status == 'REVISAO_MANUAL'`: move para `_TRIAGEM/`.
   - Se `status == 'APROVADO'` ou `is_producao_sample == 1`: move para a pasta de destino correspondente usando `nome_limpo + extensao` (tratando colisões de nome com sufixo ` (2)` se forem músicas diferentes).
4. **Enriquecimento ID3 (`mutagen`):** Grava nas tags ID3 dos `.mp3` o gênero limpo (`TCON`) e um comentário técnico (`COMM`: `DJDembass_Ritmo=...;Vertente=...;Tags=#Boa,#PraElas`) para consumo direto pelo Virtual DJ e pelo futuro app mobile.
5. Gera `rollback_manifest.json` e acompanha script `rollback.py`.

---

## 8. Ordem de Execução para o Agente
Construa e valide **um arquivo por vez**, aguardando minha autorização antes de avançar para o próximo:
1. Criar `requirements.txt` e `database.py` (schema SQLite).
2. Criar `01_scan_inventario.py` e rodar no `D:\` exibindo relatório resumo.
3. Criar `02_dedup_e_shazam.py` e rodar exibindo quantas duplicatas e áudios de WhatsApp foram resolvidos.
4. Criar `03_classificador_ia.py` e rodar primeiro em modo teste (`--limit 100`) para validarmos a precisão antes de rodar no restante.
5. Criar `04_triagem_ui.py` (interface Flet).
6. Criar `05_aplicar_organizacao.py` + `rollback.py`.