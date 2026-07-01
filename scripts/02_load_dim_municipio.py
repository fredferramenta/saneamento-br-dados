"""
Carrega dim_municipio a partir da base oficial do IBGE ja cacheada em
cache_ibge/municipios.json (5571 municipios, com UF/mesorregiao/microrregiao/
regiao aninhados). Essa e a fonte de verdade para nome/UF/regiao -- nao
confiamos nos textos "Municipio"/"UF" digitados em cada planilha do SINISA.

Saida: data/staging/dim_municipio.csv
"""
import csv
import json

from config import CACHE_IBGE_MUNICIPIOS, STAGING_DIR


def uf_regiao_de(municipio):
    """A maioria dos municipios tem 'microrregiao' preenchida; um caso
    conhecido (Boa Esperanca do Norte/MT, cod 5101837) vem com
    microrregiao=None e so tem UF/regiao via 'regiao-imediata'."""
    micro = municipio.get("microrregiao")
    if micro:
        meso = micro["mesorregiao"]
        uf = meso["UF"]
        return micro["nome"], meso["nome"], uf
    regiao_imediata = municipio.get("regiao-imediata")
    if regiao_imediata:
        uf = regiao_imediata["regiao-intermediaria"]["UF"]
        return None, None, uf
    raise ValueError(f"municipio sem microrregiao nem regiao-imediata: {municipio}")


def main():
    municipios = json.loads(CACHE_IBGE_MUNICIPIOS.read_text(encoding="utf-8"))

    rows = []
    for m in municipios:
        microrregiao, mesorregiao, uf = uf_regiao_de(m)
        rows.append(
            {
                "cod_ibge": m["id"],
                "nome": m["nome"],
                "uf_sigla": uf["sigla"],
                "uf_nome": uf["nome"],
                "regiao_sigla": uf["regiao"]["sigla"],
                "regiao_nome": uf["regiao"]["nome"],
                "mesorregiao": mesorregiao,
                "microrregiao": microrregiao,
            }
        )

    out_path = STAGING_DIR / "dim_municipio.csv"
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "cod_ibge", "nome", "uf_sigla", "uf_nome",
                "regiao_sigla", "regiao_nome", "mesorregiao", "microrregiao",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"{len(rows)} municipios gravados em {out_path}")
    # checagem basica: 7 digitos, sem duplicidade
    codigos = [r["cod_ibge"] for r in rows]
    assert len(codigos) == len(set(codigos)), "codigo IBGE duplicado!"
    assert all(1000000 <= c <= 9999999 for c in codigos), "codigo IBGE fora do padrao de 7 digitos"
    print("OK: 7 digitos, sem duplicidade.")


if __name__ == "__main__":
    main()
