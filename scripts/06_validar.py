"""
Roda checagens de qualidade no banco final e escreve relatorio_validacao.md
na raiz do projeto. Nao corrige nada automaticamente -- so relata, para
decisao humana (ver README, secao "Riscos e limites").
"""
import sqlite3
from pathlib import Path

from config import DB_PATH, PROJECT_DIR, STAGING_DIR

RELATORIO_PATH = PROJECT_DIR / "relatorio_validacao.md"


def q(con, sql, params=()):
    return con.execute(sql, params).fetchall()


def main():
    con = sqlite3.connect(DB_PATH)
    linhas = ["# Relatorio de validacao\n"]

    # 1) contagem geral
    linhas.append("## Contagem de linhas por tabela\n")
    for tabela in [
        "dim_municipio", "dim_territorio", "dim_prestador", "dim_variavel",
        "dim_unidade", "fato_valor_municipio", "fato_valor_prestador",
        "fato_valor_territorio", "fato_valor_unidade",
    ]:
        (n,) = q(con, f"SELECT COUNT(*) FROM {tabela}")[0]
        linhas.append(f"- `{tabela}`: {n:,} linhas")
    linhas.append("")

    # 2) variaveis nao documentadas (sem match em glossario/planilha/legado)
    nao_doc = q(con, "SELECT fonte, modulo, codigo_variavel FROM dim_variavel WHERE documentado=0 ORDER BY fonte, modulo, codigo_variavel")
    linhas.append(f"## Variaveis sem documentacao (nome/descricao vazios): {len(nao_doc)}\n")
    if nao_doc:
        linhas.append("Apareceram nos dados mas nao foram encontradas no glossario PDF, no cabecalho da planilha nem no CSV legado. Revisar manualmente.\n")
        for fonte, modulo, codigo in nao_doc[:50]:
            linhas.append(f"- `{fonte}` / `{modulo}` / `{codigo}`")
        if len(nao_doc) > 50:
            linhas.append(f"- ... e mais {len(nao_doc) - 50} (ver dim_variavel WHERE documentado=0)")
    linhas.append("")

    # 3) duplicidade de chave em fato_valor_municipio -- a maioria e' repeticao
    # exata (o mesmo campo "Dados Gerais", ex. CAD0002/DFE0001, aparece em
    # varios arquivos-fonte do mesmo escopo). O que importa e' separar isso
    # de divergencia REAL de valor (2 arquivos discordando).
    dup_geral = q(con, """
        SELECT COUNT(*) FROM (
            SELECT 1 FROM fato_valor_municipio
            GROUP BY cod_ibge, id_prestador, ano, modulo, codigo_variavel, fonte_variavel, escopo
            HAVING COUNT(*) > 1
        )
    """)[0][0]
    dup_divergente = q(con, """
        SELECT codigo_variavel, COUNT(*) grupos
        FROM (
            SELECT cod_ibge, id_prestador, ano, modulo, codigo_variavel, fonte_variavel, escopo
            FROM fato_valor_municipio
            GROUP BY cod_ibge, id_prestador, ano, modulo, codigo_variavel, fonte_variavel, escopo
            HAVING COUNT(DISTINCT COALESCE(valor_num,-999999)||'|'||COALESCE(valor_texto,'')) > 1
        )
        GROUP BY codigo_variavel ORDER BY grupos DESC
    """)
    linhas.append(f"## Chaves duplicadas em fato_valor_municipio: {dup_geral:,} grupos\n")
    linhas.append(
        "A grande maioria e' repeticao EXATA do mesmo valor: o bloco 'Dados Gerais' "
        "(codigos como CAD0002/CAD0003/CAD0005/CAD0006/DFE0001-3) se repete em varios "
        "arquivos-fonte do mesmo escopo (ex. Indicadores + 2 planilhas de Informacoes), "
        "entao o mesmo fato acaba gravado mais de uma vez -- inofensivo para consultas "
        "com `SELECT DISTINCT` ou `MAX()`, mas somar `valor_num` sem agrupar infla o total.\n"
    )
    linhas.append(f"Grupos com VALOR DIVERGENTE entre as repeticoes (nao apenas repeticao identica), por codigo:\n")
    for codigo, n in dup_divergente:
        linhas.append(f"- `{codigo}`: {n:,} grupos divergentes")
    linhas.append(
        "\nInspecionado manualmente: `CAD2005`/`CAD2006`/`CAD2105`/`CAD2106` (datas de "
        "inicio/fim da prestacao) divergem so no FORMATO (ex. `04/02/1999` vs "
        "`1999-02-04 00:00:00`), mesma data -- artefato de como cada arquivo fonte grava "
        "a celula de data no Excel, nao um conflito real. `CAD0002` teve 56 grupos "
        "divergentes, amostra nao revelou conflito de conteudo (provavel diferenca de "
        "espacos); vale conferir se for usar esse campo para segmentacao fina."
    )
    linhas.append("")

    # 3b) codigos de municipio invalidos rejeitados na carga do SINISA (ver
    # comentario em 05_build_sqlite.py: defeito confirmado em 2 planilhas de
    # Agua - Locais + Regionais/2023)
    invalidos_path = STAGING_DIR / "sinisa_cod_ibge_invalidos.csv"
    if invalidos_path.exists():
        n_invalidos = max(0, len(invalidos_path.read_text(encoding="utf-8").strip().splitlines()) - 1)
        linhas.append(f"## Codigos de municipio invalidos rejeitados na carga do SINISA: {n_invalidos}\n")
        linhas.append(f"Ver `data/staging/{invalidos_path.name}`. Confirmado manualmente: defeito nas planilhas "
                       "'SINISA_AGUA_Informacoes_Administrativo e Financeiro_Prestadores locais e regionais_2023.xlsx' "
                       "e 'SINISA_AGUA_Informacoes_Gestao Tecnica Agua_Prestadores locais e regionais_2023.xlsx' -- a "
                       "coluna cod_IBGE traz uma sequencia incremental (110002, 110003, 110004...) em vez do codigo "
                       "IBGE real (o nome do municipio ao lado esta correto). Por isso nao ha dados de agua/2023/"
                       "locais_regionais em fato_valor_municipio -- a mesma informacao existe via escopo "
                       "base_municipal do mesmo ano.\n")
    linhas.append("")

    # 4) cod_ibge_6 do SNIS legado que nao foram resolvidos para cod_ibge de 7 digitos
    nao_resolvidos_path = STAGING_DIR / "snis_cod_ibge_6_nao_resolvidos.csv"
    if nao_resolvidos_path.exists():
        linhas_arquivo = nao_resolvidos_path.read_text(encoding="utf-8").strip().splitlines()
        linhas.append(f"## Codigos de municipio (6 digitos, SNIS legado) nao resolvidos para cod_ibge: {max(0, len(linhas_arquivo) - 1)}\n")
        linhas.append(f"Ver `data/staging/{nao_resolvidos_path.name}`.\n")
    else:
        linhas.append("## Codigos de municipio (6 digitos, SNIS legado) nao resolvidos: 0\n")
    linhas.append("")

    # 5) municipios em base_municipal mas nao em locais_regionais (e vice-versa), por ano/modulo
    linhas.append("## Divergencia de cobertura entre escopo 'base_municipal' e 'locais_regionais' (SINISA)\n")
    linhas.append("Contagem de `(ano, modulo)` com numero de municipios distintos em cada recorte -- diferencas grandes merecem checagem manual (ver README, 'Riscos').\n")
    cobertura = q(con, """
        SELECT ano, modulo, escopo, COUNT(DISTINCT cod_ibge)
        FROM fato_valor_municipio
        WHERE fonte_variavel='S' AND escopo IN ('BM','LR')
        GROUP BY ano, modulo, escopo
        ORDER BY ano, modulo, escopo
    """)
    for row in cobertura:
        linhas.append(f"- ano={row[0]} modulo={row[1]} escopo={row[2]}: {row[3]:,} municipios")
    linhas.append("")

    # 6) cobertura temporal geral (anos presentes por fonte)
    linhas.append("## Cobertura temporal por fonte\n")
    anos = q(con, """
        SELECT fonte_variavel, MIN(ano), MAX(ano), COUNT(DISTINCT ano)
        FROM fato_valor_municipio GROUP BY fonte_variavel
    """)
    for fonte, ano_min, ano_max, n_anos in anos:
        linhas.append(f"- {fonte}: {ano_min}-{ano_max} ({n_anos} anos distintos)")
    linhas.append("")

    # 7) checagem pontual (Belo Horizonte, 2024, agua) -- valor conhecido
    linhas.append("## Checagem pontual (Belo Horizonte, cod_ibge=3106200)\n")
    bh = q(con, """
        SELECT ano, modulo, codigo_variavel, escopo, valor_num
        FROM fato_valor_municipio
        WHERE cod_ibge=3106200 AND codigo_variavel='DFE0001' AND fonte_variavel='S'
        ORDER BY ano, escopo
    """)
    for row in bh:
        linhas.append(f"- {row}")
    linhas.append("")

    RELATORIO_PATH.write_text("\n".join(linhas), encoding="utf-8")
    print(f"Relatorio gravado em {RELATORIO_PATH}")
    con.close()


if __name__ == "__main__":
    main()
