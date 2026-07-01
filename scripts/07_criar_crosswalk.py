"""
Cria uma camada de correspondencia SNIS legado <-> SINISA para os
"principais" indicadores operacionais (populacao atendida, volumes, ligacoes,
extensao de rede) -- SEM alterar nenhum codigo_variavel original nas tabelas
de fato. E' so' uma tabela de mapeamento + uma view que junta os dois lados.

Curadoria manual, nao inferencia automatica: cada linha do crosswalk foi
conferida (nomes batem e as ordens de grandeza sao compativeis no municipio
de teste) antes de entrar em glossario/crosswalk_snis_sinisa.csv. Adicionar
mais uma variavel = adicionar uma linha nesse CSV e rodar este script de novo
(idempotente).

Cria:
  dim_variavel_canonica  -- tabela com o mapeamento
  vw_serie_historica     -- SELECT cod_ibge, ano, codigo_canonico, valor_num,
                            valor_texto, fonte FROM ... com os dois lados (L/S)
                            unificados, prontos pra uma serie 1995-2024 continua
"""
import csv
import sqlite3

from config import DB_PATH, GLOSSARIO_DIR

CROSSWALK_PATH = GLOSSARIO_DIR / "crosswalk_snis_sinisa.csv"


def main():
    con = sqlite3.connect(DB_PATH)
    con.executescript(
        """
        DROP VIEW IF EXISTS vw_serie_historica;
        DROP TABLE IF EXISTS dim_variavel_canonica;

        CREATE TABLE dim_variavel_canonica (
            codigo_canonico TEXT PRIMARY KEY,
            nome_canonico TEXT NOT NULL,
            modulo TEXT NOT NULL,
            codigo_legado TEXT NOT NULL,
            codigo_sinisa TEXT NOT NULL,
            observacao TEXT
        );
        """
    )

    with open(CROSSWALK_PATH, encoding="utf-8", newline="") as f:
        rows = [
            (r["codigo_canonico"], r["nome_canonico"], r["modulo"], r["codigo_legado"], r["codigo_sinisa"], r["observacao"])
            for r in csv.DictReader(f)
        ]
    con.executemany("INSERT INTO dim_variavel_canonica VALUES (?,?,?,?,?,?)", rows)
    print(f"dim_variavel_canonica: {len(rows)} variaveis mapeadas")

    con.executescript(
        """
        CREATE VIEW vw_serie_historica AS
        SELECT
            f.cod_ibge, f.ano, c.codigo_canonico, c.nome_canonico,
            f.valor_num, f.valor_texto, 'SNIS_LEGADO' AS fonte
        FROM fato_valor_municipio f
        JOIN dim_variavel_canonica c ON f.codigo_variavel = c.codigo_legado
        WHERE f.fonte_variavel = 'L'

        UNION ALL

        SELECT
            f.cod_ibge, f.ano, c.codigo_canonico, c.nome_canonico,
            f.valor_num, f.valor_texto, 'SINISA' AS fonte
        FROM fato_valor_municipio f
        JOIN dim_variavel_canonica c
            ON f.codigo_variavel = c.codigo_sinisa AND f.modulo = c.modulo
        WHERE f.fonte_variavel = 'S' AND f.escopo = 'BM';
        """
    )
    con.commit()

    n = con.execute("SELECT COUNT(*) FROM vw_serie_historica").fetchone()[0]
    print(f"vw_serie_historica: {n} linhas (1995-2024 continuo, por codigo_canonico)")

    print("\nCodigos canonicos disponiveis:")
    for row in con.execute("SELECT codigo_canonico, nome_canonico FROM dim_variavel_canonica"):
        print(" -", row[0], "-", row[1])

    con.close()


if __name__ == "__main__":
    main()
