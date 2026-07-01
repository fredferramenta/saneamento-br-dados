"""
Le os 4 CSVs do SNIS legado (1995-2022), exportados do portal em UTF-16LE
com ';' como separador:
  - Agregado-*.csv       -> 1 arquivo, grao = prestador (confirmado: cada
                             prestador aparece com um unico Codigo do
                             Municipio mesmo quando atende varios -- nao
                             deve ser tratado como fato por municipio)
  - Desagregado-*.csv    -> 3 arquivos, particoes por faixa de ano
                             (1995-2008 / 2009-2015 / 2016-2022, sem
                             sobreposicao -- confirmado antes de concatenar),
                             grao = municipio (prestador regional replicado
                             por municipio atendido)

Nao ha crosswalk oficial dos codigos antigos (G05A, GE001...) para os novos
codigos do SINISA (GTA/GTE/IAG/IES...) -- ficam com fonte_variavel=
'SNIS_LEGADO' e codigo_variavel original, sem tentativa de remapeamento.

O modulo (agua/esgoto/agua_e_esgoto) vem da propria coluna "Tipo de Serviço"
de cada linha, que ja e um dado explicito da fonte -- nao inventamos
inferencia por sufixo de codigo (varios codigos tem sufixo A/B para
agua/esgoto mas nem todos, e a coluna Tipo de Servico ja resolve isso sem
suposicoes adicionais).

Saidas (em data/staging/):
  fato_valor_municipio_snis.csv
  fato_valor_prestador_snis.csv
  dim_variavel_snis_legado.csv
"""
import csv
import re
import sys
from pathlib import Path

from config import RAW_DIR, STAGING_DIR

AGREGADO_FILE = "Agregado-20260701110154.csv"
DESAGREGADO_FILES = [
    "Desagregado-20260701104353.csv",  # 1995-2008
    "Desagregado-20260701105542.csv",  # 2016-2022
    "Desagregado-20260701105841.csv",  # 2009-2015
]

CODE_RE = re.compile(r"^([A-Z][A-Z0-9_]{1,9})\s*-\s*(.+)$")

COLS_ESTRUTURAIS = {
    "Código do Município", "Município", "Estado", "Ano de Referência",
    "Código do Prestador", "Prestador", "Sigla do Prestador",
    "Abrangência", "Tipo de Serviço", "Natureza Jurídica",
}

NA_STRINGS = {"", "-", "—", "--", "---", "n/a", "na"}


def norm(s):
    return (s or "").strip()


def modulo_de(tipo_servico):
    t = norm(tipo_servico).lower()
    if t == "água":
        return "agua"
    if t == "esgoto" or t == "esgotos":
        return "esgoto"
    if "água e esgoto" in t or "agua e esgoto" in t:
        return "agua_e_esgoto"
    return "indefinido"


def to_value(raw):
    s = norm(raw)
    if s.lower() in NA_STRINGS:
        return None, None
    s_num = s.replace(".", "").replace(",", ".") if re.match(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$", s) else s
    try:
        return float(s_num), None
    except ValueError:
        return None, s


COLS_ESTRUTURAIS_LOWER = {c.lower() for c in COLS_ESTRUTURAIS}


def parse_header(header):
    """-> lista de (indice, codigo, nome) para colunas de variavel (todas
    as colunas exceto as estruturais, que vem como 'CODIGO - Nome')."""
    variaveis = []
    for i, col in enumerate(header):
        if col.lower() in COLS_ESTRUTURAIS_LOWER:
            continue
        m = CODE_RE.match(col)
        if m:
            variaveis.append((i, m.group(1), m.group(2)))
        else:
            print(f"[AVISO] coluna nao reconhecida como variavel nem estrutural: {col!r}", file=sys.stderr)
    return variaveis


def indices_estruturais(header):
    """Case-insensitive: 'Tipo de Serviço'/'Natureza Jurídica' no Agregado
    vem capitalizado, mas em minusculas ('Tipo de serviço'/'Natureza
    jurídica') nos 3 arquivos Desagregado."""
    header_lower = [h.lower() for h in header]
    idx = {}
    for nome in COLS_ESTRUTURAIS:
        try:
            idx[nome] = header_lower.index(nome.lower())
        except ValueError:
            pass
    faltando = COLS_ESTRUTURAIS - set(idx)
    if faltando:
        raise ValueError(f"colunas estruturais ausentes no CSV: {faltando}")
    return idx


def processa_agregado(path, writer_prestador, dim_variavel):
    with open(path, encoding="utf-16-le", newline="") as f:
        reader = csv.reader(f, delimiter=";")
        header = next(reader)
        idx = indices_estruturais(header)
        variaveis = parse_header(header)
        for _, codigo, nome in variaveis:
            if codigo not in dim_variavel:
                dim_variavel[codigo] = {
                    "modulo": "indefinido", "codigo_variavel": codigo, "nome": nome,
                    "descricao": nome, "bloco": "", "unidade": "", "referencia_snis": "",
                    "tipo": "informacao", "fonte": "SNIS_LEGADO",
                }

        n = 0
        for row in reader:
            ano = norm(row[idx["Ano de Referência"]])
            if ano in NA_STRINGS:
                continue
            prestador_nome = norm(row[idx["Prestador"]])
            prestador_sigla = norm(row[idx["Sigla do Prestador"]])
            if not prestador_nome:
                continue
            prestador_key = f"{prestador_nome}|{prestador_sigla}"
            modulo = modulo_de(row[idx["Tipo de Serviço"]])
            n += 1
            for j, codigo, _nome in variaveis:
                valor_num, valor_texto = to_value(row[j])
                if valor_num is None and valor_texto is None:
                    continue
                writer_prestador.writerow([
                    prestador_key, int(ano), modulo, codigo, "SNIS_LEGADO", "snis_agregado", valor_num, valor_texto,
                ])
        print(f"{path.name}: {n} linhas de prestador processadas")


def processa_desagregado(paths, writer_municipio, dim_variavel):
    anos_por_arquivo = {}
    for path in paths:
        with open(path, encoding="utf-16-le", newline="") as f:
            reader = csv.reader(f, delimiter=";")
            header = next(reader)
            idx = indices_estruturais(header)
            anos = set()
            for row in reader:
                ano = norm(row[idx["Ano de Referência"]])
                if ano not in NA_STRINGS:
                    anos.add(ano)
            anos_por_arquivo[path.name] = anos

    # valida que as particoes nao se sobrepoem antes de concatenar
    vistos = set()
    for nome_arq, anos in anos_por_arquivo.items():
        sobreposto = vistos & anos
        if sobreposto:
            raise ValueError(f"anos sobrepostos entre particoes Desagregado: {sobreposto} (arquivo {nome_arq})")
        vistos |= anos
    print(f"Faixas de ano validadas sem sobreposicao: { {k: (min(v), max(v)) for k, v in anos_por_arquivo.items()} }")

    for path in paths:
        with open(path, encoding="utf-16-le", newline="") as f:
            reader = csv.reader(f, delimiter=";")
            header = next(reader)
            idx = indices_estruturais(header)
            variaveis = parse_header(header)
            for _, codigo, nome in variaveis:
                if codigo not in dim_variavel:
                    dim_variavel[codigo] = {
                        "modulo": "indefinido", "codigo_variavel": codigo, "nome": nome,
                        "descricao": nome, "bloco": "", "unidade": "", "referencia_snis": "",
                        "tipo": "informacao", "fonte": "SNIS_LEGADO",
                    }

            n = 0
            for row in reader:
                ano = norm(row[idx["Ano de Referência"]])
                cod_municipio = norm(row[idx["Código do Município"]])
                if ano in NA_STRINGS or cod_municipio in NA_STRINGS:
                    continue
                prestador_nome = norm(row[idx["Prestador"]])
                prestador_sigla = norm(row[idx["Sigla do Prestador"]])
                prestador_key = f"{prestador_nome}|{prestador_sigla}" if prestador_nome else ""
                modulo = modulo_de(row[idx["Tipo de Serviço"]])
                # codigo do municipio no CSV legado tem 6 digitos (sem o
                # digito verificador do IBGE de 7 digitos) -- ver validacao
                cod_ibge_6 = cod_municipio
                n += 1
                for j, codigo, _nome in variaveis:
                    valor_num, valor_texto = to_value(row[j])
                    if valor_num is None and valor_texto is None:
                        continue
                    writer_municipio.writerow([
                        cod_ibge_6, prestador_key, int(ano), modulo, codigo, "SNIS_LEGADO", "snis_desagregado", valor_num, valor_texto,
                    ])
            print(f"{path.name}: {n} linhas de municipio processadas")


def main():
    agregado_path = RAW_DIR / AGREGADO_FILE
    desagregado_paths = [RAW_DIR / f for f in DESAGREGADO_FILES]
    for p in [agregado_path] + desagregado_paths:
        if not p.exists():
            print(f"[ERRO] arquivo nao encontrado: {p}", file=sys.stderr)
            sys.exit(1)

    dim_variavel = {}

    with open(STAGING_DIR / "fato_valor_prestador_snis.csv", "w", newline="", encoding="utf-8") as f_prestador:
        w_prestador = csv.writer(f_prestador)
        w_prestador.writerow(["prestador_key", "ano", "modulo", "codigo_variavel", "fonte_variavel", "escopo", "valor_num", "valor_texto"])
        processa_agregado(agregado_path, w_prestador, dim_variavel)

    with open(STAGING_DIR / "fato_valor_municipio_snis.csv", "w", newline="", encoding="utf-8") as f_municipio:
        w_municipio = csv.writer(f_municipio)
        w_municipio.writerow(["cod_ibge_6", "prestador_key", "ano", "modulo", "codigo_variavel", "fonte_variavel", "escopo", "valor_num", "valor_texto"])
        processa_desagregado(desagregado_paths, w_municipio, dim_variavel)

    with open(STAGING_DIR / "dim_variavel_snis_legado.csv", "w", newline="", encoding="utf-8") as f:
        fieldnames = ["modulo", "codigo_variavel", "nome", "descricao", "bloco", "unidade", "referencia_snis", "tipo", "fonte"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(dim_variavel.values())

    print(f"\n{len(dim_variavel)} codigos distintos do SNIS legado gravados em dim_variavel_snis_legado.csv")


if __name__ == "__main__":
    main()
