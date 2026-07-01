# Relatorio de validacao

## Contagem de linhas por tabela

- `dim_municipio`: 5,571 linhas
- `dim_territorio`: 34 linhas
- `dim_prestador`: 3,858 linhas
- `dim_variavel`: 873 linhas
- `dim_unidade`: 15,637 linhas
- `fato_valor_municipio`: 13,247,285 linhas
- `fato_valor_prestador`: 2,018,629 linhas
- `fato_valor_territorio`: 13,529 linhas
- `fato_valor_unidade`: 200,637 linhas

## Variaveis sem documentacao (nome/descricao vazios): 0


## Chaves duplicadas em fato_valor_municipio: 13,228 grupos

A grande maioria e' repeticao EXATA do mesmo valor: o bloco 'Dados Gerais' (codigos como CAD0002/CAD0003/CAD0005/CAD0006/DFE0001-3) se repete em varios arquivos-fonte do mesmo escopo (ex. Indicadores + 2 planilhas de Informacoes), entao o mesmo fato acaba gravado mais de uma vez -- inofensivo para consultas com `SELECT DISTINCT` ou `MAX()`, mas somar `valor_num` sem agrupar infla o total.

Grupos com VALOR DIVERGENTE entre as repeticoes (nao apenas repeticao identica), por codigo:

- `CAD2005`: 4,202 grupos divergentes
- `CAD2006`: 3,485 grupos divergentes
- `CAD2105`: 2,842 grupos divergentes
- `CAD2106`: 2,699 grupos divergentes

Inspecionado manualmente: `CAD2005`/`CAD2006`/`CAD2105`/`CAD2106` (datas de inicio/fim da prestacao) divergem so no FORMATO (ex. `04/02/1999` vs `1999-02-04 00:00:00`), mesma data -- artefato de como cada arquivo fonte grava a celula de data no Excel, nao um conflito real. `CAD0002` teve 56 grupos divergentes, amostra nao revelou conflito de conteudo (provavel diferenca de espacos); vale conferir se for usar esse campo para segmentacao fina.

## Codigos de municipio invalidos rejeitados na carga do SINISA: 5241

Ver `data/staging/sinisa_cod_ibge_invalidos.csv`. Confirmado manualmente: defeito nas planilhas 'SINISA_AGUA_Informacoes_Administrativo e Financeiro_Prestadores locais e regionais_2023.xlsx' e 'SINISA_AGUA_Informacoes_Gestao Tecnica Agua_Prestadores locais e regionais_2023.xlsx' -- a coluna cod_IBGE traz uma sequencia incremental (110002, 110003, 110004...) em vez do codigo IBGE real (o nome do municipio ao lado esta correto). Por isso nao ha dados de agua/2023/locais_regionais em fato_valor_municipio -- a mesma informacao existe via escopo base_municipal do mesmo ano.


## Codigos de municipio (6 digitos, SNIS legado) nao resolvidos: 0


## Divergencia de cobertura entre escopo 'base_municipal' e 'locais_regionais' (SINISA)

Contagem de `(ano, modulo)` com numero de municipios distintos em cada recorte -- diferencas grandes merecem checagem manual (ver README, 'Riscos').

- ano=2023 modulo=agua escopo=BM: 5,241 municipios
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

- (2023, 'esgoto', 'DFE0001', 'BM', 2338667.0)
- (2023, 'agua', 'DFE0001', 'BM', 2338667.0)
- (2023, 'esgoto', 'DFE0001', 'LR', 2338667.0)
- (2024, 'esgoto', 'DFE0001', 'BM', 2416339.0)
- (2024, 'agua', 'DFE0001', 'BM', 2416339.0)
- (2024, 'esgoto', 'DFE0001', 'LR', 2416339.0)
- (2024, 'agua', 'DFE0001', 'LR', 2416339.0)
