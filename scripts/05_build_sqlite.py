"""
Monta o banco SQLite final a partir dos CSVs em data/staging/ (gerados por
01-04) + glossario/dim_variavel_glossario.csv.

Modelo (ver README.md para detalhes):
  dim_municipio, dim_territorio, dim_prestador, dim_variavel
  fato_valor_municipio   (SINISA: base_municipal / locais_regionais; SNIS: snis_desagregado)
  fato_valor_prestador   (SINISA: balanco patrimonial; SNIS: snis_agregado)
  fato_valor_territorio  (SINISA: uf_mr_br)
  fato_valor_unidade     (SINISA: UTAs/ETEs)

dim_variavel e' derivada das COMBINACOES REALMENTE OBSERVADAS de
(fonte, modulo, codigo_variavel) nos fatos, e depois enriquecida com
nome/descricao/bloco/unidade a partir do glossario (SINISA informacao),
dos cabecalhos de planilha (SINISA indicador) ou do CSV legado (SNIS) --
isso garante por construcao que toda FK de fato bate em dim_variavel.
"""
import csv
import sqlite3
import sys
from pathlib import Path

from config import DB_PATH, GLOSSARIO_DIR, STAGING_DIR

csv.field_size_limit(10_000_000)

BATCH = 50_000

# codigos curtos para colunas de baixa cardinalidade repetidas em milhoes de
# linhas (escopo/fonte) -- medido com dbstat: a versao com texto completo
# ("locais_regionais", "SNIS_LEGADO"...) gerava um indice de 393MB so' para
# escopo, maior que qualquer outro indice do banco. Os nomes completos
# continuam disponiveis via as views largas e este dicionario (tambem
# documentado no README).
FONTE_CODES = {"SINISA": "S", "SNIS_LEGADO": "L"}
ESCOPO_CODES = {
    "base_municipal": "BM",
    "locais_regionais": "LR",
    "uf_mr_br": "UF",
    "snis_desagregado": "SD",
    "snis_agregado": "SA",
}


def ler_dicts(path, chave_fn):
    d = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            d[chave_fn(row)] = row
    return d


def cria_schema(con):
    con.executescript(
        """
        PRAGMA encoding = 'UTF-8';

        CREATE TABLE dim_municipio (
            cod_ibge INTEGER PRIMARY KEY,
            nome TEXT NOT NULL,
            uf_sigla TEXT NOT NULL,
            uf_nome TEXT NOT NULL,
            regiao_sigla TEXT NOT NULL,
            regiao_nome TEXT NOT NULL,
            mesorregiao TEXT,
            microrregiao TEXT
        );

        CREATE TABLE dim_territorio (
            codigo_territorio TEXT PRIMARY KEY,
            sigla_territorio TEXT,
            tipo TEXT NOT NULL CHECK (tipo IN ('uf','macrorregiao','brasil'))
        );

        CREATE TABLE dim_prestador (
            id_prestador INTEGER PRIMARY KEY AUTOINCREMENT,
            prestador_key TEXT UNIQUE NOT NULL,
            nome TEXT,
            sigla TEXT,
            natureza_juridica TEXT
        );

        CREATE TABLE dim_variavel (
            fonte TEXT NOT NULL CHECK (fonte IN ('SINISA','SNIS_LEGADO')),
            modulo TEXT NOT NULL,
            codigo_variavel TEXT NOT NULL,
            nome TEXT,
            descricao TEXT,
            bloco TEXT,
            unidade TEXT,
            referencia_snis TEXT,
            tipo TEXT CHECK (tipo IN ('indicador','informacao')),
            documentado INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (fonte, modulo, codigo_variavel)
        );

        CREATE TABLE fato_valor_municipio (
            cod_ibge INTEGER NOT NULL,
            id_prestador INTEGER,
            ano INTEGER NOT NULL,
            modulo TEXT NOT NULL,
            codigo_variavel TEXT NOT NULL,
            fonte_variavel TEXT NOT NULL CHECK (fonte_variavel IN ('S','L')),
            escopo TEXT NOT NULL CHECK (escopo IN ('BM','LR','SD')),
            valor_num REAL,
            valor_texto TEXT,
            FOREIGN KEY (cod_ibge) REFERENCES dim_municipio(cod_ibge),
            FOREIGN KEY (id_prestador) REFERENCES dim_prestador(id_prestador)
        );

        CREATE TABLE fato_valor_prestador (
            id_prestador INTEGER NOT NULL,
            ano INTEGER NOT NULL,
            modulo TEXT NOT NULL,
            codigo_variavel TEXT NOT NULL,
            fonte_variavel TEXT NOT NULL CHECK (fonte_variavel IN ('S','L')),
            escopo TEXT NOT NULL CHECK (escopo IN ('LR','SA')),
            valor_num REAL,
            valor_texto TEXT,
            FOREIGN KEY (id_prestador) REFERENCES dim_prestador(id_prestador)
        );

        CREATE TABLE fato_valor_territorio (
            codigo_territorio TEXT NOT NULL,
            ano INTEGER NOT NULL,
            modulo TEXT NOT NULL,
            codigo_variavel TEXT NOT NULL,
            fonte_variavel TEXT NOT NULL DEFAULT 'S' CHECK (fonte_variavel IN ('S','L')),
            escopo TEXT NOT NULL CHECK (escopo IN ('UF')),
            valor_num REAL,
            valor_texto TEXT,
            FOREIGN KEY (codigo_territorio) REFERENCES dim_territorio(codigo_territorio)
        );

        CREATE TABLE dim_unidade (
            id_unidade TEXT PRIMARY KEY,
            cod_ibge INTEGER,
            tipo_unidade TEXT
        );

        CREATE TABLE fato_valor_unidade (
            id_unidade TEXT NOT NULL,
            ano INTEGER NOT NULL,
            modulo TEXT NOT NULL,
            codigo_variavel TEXT NOT NULL,
            fonte_variavel TEXT NOT NULL DEFAULT 'S' CHECK (fonte_variavel IN ('S','L')),
            escopo TEXT NOT NULL,
            valor_num REAL,
            valor_texto TEXT,
            FOREIGN KEY (id_unidade) REFERENCES dim_unidade(id_unidade)
        );
        """
    )


def carrega_dim_municipio(con):
    with open(STAGING_DIR / "dim_municipio.csv", encoding="utf-8", newline="") as f:
        rows = [
            (
                int(r["cod_ibge"]), r["nome"], r["uf_sigla"], r["uf_nome"],
                r["regiao_sigla"], r["regiao_nome"], r["mesorregiao"] or None, r["microrregiao"] or None,
            )
            for r in csv.DictReader(f)
        ]
    con.executemany("INSERT INTO dim_municipio VALUES (?,?,?,?,?,?,?,?)", rows)
    print(f"dim_municipio: {len(rows)} linhas")
    return {r[0] for r in rows}, {str(r[0])[:6]: r[0] for r in rows}


UFS_SIGLAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG",
    "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO",
}


def carrega_dim_territorio(con):
    codigos = {}
    path = STAGING_DIR / "fato_valor_territorio.csv"
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            codigos.setdefault(r["codigo_territorio"], r["sigla_territorio"])
    rows = []
    for codigo, sigla in codigos.items():
        if codigo == "Brasil":
            tipo = "brasil"
        elif sigla in UFS_SIGLAS:
            tipo = "uf"
        else:
            tipo = "macrorregiao"
        rows.append((codigo, sigla, tipo))
    con.executemany("INSERT INTO dim_territorio VALUES (?,?,?)", rows)
    print(f"dim_territorio: {len(rows)} linhas")


def carrega_dim_prestador(con):
    """Junta prestador_key de todas as fontes (SINISA + SNIS legado) numa
    unica dimensao, com id sintetico autoincrement."""
    chaves = {}  # prestador_key -> (nome, sigla, natureza)

    with open(STAGING_DIR / "dim_prestador.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            chaves[r["prestador_key"]] = (r["nome"], r["sigla"], r["natureza_juridica"])

    outros_arquivos_com_prestador_key = [
        "fato_valor_municipio.csv", "fato_valor_prestador.csv",
        "fato_valor_municipio_snis.csv", "fato_valor_prestador_snis.csv",
    ]
    for nome_arq in outros_arquivos_com_prestador_key:
        with open(STAGING_DIR / nome_arq, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                key = r.get("prestador_key", "")
                if key and key not in chaves:
                    nome, _, sigla = key.rpartition("|")
                    chaves[key] = (nome, sigla, "")

    chaves.pop("", None)
    rows = [(key, nome, sigla, nat) for key, (nome, sigla, nat) in chaves.items()]
    con.executemany("INSERT INTO dim_prestador (prestador_key, nome, sigla, natureza_juridica) VALUES (?,?,?,?)", rows)
    print(f"dim_prestador: {len(rows)} linhas")

    cur = con.execute("SELECT prestador_key, id_prestador FROM dim_prestador")
    return dict(cur.fetchall())


def coleta_combinacoes_variavel(paths_com_modulo_fonte):
    """Varre os CSVs de fato e devolve o set de (fonte, modulo, codigo)
    realmente observados -- e a partir disso que dim_variavel e' montada,
    entao toda FK bate por construcao."""
    combinacoes = set()
    for path, col_fonte, fonte_fixa in paths_com_modulo_fonte:
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for r in reader:
                fonte = r[col_fonte] if col_fonte else fonte_fixa
                combinacoes.add((fonte, r["modulo"], r["codigo_variavel"]))
    return combinacoes


def carrega_dim_variavel(con):
    glossario = ler_dicts(GLOSSARIO_DIR / "dim_variavel_glossario.csv", lambda r: (r["modulo"], r["codigo_variavel"]))
    planilhas = ler_dicts(STAGING_DIR / "dim_variavel_planilhas.csv", lambda r: (r["modulo"], r["codigo_variavel"]))
    legado = ler_dicts(STAGING_DIR / "dim_variavel_snis_legado.csv", lambda r: r["codigo_variavel"])

    combinacoes = coleta_combinacoes_variavel([
        (STAGING_DIR / "fato_valor_municipio.csv", "fonte_variavel", None),
        (STAGING_DIR / "fato_valor_prestador.csv", "fonte_variavel", None),
        (STAGING_DIR / "fato_valor_territorio.csv", None, "SINISA"),
        (STAGING_DIR / "fato_valor_unidade.csv", None, "SINISA"),
        (STAGING_DIR / "fato_valor_municipio_snis.csv", "fonte_variavel", None),
        (STAGING_DIR / "fato_valor_prestador_snis.csv", "fonte_variavel", None),
    ])

    rows = []
    nao_documentados = []
    for fonte, modulo, codigo in combinacoes:
        if fonte == "SINISA":
            info = glossario.get((modulo, codigo)) or planilhas.get((modulo, codigo))
        else:
            info = legado.get(codigo)
        if info:
            rows.append((
                fonte, modulo, codigo, info.get("nome", ""), info.get("descricao", ""),
                info.get("bloco", ""), info.get("unidade", ""), info.get("referencia_snis", ""),
                info.get("tipo", "informacao"), 1,
            ))
        else:
            nao_documentados.append((fonte, modulo, codigo))
            rows.append((fonte, modulo, codigo, "", "", "", "", "", "informacao", 0))

    con.executemany("INSERT INTO dim_variavel VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    print(f"dim_variavel: {len(rows)} linhas ({len(nao_documentados)} sem correspondencia em glossario/planilha/legado)")
    if nao_documentados:
        with open(STAGING_DIR / "dim_variavel_nao_documentados.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["fonte", "modulo", "codigo_variavel"])
            w.writerows(sorted(nao_documentados))
        print(f"  -> lista em data/staging/dim_variavel_nao_documentados.csv")


def carrega_fato_municipio_sinisa(con, prestador_ids, cod_ibge_validos):
    """Alguns arquivos-fonte do SINISA tem defeito confirmado: 2 planilhas
    de 'Agua - Locais + Regionais/2023' (Informacoes Administrativo
    Financeiro e Gestao Tecnica) trazem 'cod_IBGE' como uma sequencia
    116xxx incremental (110002, 110003, 110004...), nao o codigo IBGE real
    (ex. Ariquemes deveria ser 1100023, nao 110002) -- a coluna 'Municipio'
    ao lado esta correta, so' o codigo esta errado. Linhas com cod_ibge fora
    de dim_municipio sao descartadas (nao inventamos correspondencia por
    nome) e logadas para auditoria."""
    path = STAGING_DIR / "fato_valor_municipio.csv"
    batch = []
    n = 0
    rejeitados = {}  # cod_ibge invalido -> (ano, modulo, escopo) exemplo
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            cod_ibge = int(r["cod_ibge"])
            if cod_ibge not in cod_ibge_validos:
                rejeitados.setdefault(cod_ibge, (r["ano"], r["modulo"], r["escopo"]))
                continue
            id_prestador = prestador_ids.get(r["prestador_key"]) if r["prestador_key"] else None
            batch.append((
                cod_ibge, id_prestador, int(r["ano"]), r["modulo"], r["codigo_variavel"],
                FONTE_CODES[r["fonte_variavel"]], ESCOPO_CODES[r["escopo"]], _f(r["valor_num"]), r["valor_texto"] or None,
            ))
            n += 1
            if len(batch) >= BATCH:
                con.executemany("INSERT INTO fato_valor_municipio VALUES (?,?,?,?,?,?,?,?,?)", batch)
                batch = []
    if batch:
        con.executemany("INSERT INTO fato_valor_municipio VALUES (?,?,?,?,?,?,?,?,?)", batch)
    print(f"fato_valor_municipio (SINISA): {n} linhas ({len(rejeitados)} codigos de municipio invalidos rejeitados)")
    if rejeitados:
        with open(STAGING_DIR / "sinisa_cod_ibge_invalidos.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["cod_ibge_invalido", "ano_exemplo", "modulo_exemplo", "escopo_exemplo"])
            for cod, (ano, modulo, escopo) in sorted(rejeitados.items()):
                w.writerow([cod, ano, modulo, escopo])
        print(f"  -> lista em data/staging/sinisa_cod_ibge_invalidos.csv")


def carrega_fato_municipio_snis(con, prestador_ids, prefixo6_para_ibge):
    path = STAGING_DIR / "fato_valor_municipio_snis.csv"
    batch = []
    n = 0
    nao_resolvidos = set()
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            cod_ibge = prefixo6_para_ibge.get(r["cod_ibge_6"])
            if cod_ibge is None:
                nao_resolvidos.add(r["cod_ibge_6"])
                continue
            id_prestador = prestador_ids.get(r["prestador_key"]) if r["prestador_key"] else None
            batch.append((
                cod_ibge, id_prestador, int(r["ano"]), r["modulo"], r["codigo_variavel"],
                FONTE_CODES[r["fonte_variavel"]], ESCOPO_CODES[r["escopo"]], _f(r["valor_num"]), r["valor_texto"] or None,
            ))
            n += 1
            if len(batch) >= BATCH:
                con.executemany("INSERT INTO fato_valor_municipio VALUES (?,?,?,?,?,?,?,?,?)", batch)
                batch = []
    if batch:
        con.executemany("INSERT INTO fato_valor_municipio VALUES (?,?,?,?,?,?,?,?,?)", batch)
    print(f"fato_valor_municipio (SNIS legado): {n} linhas, {len(nao_resolvidos)} codigos de 6 digitos nao resolvidos para cod_ibge")
    if nao_resolvidos:
        with open(STAGING_DIR / "snis_cod_ibge_6_nao_resolvidos.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["cod_ibge_6"])
            w.writerows(sorted((c,) for c in nao_resolvidos))


def carrega_fato_prestador(con, prestador_ids, tabela, path, tem_fonte_col):
    batch = []
    n = 0
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            id_prestador = prestador_ids.get(r["prestador_key"])
            if id_prestador is None:
                continue
            fonte = FONTE_CODES[r["fonte_variavel"]] if tem_fonte_col else "S"
            batch.append((
                id_prestador, int(r["ano"]), r["modulo"], r["codigo_variavel"],
                fonte, ESCOPO_CODES[r["escopo"]], _f(r["valor_num"]), r["valor_texto"] or None,
            ))
            n += 1
            if len(batch) >= BATCH:
                con.executemany(f"INSERT INTO {tabela} VALUES (?,?,?,?,?,?,?,?)", batch)
                batch = []
    if batch:
        con.executemany(f"INSERT INTO {tabela} VALUES (?,?,?,?,?,?,?,?)", batch)
    print(f"{tabela} <- {path.name}: {n} linhas")


def carrega_fato_territorio(con):
    path = STAGING_DIR / "fato_valor_territorio.csv"
    batch = []
    n = 0
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            batch.append((
                r["codigo_territorio"], int(r["ano"]), r["modulo"], r["codigo_variavel"],
                "S", ESCOPO_CODES[r["escopo"]], _f(r["valor_num"]), r["valor_texto"] or None,
            ))
            n += 1
            if len(batch) >= BATCH:
                con.executemany("INSERT INTO fato_valor_territorio VALUES (?,?,?,?,?,?,?,?)", batch)
                batch = []
    if batch:
        con.executemany("INSERT INTO fato_valor_territorio VALUES (?,?,?,?,?,?,?,?)", batch)
    print(f"fato_valor_territorio: {n} linhas")


def carrega_fato_unidade(con, cod_ibge_validos):
    path = STAGING_DIR / "fato_valor_unidade.csv"
    dim_unidade_vistos = set()
    dim_batch = []
    batch = []
    n = 0
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            id_unidade = r["id_unidade"]
            cod_ibge = int(r["cod_ibge"]) if r["cod_ibge"] and int(r["cod_ibge"]) in cod_ibge_validos else None
            if id_unidade not in dim_unidade_vistos:
                dim_unidade_vistos.add(id_unidade)
                tipo_unidade = "UTA" if "uta" in r["escopo"].lower() or "tratamento de Água" in r["id_unidade"].lower() else (
                    "ETE" if "ete" in id_unidade.lower() or "esgoto" in id_unidade.lower() else "desconhecido"
                )
                dim_batch.append((id_unidade, cod_ibge, tipo_unidade))
            batch.append((
                id_unidade, int(r["ano"]), r["modulo"], r["codigo_variavel"],
                "S", ESCOPO_CODES.get(r["escopo"], r["escopo"]), _f(r["valor_num"]), r["valor_texto"] or None,
            ))
            n += 1
            if len(batch) >= BATCH:
                con.executemany("INSERT INTO fato_valor_unidade VALUES (?,?,?,?,?,?,?,?)", batch)
                batch = []
    con.executemany("INSERT INTO dim_unidade VALUES (?,?,?)", dim_batch)
    if batch:
        con.executemany("INSERT INTO fato_valor_unidade VALUES (?,?,?,?,?,?,?,?)", batch)
    print(f"dim_unidade: {len(dim_batch)} linhas | fato_valor_unidade: {n} linhas")


def _f(s):
    return float(s) if s else None


def cria_indices(con):
    # sem indice separado em 'escopo': e' coluna de baixissima cardinalidade
    # (3-5 valores) e ja' vem em codigo curto (BM/LR/SD...); medido com
    # dbstat que um indice so' para ela custava 393MB, mais que qualquer
    # outro indice do banco, para um ganho de seletividade quase nulo.
    con.executescript(
        """
        CREATE INDEX idx_fvm_ibge_ano ON fato_valor_municipio(cod_ibge, ano);
        CREATE INDEX idx_fvm_codigo ON fato_valor_municipio(codigo_variavel);
        CREATE INDEX idx_fvp_prestador_ano ON fato_valor_prestador(id_prestador, ano);
        CREATE INDEX idx_fvp_codigo ON fato_valor_prestador(codigo_variavel);
        CREATE INDEX idx_fvt_codigo_ano ON fato_valor_territorio(codigo_territorio, ano);
        CREATE INDEX idx_fvu_unidade_ano ON fato_valor_unidade(id_unidade, ano);
        """
    )


def dedup_fato_valor_municipio(con):
    """~4,4% das linhas de fato_valor_municipio sao repeticao EXATA do mesmo
    valor (campos do bloco 'Dados Gerais', ex. CAD0002/DFE0001, que aparecem
    em varias planilhas-fonte do mesmo escopo -- ver relatorio_validacao.md
    e README). Remove via CREATE TABLE ... SELECT DISTINCT, mais rapido que
    checar unicidade linha a linha durante a carga."""
    antes = con.execute("SELECT COUNT(*) FROM fato_valor_municipio").fetchone()[0]
    con.executescript(
        """
        CREATE TABLE fato_valor_municipio_dedup AS
        SELECT DISTINCT * FROM fato_valor_municipio;
        DROP TABLE fato_valor_municipio;
        ALTER TABLE fato_valor_municipio_dedup RENAME TO fato_valor_municipio;
        """
    )
    depois = con.execute("SELECT COUNT(*) FROM fato_valor_municipio").fetchone()[0]
    print(f"dedup fato_valor_municipio: {antes} -> {depois} linhas ({antes - depois} removidas)")


def cria_views_largas(con):
    """Views largas de conveniencia (agua_<codigo>/esgoto_<codigo>) a partir
    do conteudo real de dim_variavel -- nada hardcoded."""
    cur = con.execute(
        "SELECT DISTINCT fonte, modulo, codigo_variavel FROM dim_variavel WHERE documentado=1 ORDER BY codigo_variavel"
    )
    por_modulo = {}
    for fonte, modulo, codigo in cur.fetchall():
        por_modulo.setdefault((fonte, modulo), []).append(codigo)

    def cria_view(nome_view, tabela, filtro_escopo_sql, fonte, modulo, colunas_extra_sql):
        codigos = por_modulo.get((fonte, modulo), [])
        if not codigos:
            return
        prefixo = modulo
        casos = ",\n    ".join(
            f"MAX(CASE WHEN codigo_variavel='{c}' THEN COALESCE(valor_num, valor_texto) END) AS \"{prefixo}_{c}\""
            for c in codigos
        )
        sql = f"""
        CREATE VIEW {nome_view} AS
        SELECT
            {colunas_extra_sql},
            ano,
            {casos}
        FROM {tabela}
        WHERE modulo='{modulo}' AND fonte_variavel='{FONTE_CODES[fonte]}' {filtro_escopo_sql}
        GROUP BY {colunas_extra_sql}, ano;
        """
        con.executescript(sql)
        print(f"view {nome_view}: {len(codigos)} colunas de variavel")

    cria_view("vw_agua_base_municipal", "fato_valor_municipio", "AND escopo='BM'", "SINISA", "agua", "cod_ibge")
    cria_view("vw_esgoto_base_municipal", "fato_valor_municipio", "AND escopo='BM'", "SINISA", "esgoto", "cod_ibge")
    cria_view("vw_agua_locais_regionais", "fato_valor_municipio", "AND escopo='LR'", "SINISA", "agua", "cod_ibge, id_prestador")
    cria_view("vw_esgoto_locais_regionais", "fato_valor_municipio", "AND escopo='LR'", "SINISA", "esgoto", "cod_ibge, id_prestador")
    cria_view("vw_agua_territorio", "fato_valor_territorio", "", "SINISA", "agua", "codigo_territorio")
    cria_view("vw_esgoto_territorio", "fato_valor_territorio", "", "SINISA", "esgoto", "codigo_territorio")
    cria_view("vw_agua_balanco_prestador", "fato_valor_prestador", "", "SINISA", "agua", "id_prestador")
    cria_view("vw_esgoto_balanco_prestador", "fato_valor_prestador", "", "SINISA", "esgoto", "id_prestador")


def main():
    if DB_PATH.exists():
        DB_PATH.unlink()
    con = sqlite3.connect(DB_PATH)
    con.execute("PRAGMA synchronous=OFF")
    con.execute("PRAGMA journal_mode=MEMORY")

    cria_schema(con)

    cod_ibge_validos, prefixo6_para_ibge = carrega_dim_municipio(con)
    carrega_dim_territorio(con)
    prestador_ids = carrega_dim_prestador(con)
    carrega_dim_variavel(con)
    con.commit()

    carrega_fato_municipio_sinisa(con, prestador_ids, cod_ibge_validos)
    carrega_fato_municipio_snis(con, prestador_ids, prefixo6_para_ibge)
    carrega_fato_prestador(con, prestador_ids, "fato_valor_prestador", STAGING_DIR / "fato_valor_prestador.csv", tem_fonte_col=True)
    carrega_fato_prestador(con, prestador_ids, "fato_valor_prestador", STAGING_DIR / "fato_valor_prestador_snis.csv", tem_fonte_col=True)
    carrega_fato_territorio(con)
    carrega_fato_unidade(con, cod_ibge_validos)
    con.commit()

    print("Removendo duplicatas exatas de fato_valor_municipio...")
    dedup_fato_valor_municipio(con)
    con.commit()

    print("Criando indices...")
    cria_indices(con)
    print("Criando views largas...")
    cria_views_largas(con)
    con.commit()

    print("Compactando banco (VACUUM)...")
    con.execute("VACUUM")
    con.close()

    print(f"\nBanco gravado em {DB_PATH} ({DB_PATH.stat().st_size / 1_000_000:.1f} MB)")


if __name__ == "__main__":
    main()
