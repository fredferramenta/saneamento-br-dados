"""
Le as planilhas do SINISA novo (2023 e 2024, Agua e Esgoto) e despivota tudo
para formato longo (1 linha = 1 municipio/territorio x ano x variavel).

Nao confia em posicoes fixas de linha/coluna: cada arquivo tem seu cabecalho
de 3 linhas (secao / rotulo / codigo, com uma linha em branco entre rotulo e
codigo) em posicoes diferentes -- o codigo e localizado dinamicamente
procurando a linha cuja 1a celula e 'cod_IBGE' ou 'UF/Macrorregião'.

Saidas (em data/staging/):
  fato_valor_municipio.csv    -- grao (cod_ibge, id_prestador_natural, ano, modulo, codigo_variavel, escopo)
  fato_valor_territorio.csv   -- grao (codigo_territorio, ano, modulo, codigo_variavel)
  fato_valor_unidade.csv      -- grao (id_unidade sintetico, ano, modulo, codigo_variavel) -- UTAs/ETEs
  dim_variavel_planilhas.csv  -- codigos de indicadores (IAG/IFA/IES/IFE) extraidos dos cabecalhos (sem PDF)
  dim_prestador.csv           -- prestadores distintos vistos (nome, sigla, natureza_juridica)
  log_arquivos.csv            -- 1 linha por arquivo/aba processada, com contagem de linhas lidas
"""
import csv
import re
import sys
from pathlib import Path

import openpyxl

from config import RAW_DIR, STAGING_DIR

CODE_RE = re.compile(r"^[A-Z]{2,4}\d{3,4}[A-Z]?$")
ANO_RE = re.compile(r"Ano de refer[êe]ncia\s*(\d{4})")
MODULO_AGUA_RE = re.compile(r"M[óo]dulo (?:de )?Abastecimento de [ÁA]gua")
MODULO_ESGOTO_RE = re.compile(r"M[óo]dulo (?:de )?Esgotamento Sanit[áa]rio")

ENTIDADE_MUNICIPIO = {"cod_ibge", "cod_IBGE"}
ENTIDADE_TERRITORIO = {"UF/Macrorregião", "UF/Macrorregiao"}

# colunas estruturais (nao sao "variaveis" codificadas, sao so contexto
# redundante com dim_municipio/dim_territorio -- ignoradas no melt)
COLUNAS_ESTRUTURAIS = {
    "macrorregião", "município", "municipio", "uf", "capital", "rm/ride", "rm / ride",
    "sigla", "uf/macrorregião", "uf/macrorregiao",
}

NA_STRINGS = {"", "-", "—", "--", "---", "n/a", "na", "não informado", "nao informado"}


def norm(s):
    return (s or "").strip()


def find_header_rows(ws, max_scan=30):
    """Retorna (secao_row_idx, rotulo_row_idx, unidade_row_idx, codigo_row_idx),
    1-based, procurando a linha cuja 1a celula e um marcador de entidade
    (municipio/territorio) ou, na ausencia de cod_IBGE (grao prestador puro,
    ex. Indicadores de Balanco Patrimonial), uma linha que contenha CAD0005
    (nome do prestador). No recorte UF/MR/BR o rotulo da linha de rotulo
    ("UF/Macrorregião") e identico ao da linha de codigo, entao a 1a celula
    sozinha nao desambigua -- exige tambem que alguma outra celula da linha
    seja um codigo de verdade (ex. IAG0001), o que so acontece na linha de
    codigo."""
    for row in ws.iter_rows(min_row=1, max_row=max_scan):
        v = norm(str(row[0].value)) if row[0].value is not None else ""
        valores_linha = [norm(str(c.value)) if c.value is not None else "" for c in row]
        candidato = (
            v in ENTIDADE_MUNICIPIO
            or v in ENTIDADE_TERRITORIO
            or (v == "Macrorregião" and "CAD0005" in valores_linha)
        )
        if candidato and any(CODE_RE.match(x) for x in valores_linha):
            codigo_row_idx = row[0].row
            # confirmado em todos os formatos (agua/esgoto, 2023/2024,
            # municipio/territorio/prestador): rotulo fica 2 linhas acima do
            # codigo, e a linha imediatamente acima do codigo e' a de
            # unidade (pode estar em branco para colunas sem unidade)
            return codigo_row_idx - 3, codigo_row_idx - 2, codigo_row_idx - 1, codigo_row_idx
    return None


def get_ano_modulo(ws, max_scan=10):
    ano = None
    modulo = None
    for row in ws.iter_rows(min_row=1, max_row=max_scan):
        for cell in row:
            if not isinstance(cell.value, str):
                continue
            if ano is None:
                m = ANO_RE.search(cell.value)
                if m:
                    ano = int(m.group(1))
        if modulo is None:
            texto = " ".join(norm(str(c.value)) for c in row if c.value)
            if MODULO_AGUA_RE.search(texto):
                modulo = "agua"
            elif MODULO_ESGOTO_RE.search(texto):
                modulo = "esgoto"
    return ano, modulo


def classifica_escopo(path: Path):
    partes = " ".join(p.lower() for p in path.parts)
    if "base municipal" in partes:
        return "base_municipal"
    if "locais + regionais" in partes or "locais +regionais" in partes or "locais e regionais" in partes:
        return "locais_regionais"
    if "uf_mr_br" in partes or "uf-mr-br" in partes or "uf macrorregiao brasil" in partes or "consolidado" in partes:
        return "uf_mr_br"
    return "desconhecido"


def to_value(raw):
    """-> (valor_num, valor_texto). None significa 'sem valor' (linha nao gravada)."""
    if raw is None:
        return None, None
    if isinstance(raw, (int, float)):
        return float(raw), None
    s = str(raw).strip()
    if s.lower() in NA_STRINGS:
        return None, None
    s_num = s.replace(".", "").replace(",", ".") if re.match(r"^-?\d{1,3}(\.\d{3})*(,\d+)?$", s) else s
    try:
        return float(s_num), None
    except ValueError:
        return None, s


PREFIXO_AGUA = ("GTA", "IAG", "IFA")
PREFIXO_ESGOTO = ("GTE", "IES", "IFE")


def infere_modulo_por_codigos(codigo_row, modulo_titulo):
    """O texto 'Modulo Abastecimento de Agua / Esgotamento Sanitario' as
    vezes vem errado no proprio arquivo fonte (confirmado num arquivo real:
    titulo diz Agua, nome do arquivo/aba e codigos sao todos de Esgoto).
    Os prefixos de codigo (GTA/IAG/IFA x GTE/IES/IFE) sao inequivocos e tem
    prioridade sobre o texto do titulo quando presentes."""
    for codigo in codigo_row:
        if codigo.startswith(PREFIXO_AGUA):
            return "agua"
        if codigo.startswith(PREFIXO_ESGOTO):
            return "esgoto"
    return modulo_titulo


def eh_arquivo_unidade(path: Path):
    nome = path.name.lower()
    return "unidades de tratamento" in nome or "estações de tratamento" in nome or "estacoes de tratamento" in nome


def eh_sheet_ignoravel(nome_sheet):
    n = nome_sheet.strip().lower()
    if n in {"nota metodológica", "nota metodologica", "notas metodológicas", "notas metodologicas"}:
        return True
    # tabelas de relacionamento bilateral (importacao/exportacao de agua ou
    # esgoto bruto entre prestadores/municipios): grao de "aresta" (par
    # prestador-importador x municipio-exportador), nao cabe no modelo
    # municipio/territorio/prestador do restante do pipeline. Poucas dezenas
    # de linhas cada -- deliberadamente fora de escopo por ora (ver README).
    if n.startswith("imp") or n.startswith("exp"):
        return True
    return False


def processa_planilha(path: Path, writers, log_rows, dim_variavel_planilhas, dim_prestador_set):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    escopo = classifica_escopo(path)
    is_unidade = eh_arquivo_unidade(path)

    for sheet_name in wb.sheetnames:
        if eh_sheet_ignoravel(sheet_name):
            continue
        ws = wb[sheet_name]
        ano, modulo = get_ano_modulo(ws)
        header = find_header_rows(ws)
        if header is None or ano is None or modulo is None:
            log_rows.append({
                "arquivo": str(path.relative_to(RAW_DIR)), "aba": sheet_name,
                "status": "PULADO (sem cabecalho/ano/modulo reconhecido)",
                "ano": ano, "modulo": modulo, "linhas": 0,
            })
            continue

        secao_idx, rotulo_idx, unidade_idx, codigo_idx = header
        rotulo_row = [norm(str(c.value)) if c.value is not None else "" for c in ws[rotulo_idx]]
        unidade_row = [norm(str(c.value)) if c.value is not None else "" for c in ws[unidade_idx]]
        codigo_row = [norm(str(c.value)) if c.value is not None else "" for c in ws[codigo_idx]]
        modulo_titulo = modulo
        modulo = infere_modulo_por_codigos(codigo_row, modulo_titulo)
        if modulo != modulo_titulo:
            log_rows.append({
                "arquivo": str(path.relative_to(RAW_DIR)), "aba": sheet_name,
                "status": f"AVISO: titulo do arquivo diz modulo={modulo_titulo!r} mas codigos indicam {modulo!r} (usado o dos codigos)",
                "ano": ano, "modulo": modulo, "linhas": 0,
            })

        tipo = "indicador" if "indicador" in sheet_name.lower() or "indicador" in path.name.lower() else "informacao"

        if tipo == "indicador":
            # indicadores (IAG/IFA/IES/IFE/IFB) sao calculados a partir dos
            # codigos de informacao (CAD/GTA/GTE/GFI/COE/DFE) ja carregados
            # -- guardar os dois seria redundante. Fora de escopo por
            # decisao do usuario; quem precisar do indicador pronto recalcula
            # a partir da informacao bruta, ou roda este pipeline sem este
            # bloco de exclusao.
            log_rows.append({
                "arquivo": str(path.relative_to(RAW_DIR)), "aba": sheet_name,
                "status": "PULADO (indicador -- derivado da informacao, fora de escopo por decisao do usuario)",
                "ano": ano, "modulo": modulo, "linhas": 0,
            })
            continue

        if codigo_row[0] in ENTIDADE_MUNICIPIO:
            entidade_tipo = "municipio"
        elif codigo_row[0] in ENTIDADE_TERRITORIO:
            entidade_tipo = "territorio"
        elif "CAD0005" in codigo_row:
            # sem cod_IBGE mas com nome do prestador: grao prestador puro
            # (ex.: Indicadores de Balanco Patrimonial)
            entidade_tipo = "prestador"
        else:
            entidade_tipo = None
        if entidade_tipo is None:
            log_rows.append({
                "arquivo": str(path.relative_to(RAW_DIR)), "aba": sheet_name,
                "status": f"PULADO (entidade desconhecida: {codigo_row[0]!r})",
                "ano": ano, "modulo": modulo, "linhas": 0,
            })
            continue

        # mapeia indice de coluna -> codigo_variavel, para colunas que sao
        # de fato codificadas (CAD/GTA/GTE/GFI/COE/DFE/IAG/IFA/IES/IFE...)
        colunas_variaveis = []  # (idx, codigo, nome, unidade)
        idx_prestador_nome = idx_prestador_sigla = idx_prestador_nat = None
        for j, codigo in enumerate(codigo_row):
            if CODE_RE.match(codigo):
                colunas_variaveis.append((j, codigo, rotulo_row[j] if j < len(rotulo_row) else "", unidade_row[j] if j < len(unidade_row) else ""))
                # fallback de nome/unidade a partir do cabecalho da propria
                # planilha para QUALQUER codigo (indicador ou informacao) --
                # usado em 05_build_sqlite.py so quando o glossario PDF nao
                # documenta o codigo (confirmado: alguns codigos usados nas
                # planilhas, ex. CAD0002/GTA0019, nao aparecem nos 2 PDFs).
                chave = (modulo, codigo)
                if chave not in dim_variavel_planilhas:
                    dim_variavel_planilhas[chave] = {
                        "modulo": modulo, "codigo_variavel": codigo,
                        "nome": rotulo_row[j] if j < len(rotulo_row) else "",
                        "descricao": rotulo_row[j] if j < len(rotulo_row) else "",
                        "bloco": "", "unidade": unidade_row[j] if j < len(unidade_row) else "",
                        "referencia_snis": "", "tipo": tipo, "fonte": "SINISA",
                    }
                if codigo == "CAD0005":
                    idx_prestador_nome = j
                elif codigo == "CAD0006":
                    idx_prestador_sigla = j
                elif codigo == "CAD0002":
                    idx_prestador_nat = j

        n_linhas = 0
        for row in ws.iter_rows(min_row=codigo_idx + 1, values_only=True):
            prestador_key = ""
            if idx_prestador_nome is not None:
                nome_p = norm(str(row[idx_prestador_nome])) if row[idx_prestador_nome] else ""
                sigla_p = norm(str(row[idx_prestador_sigla])) if idx_prestador_sigla is not None and row[idx_prestador_sigla] else ""
                nat_p = norm(str(row[idx_prestador_nat])) if idx_prestador_nat is not None and row[idx_prestador_nat] else ""
                if nome_p:
                    prestador_key = f"{nome_p}|{sigla_p}"
                    dim_prestador_set[prestador_key] = (nome_p, sigla_p, nat_p)

            entidade = prestador_key if entidade_tipo == "prestador" else row[0]
            if entidade is None or norm(str(entidade)) == "":
                continue
            n_linhas += 1

            if is_unidade:
                id_unidade = f"{path.name}::{sheet_name}::{n_linhas}"

            for j, codigo, _nome, _unid in colunas_variaveis:
                valor_num, valor_texto = to_value(row[j] if j < len(row) else None)
                if valor_num is None and valor_texto is None:
                    continue
                if is_unidade:
                    writers["unidade"].writerow([
                        id_unidade, row[0], ano, modulo, codigo, escopo, valor_num, valor_texto,
                    ])
                elif entidade_tipo == "municipio":
                    writers["municipio"].writerow([
                        entidade, prestador_key, ano, modulo, codigo, "SINISA", escopo, valor_num, valor_texto,
                    ])
                elif entidade_tipo == "prestador":
                    writers["prestador"].writerow([
                        entidade, ano, modulo, codigo, "SINISA", escopo, valor_num, valor_texto,
                    ])
                else:
                    sigla_territorio = row[1] if len(row) > 1 else ""
                    writers["territorio"].writerow([
                        entidade, sigla_territorio, ano, modulo, codigo, escopo, valor_num, valor_texto,
                    ])

        log_rows.append({
            "arquivo": str(path.relative_to(RAW_DIR)), "aba": sheet_name,
            "status": "OK", "ano": ano, "modulo": modulo, "linhas": n_linhas,
        })
    wb.close()


def main():
    xlsx_files = sorted(RAW_DIR.glob("**/*.xlsx"))
    if not xlsx_files:
        print(f"[ERRO] nenhum .xlsx encontrado em {RAW_DIR}", file=sys.stderr)
        sys.exit(1)
    print(f"{len(xlsx_files)} planilhas encontradas em {RAW_DIR}")

    f_municipio = open(STAGING_DIR / "fato_valor_municipio.csv", "w", newline="", encoding="utf-8")
    f_territorio = open(STAGING_DIR / "fato_valor_territorio.csv", "w", newline="", encoding="utf-8")
    f_unidade = open(STAGING_DIR / "fato_valor_unidade.csv", "w", newline="", encoding="utf-8")
    f_prestador = open(STAGING_DIR / "fato_valor_prestador.csv", "w", newline="", encoding="utf-8")

    w_municipio = csv.writer(f_municipio)
    w_municipio.writerow(["cod_ibge", "prestador_key", "ano", "modulo", "codigo_variavel", "fonte_variavel", "escopo", "valor_num", "valor_texto"])
    w_territorio = csv.writer(f_territorio)
    w_territorio.writerow(["codigo_territorio", "sigla_territorio", "ano", "modulo", "codigo_variavel", "escopo", "valor_num", "valor_texto"])
    w_unidade = csv.writer(f_unidade)
    w_unidade.writerow(["id_unidade", "cod_ibge", "ano", "modulo", "codigo_variavel", "escopo", "valor_num", "valor_texto"])
    w_prestador = csv.writer(f_prestador)
    w_prestador.writerow(["prestador_key", "ano", "modulo", "codigo_variavel", "fonte_variavel", "escopo", "valor_num", "valor_texto"])

    writers = {"municipio": w_municipio, "territorio": w_territorio, "unidade": w_unidade, "prestador": w_prestador}
    log_rows = []
    dim_variavel_planilhas = {}
    dim_prestador_set = {}

    for i, path in enumerate(xlsx_files, 1):
        print(f"[{i}/{len(xlsx_files)}] {path.relative_to(RAW_DIR)}")
        processa_planilha(path, writers, log_rows, dim_variavel_planilhas, dim_prestador_set)

    f_municipio.close()
    f_territorio.close()
    f_unidade.close()
    f_prestador.close()

    with open(STAGING_DIR / "log_arquivos.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["arquivo", "aba", "status", "ano", "modulo", "linhas"])
        writer.writeheader()
        writer.writerows(log_rows)

    with open(STAGING_DIR / "dim_variavel_planilhas.csv", "w", newline="", encoding="utf-8") as f:
        fieldnames = ["modulo", "codigo_variavel", "nome", "descricao", "bloco", "unidade", "referencia_snis", "tipo", "fonte"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(dim_variavel_planilhas.values())

    with open(STAGING_DIR / "dim_prestador.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["prestador_key", "nome", "sigla", "natureza_juridica"])
        for key, (nome, sigla, nat) in dim_prestador_set.items():
            writer.writerow([key, nome, sigla, nat])

    pulados = [r for r in log_rows if r["status"] != "OK"]
    print(f"\n{len(log_rows)} abas processadas, {len(pulados)} puladas.")
    if pulados:
        print("Abas puladas (revisar log_arquivos.csv):")
        for r in pulados:
            print(" ", r["arquivo"], "|", r["aba"], "|", r["status"])
    print(f"\n{len(dim_variavel_planilhas)} codigos de informacao extraidos dos cabecalhos das planilhas (fallback quando o glossario PDF nao documenta o codigo).")
    print(f"{len(dim_prestador_set)} prestadores distintos.")


if __name__ == "__main__":
    main()
