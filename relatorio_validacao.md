# Relatorio de validacao

## Contagem de linhas por tabela

- `dim_municipio`: 5,571 linhas
- `dim_territorio`: 34 linhas
- `dim_prestador`: 4,202 linhas
- `dim_variavel`: 990 linhas
- `dim_unidade`: 15,637 linhas
- `fato_valor_municipio`: 14,935,759 linhas
- `fato_valor_prestador`: 2,024,089 linhas
- `fato_valor_territorio`: 19,931 linhas
- `fato_valor_unidade`: 200,637 linhas

## Variaveis sem documentacao (nome/descricao vazios): 0


## Chaves duplicadas em fato_valor_municipio: 13,284 grupos

A grande maioria e' repeticao EXATA do mesmo valor: o bloco 'Dados Gerais' (codigos como CAD0002/CAD0003/CAD0005/CAD0006/DFE0001-3) se repete em varios arquivos-fonte do mesmo escopo (ex. Indicadores + 2 planilhas de Informacoes), entao o mesmo fato acaba gravado mais de uma vez -- inofensivo para consultas com `SELECT DISTINCT` ou `MAX()`, mas somar `valor_num` sem agrupar infla o total.

Grupos com VALOR DIVERGENTE entre as repeticoes (nao apenas repeticao identica), por codigo:

- `CAD2005`: 4,202 grupos divergentes
- `CAD2006`: 3,485 grupos divergentes
- `CAD2105`: 2,842 grupos divergentes
- `CAD2106`: 2,699 grupos divergentes
- `CAD0002`: 56 grupos divergentes

Inspecionado manualmente: `CAD2005`/`CAD2006`/`CAD2105`/`CAD2106` (datas de inicio/fim da prestacao) divergem so no FORMATO (ex. `04/02/1999` vs `1999-02-04 00:00:00`), mesma data -- artefato de como cada arquivo fonte grava a celula de data no Excel, nao um conflito real. `CAD0002` teve 56 grupos divergentes, amostra nao revelou conflito de conteudo (provavel diferenca de espacos); vale conferir se for usar esse campo para segmentacao fina.

## Codigos de municipio (6 digitos, SNIS legado) nao resolvidos: 0


## Divergencia de cobertura entre escopo 'base_municipal' e 'locais_regionais' (SINISA)

Contagem de `(ano, modulo)` com numero de municipios distintos em cada recorte -- diferencas grandes merecem checagem manual (ver README, 'Riscos').

- ano=2023 modulo=agua escopo=BM: 5,241 municipios
- ano=2023 modulo=agua escopo=LR: 5,284 municipios
- ano=2023 modulo=esgoto escopo=BM: 4,249 municipios
- ano=2023 modulo=esgoto escopo=LR: 4,292 municipios
- ano=2024 modulo=agua escopo=BM: 5,144 municipios
- ano=2024 modulo=agua escopo=LR: 5,144 municipios
- ano=2024 modulo=esgoto escopo=BM: 3,903 municipios
- ano=2024 modulo=esgoto escopo=LR: 3,947 municipios

## Cobertura temporal por fonte

- L: 1995-2022 (28 anos distintos)
- S: 2023-2024 (2 anos distintos)

## Checagem pontual (Belo Horizonte, cod_ibge=3106200)

- (2023, 'agua', 'IAG0001', 'BM', 95.66)
- (2023, 'agua', 'IAG0001', 'LR', 95.66)
- (2024, 'agua', 'IAG0001', 'BM', 98.57)
- (2024, 'agua', 'IAG0001', 'LR', 98.57)
