"""Caminhos usados por todos os scripts do pipeline SINISA/SNIS."""
import os
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent

# Pasta com os dados brutos baixados do portal SINISA/SNIS (planilhas + CSVs).
# Configurável via variável de ambiente para quem clonar o repo e apontar
# para sua própria cópia dos arquivos (eles não são versionados, ver README).
RAW_DIR = Path(
    os.environ.get(
        "SINISA_RAW_DIR",
        "/Users/fredericodelfino/Documents/BI Saneamento/SINISA SINIS/Dados",
    )
)

GLOSSARIO_DIR = PROJECT_DIR / "glossario"
STAGING_DIR = PROJECT_DIR / "data" / "staging"
DB_PATH = PROJECT_DIR / "db" / "sinisa_snis.sqlite"
CACHE_IBGE_MUNICIPIOS = (
    PROJECT_DIR.parent / "cache_ibge" / "municipios.json"
)

STAGING_DIR.mkdir(parents=True, exist_ok=True)
