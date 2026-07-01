"""
Extrai o glossario de variaveis dos 2 PDFs oficiais do SINISA (Agua e Esgoto).

Cada PDF segue o padrao (confirmado manualmente em ambos):
    <CODIGO> - <Nome do campo>
    <Descricao (pode ter varias linhas)>
    Bloco: <Categoria>

Cobre apenas os codigos CAD/GTA/GTE/GFI/COE/DFE (dados de "Informacoes").
Os codigos de indicadores (IAG/IFA/IES/IFE) nao tem glossario em PDF -- eles
sao extraidos direto das planilhas em 03_parse_sinisa_xlsx.py.

Saida: glossario/dim_variavel_glossario.csv
"""
import csv
import re
import sys
import unicodedata

import pdfplumber

from config import GLOSSARIO_DIR

PDFS = [
    ("agua", GLOSSARIO_DIR / "GLOSSARIO_INFORMACOES_SINISA_AGUA_LOCAIS.pdf"),
    ("esgoto", GLOSSARIO_DIR / "GlossrioInformaes_ESGOTO_2024-2.pdf"),
]

FOOTER_RE = re.compile(
    r"Minist[ée]rio das Cidades P[áa]gina \d+ de \d+ Emitido em: \d{2}/\d{2}/\d{4}"
)
HEADER_RE = re.compile(r"^SINISA - Sistema Nacional de Informa[çc][õo]es em Saneamento B[áa]sico$", re.MULTILINE)

# Entrada: CODIGO - Nome \n Descricao (1+ linhas) \n Bloco: Categoria
# \n Referencia: ... (opcional) \n Unidade: ... (opcional)
ENTRY_RE = re.compile(
    r"(?P<codigo>[A-Z]{2,4}\d{3,4}[A-Z]?)\s*-\s*(?P<nome>[^\n]+)\n"
    r"(?P<descricao>.*?)"
    r"\n?Bloco:[ \t]*(?P<bloco>[^\n]*)\n*"
    r"(?:Refer[êe]ncia:[ \t]*(?P<referencia>[^\n]+)\n*)?"
    r"(?:Unidade:[ \t]*(?P<unidade>[^\n]+)\n*)?"
    r"(?=[A-Z]{2,4}\d{3,4}[A-Z]?\s*-|\Z)",
    re.DOTALL,
)


# Linhas de titulo de secao (ex.: "Captacao superficial de agua (captacao...)")
# aparecem sozinhas entre uma entrada e a proxima, e "engolem" o codigo
# seguinte no parser se nao forem removidas antes. A variacao de redacao
# dentro dos parenteses (plural/singular, truncamento, ate parafrases) e
# grande demais para casar por texto -- o sinal estrutural confiavel e outro:
# toda entrada real termina em "Bloco:"/"Referencia:"/"Unidade:" antes do
# proximo codigo, entao qualquer linha solta que anteceda diretamente uma
# linha "CODIGO - ..." (sem passar por Bloco antes) e sempre um titulo de
# secao, nunca descricao de campo.
CODE_LINE_RE = re.compile(r"^[A-Z]{2,4}\d{3,4}[A-Z]?\s*-")
META_LINE_RE = re.compile(r"^(Bloco|Refer[êe]ncia|Unidade):")


def strip_section_titles(text):
    lines = text.split("\n")
    kept = []
    for i, line in enumerate(lines):
        is_next_code = i + 1 < len(lines) and CODE_LINE_RE.match(lines[i + 1])
        is_filler = (
            is_next_code
            and line.strip()
            and not CODE_LINE_RE.match(line)
            and not META_LINE_RE.match(line)
        )
        if is_filler:
            continue
        kept.append(line)
    return "\n".join(kept)


def extract_pdf_text(path):
    with pdfplumber.open(path) as pdf:
        pages = [p.extract_text() or "" for p in pdf.pages]
    full = "\n".join(pages)
    full = FOOTER_RE.sub("", full)
    full = HEADER_RE.sub("", full)
    full = strip_section_titles(full)
    return full


def parse_entries(text, modulo):
    rows = []
    for m in ENTRY_RE.finditer(text):
        codigo = m.group("codigo").strip()
        nome = " ".join(m.group("nome").split())
        descricao = " ".join(m.group("descricao").split())
        bloco = " ".join(m.group("bloco").split()).rstrip(" |")
        referencia = m.group("referencia")
        unidade = m.group("unidade")
        rows.append(
            {
                "modulo": modulo,
                "codigo_variavel": codigo,
                "nome": nome,
                "descricao": descricao if descricao else nome,
                "bloco": bloco,
                "unidade": " ".join(unidade.split()).rstrip(" |") if unidade else "",
                "referencia_snis": " ".join(referencia.split()).rstrip(" |") if referencia else "",
                "tipo": "informacao",
                "fonte": "SINISA",
            }
        )
    return rows


def main():
    all_rows = []
    for modulo, path in PDFS:
        if not path.exists():
            print(f"[ERRO] PDF nao encontrado: {path}", file=sys.stderr)
            sys.exit(1)
        text = extract_pdf_text(path)
        rows = parse_entries(text, modulo)
        print(f"{path.name}: {len(rows)} codigos extraidos")
        all_rows.extend(rows)

    # duplicidade de codigo dentro do mesmo modulo: o glossario reusa alguns
    # codigos genericos (ex. "GTA2200 - Codigo") em blocos/subsecoes diferentes
    # (ex. uma unidade de captacao superficial e outra subterranea). Isso e
    # uma ambiguidade do documento fonte, nao um bug do parser -- mantemos
    # so a 1a ocorrencia aqui e listamos as demais para conferencia manual.
    seen = set()
    deduped = []
    duplicados = []
    for r in all_rows:
        key = (r["modulo"], r["codigo_variavel"])
        if key in seen:
            duplicados.append(r)
            continue
        seen.add(key)
        deduped.append(r)

    out_path = GLOSSARIO_DIR / "dim_variavel_glossario.csv"
    fieldnames = ["modulo", "codigo_variavel", "nome", "descricao", "bloco", "unidade", "referencia_snis", "tipo", "fonte"]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(deduped)

    if duplicados:
        dup_path = GLOSSARIO_DIR / "dim_variavel_glossario_duplicados.csv"
        with open(dup_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(duplicados)
        print(f"[AVISO] {len(duplicados)} codigos duplicados dentro do mesmo modulo (glossario original ambiguo) -> {dup_path}")

    print(f"\nTotal: {len(deduped)} variaveis unicas gravadas em {out_path}")

    # amostra para conferencia manual
    print("\n--- amostra (5 primeiras e 5 ultimas) ---")
    for r in deduped[:5] + deduped[-5:]:
        print(f"[{r['modulo']}] {r['codigo_variavel']} - {r['nome']} | Bloco: {r['bloco']}")


if __name__ == "__main__":
    main()
