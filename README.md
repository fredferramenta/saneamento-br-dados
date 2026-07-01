# Base SQL — SINISA + SNIS (Água e Esgoto)

Banco SQLite unico e indexado por municipio (codigo IBGE) e ano, consolidando:

- **SINISA** (Sistema Nacional de Informacoes em Saneamento Basico), anos de referencia **2023 e 2024** — formato atual, vigente a partir de agora.
- **SNIS** (Sistema Nacional de Informacoes sobre Saneamento), serie historica **1995-2022** — formato antigo, que o SINISA substituiu.

O modelo segue o formato **novo** (SINISA) como padrao para atualizacoes futuras; os dados do SNIS antigo entram como uma fonte separada e claramente identificada (`fonte='SNIS_LEGADO'`, codigos no formato antigo `AG/ES/FN/BL/POP_*`), sem alterar nenhum codigo original. Para consultar serie historica continua (1995-2024) sem se preocupar com qual vocabulario vale em qual ano, ha uma camada de correspondencia curada manualmente — ver "Serie historica continua (crosswalk)" abaixo.

## Uso rapido

```bash
sqlite3 db/sinisa_snis.sqlite
```

```sql
-- serie historica CONTINUA 1995-2024 de um municipio, sem se preocupar com o
-- codigo antigo x novo -- a view escolhe sozinha o codigo certo por ano
SELECT ano, valor_num, fonte
FROM vw_serie_historica
WHERE cod_ibge = 3106200  -- Belo Horizonte
  AND codigo_canonico = 'pop_atendida_agua'
ORDER BY ano;

-- mesma consulta, mas direto na tabela de fato (sem a view), so' 2023-2024 (SINISA)
SELECT cod_ibge, ano, agua_DFE0001 AS populacao_total
FROM vw_agua_base_municipal
WHERE cod_ibge = 3106200
ORDER BY ano;
```

Numeros do banco atual: 5.571 municipios, 34 territorios (UF/macrorregiao/Brasil), 3.858 prestadores, 873 variaveis documentadas, ~13,2M linhas em `fato_valor_municipio`, ~2M em `fato_valor_prestador`. Cobertura temporal: SNIS 1995-2022, SINISA 2023-2024. Arquivo final: ~1,18 GB (ver "Tamanho do banco e distribuicao").

**So' dados brutos, sem indicadores calculados.** Por decisao consciente, este banco carrega apenas os codigos de **informacao** (`CAD/GTA/GTE/GFI/COE/DFE`) -- os codigos de **indicador** (`IAG/IFA/IES/IFE/IFB`, ex. "% de atendimento com agua") sao formulas aplicadas em cima dessa mesma informacao bruta, e guardar os dois seria redundante. Quem precisar do indicador pronto recalcula a partir da informacao (a formula de cada indicador esta descrita no glossario oficial do SINISA) ou comenta o bloco de exclusao em `03_parse_sinisa_xlsx.py` (procurar por "PULADO (indicador").

## Como foi construido

Pipeline em `scripts/`, cada etapa gera CSVs intermediarios em `data/staging/` (nao versionados) e o passo final grava `db/sinisa_snis.sqlite` (este sim, versionado):

| Script | O que faz |
|---|---|
| `01_parse_glossario.py` | Extrai os 557 codigos (315 agua + 242 esgoto) dos 2 PDFs de glossario oficiais do SINISA (`CAD`/`GTA`/`GTE`/`GFI`/`COE`/`DFE`), validado 100% contra o texto bruto dos PDFs. |
| `02_load_dim_municipio.py` | Carrega os 5.571 municipios do IBGE (`cache_ibge/municipios.json`, ja presente no repo pai) — fonte de verdade para nome/UF/regiao. |
| `03_parse_sinisa_xlsx.py` | Le as 42 planilhas do SINISA (2023/2024, agua/esgoto), detecta o cabecalho de cada aba dinamicamente e despivota tudo para formato longo. |
| `04_parse_snis_legado.py` | Le os 4 CSVs do SNIS 1995-2022 (UTF-16LE), tambem despivotados para formato longo. |
| `05_build_sqlite.py` | Monta o schema, carrega dimensoes e fatos, cria indices e as views largas de conveniencia. |
| `06_validar.py` | Roda checagens de qualidade e escreve `relatorio_validacao.md`. |
| `07_criar_crosswalk.py` | Le `glossario/crosswalk_snis_sinisa.csv` e cria `dim_variavel_canonica` + `vw_serie_historica` (ver secao abaixo). Roda em segundos direto no banco ja pronto, sem precisar refazer `03`-`06`. |

Para atualizar com um novo ano do SINISA: adicionar as planilhas em `data/raw/` (ou apontar `SINISA_RAW_DIR`), rodar `03` → `05` → `06`. Nenhuma migracao de schema e necessaria — novas variaveis ou anos sao apenas novas linhas de fato.

## Modelo de dados

Normalizado (fato + dimensao de variavel) em vez de uma tabela larga por variavel. Motivo: cada modulo tem 90-450 variaveis que crescem a cada ano (os proprios glossarios ja anunciam colunas futuras, ex. "Previsao de coleta: a partir de 2025") — uma tabela larga exigiria alterar o schema a cada atualizacao; no modelo normalizado, uma variavel nova e' so uma linha em `dim_variavel` + linhas em `fato_valor_*`.

### Dimensoes

- **`dim_municipio`** — `cod_ibge` (PK, 7 digitos), nome, UF, regiao, mesorregiao, microrregiao.
- **`dim_territorio`** — UF / macrorregiao / Brasil, para o recorte consolidado.
- **`dim_prestador`** — `id_prestador` sintetico, nome, sigla, natureza juridica. Chave natural = `nome do prestador + sigla` (nao ha codigo numerico estavel de prestador nas planilhas novas do SINISA).
- **`dim_variavel`** — chave `(fonte, modulo, codigo_variavel)`. `fonte` e' `SINISA` ou `SNIS_LEGADO` (por extenso aqui, ja' que `dim_variavel` tem so' 990 linhas — sem custo de espaco). Enriquecida com nome/descricao/bloco/unidade a partir do glossario PDF (codigos `CAD/GTA/GTE/GFI/COE/DFE`), do cabecalho da propria planilha (codigos de indicador `IAG/IFA/IES/IFE/IFB`, que nao tem glossario em PDF) ou do CSV legado do SNIS. Coluna `documentado=0` sinaliza os poucos codigos usados nos dados mas nao encontrados em nenhuma dessas 3 fontes (ver `relatorio_validacao.md`).

### Fatos (grao explicito — nao fundimos graos diferentes numa unica tabela)

Nas tabelas de fato (milhoes de linhas), `fonte_variavel` e `escopo` vem em **codigo curto** — nas dimensoes (poucas linhas) ficam por extenso. Mapas:

- `fonte_variavel`: `S` = SINISA, `L` = SNIS_LEGADO.
- `escopo`: `BM` = base_municipal, `LR` = locais_regionais, `SD` = snis_desagregado, `SA` = snis_agregado, `UF` = uf_mr_br.

- **`fato_valor_municipio`** — grao `(cod_ibge, id_prestador, ano, modulo, codigo_variavel, fonte_variavel, escopo)`. Cobre os recortes SINISA "Base Municipal" (`BM`) e "Locais + Regionais" (`LR` — ver "Riscos") e o SNIS "Desagregado" (`SD`).
- **`fato_valor_prestador`** — grao por prestador, sem municipio (ex.: Indicadores de Balanco Patrimonial no SINISA `LR`, e o CSV "Agregado" do SNIS `SA` — onde um prestador regional aparece em 1 unica linha mesmo atendendo dezenas de municipios).
- **`fato_valor_territorio`** — grao UF/Macrorregiao/Brasil (`UF`).
- **`fato_valor_unidade`** (+ `dim_unidade`) — grao por unidade fisica (Estacao de Tratamento de Agua/Esgoto), ja que um municipio pode ter varias.

Todo valor fica em `valor_num` (REAL) ou `valor_texto` (TEXT), nunca os dois — o tipo depende do que a celula original continha.

### Views largas de conveniencia

Para facilitar consultas exploratorias sem escrever `JOIN`/`PIVOT` manual, ha 8 views geradas dinamicamente (uma coluna por variavel, prefixada `agua_`/`esgoto_`) a partir do conteudo real de `dim_variavel`:

`vw_agua_base_municipal`, `vw_esgoto_base_municipal`, `vw_agua_locais_regionais`, `vw_esgoto_locais_regionais`, `vw_agua_territorio`, `vw_esgoto_territorio`, `vw_agua_balanco_prestador`, `vw_esgoto_balanco_prestador`.

Exemplo:
```sql
SELECT cod_ibge, ano, agua_DFE0001 AS populacao_total
FROM vw_agua_base_municipal
WHERE cod_ibge = 3106200 -- Belo Horizonte
ORDER BY ano;
```

### Serie historica continua (crosswalk SNIS <-> SINISA)

O SNIS (1995-2022) e o SINISA (2023-2024) usam vocabularios de codigo diferentes para o mesmo conceito -- ex. "populacao atendida com agua" e' `AG001` no SNIS e `GTA0019` no SINISA. Nao existe crosswalk oficial publicado, mas para os indicadores operacionais mais usados (populacao atendida, volumes de agua/esgoto, ligacoes ativas, extensao de rede) fizemos a correspondencia manualmente -- conferindo que os nomes batem e que os valores tem ordem de grandeza compativel no municipio de teste antes de incluir no mapeamento.

Isso vira uma tabela `dim_variavel_canonica` (o mapa) e uma view `vw_serie_historica` que junta os dois lados automaticamente, **sem alterar nenhum `codigo_variavel` original** nas tabelas de fato -- e' so' uma camada de leitura por cima:

```sql
SELECT ano, valor_num, fonte
FROM vw_serie_historica
WHERE cod_ibge = 3106200 AND codigo_canonico = 'vol_esgoto_tratado'
ORDER BY ano;
```

Codigos canonicos disponiveis hoje (10, todos operacionais): `pop_total_municipio`, `pop_atendida_agua`, `pop_atendida_esgoto`, `vol_agua_produzido`, `vol_esgoto_coletado`, `vol_esgoto_tratado`, `ligacoes_ativas_agua`, `ligacoes_ativas_esgoto`, `extensao_rede_agua`, `extensao_rede_esgoto`.

**Para adicionar mais um par:** abra `glossario/crosswalk_snis_sinisa.csv`, adicione uma linha (`codigo_canonico`, `nome_canonico`, `modulo`, `codigo_legado`, `codigo_sinisa`, `observacao`) e rode `python3 scripts/07_criar_crosswalk.py` -- leva segundos, roda direto no banco ja pronto, nao precisa refazer o pipeline inteiro. So' inclua um par depois de conferir manualmente que os nomes e os valores fazem sentido juntos (como descrito na `observacao` de cada linha existente) -- nao adicionamos pares so' por similaridade de nome sem checar os numeros.

**Limite:** isso cobre so' os indicadores que ja mapeamos (10, focados no operacional). Ainda nao ha correspondencia para o restante das ~550 variaveis de cada lado (financeiro detalhado, qualidade da agua, cadastro etc.) -- essas continuam exigindo consulta direta a `fato_valor_municipio` com o codigo de cada fonte separadamente.

## Tamanho do banco e distribuicao

A primeira versao deste banco saiu com **2,16 GB** — maior do que devia. Medindo com `dbstat`, achei 2 causas concretas e corrigi as duas:

1. **Indice sobre `escopo` custava 393 MB sozinho** — mais que qualquer outro indice do banco — para indexar uma coluna de baixissima cardinalidade (3-5 valores repetidos em 15 milhoes de linhas). Removido; o ganho de seletividade era proximo de zero.
2. **`fonte_variavel` e `escopo` guardados por extenso** (`"locais_regionais"`, `"SNIS_LEGADO"`...) em toda linha de fato. Substituidos por codigos curtos (`S`/`L`, `BM`/`LR`/`SD`/`SA`/`UF` — mapa na secao "Modelo de dados") nas tabelas de fato, mantendo o nome por extenso nas dimensoes (que tem poucas linhas, sem custo).
3. Um `CREATE TABLE ... SELECT DISTINCT` removeu linhas de **duplicata exata** (o achado do bloco "Dados Gerais" descrito abaixo) antes de gerar os indices finais.
4. Os codigos de **indicador** (`IAG/IFA/IES/IFE/IFB`) deixaram de ser carregados -- sao calculados a partir da informacao bruta ja presente no banco, guardar os dois seria redundante (decisao do usuario, ver "Uso rapido").

Resultado: **1,18 GB** (46% menor que a primeira versao), com os mesmos dados de informacao bruta e as mesmas consultas funcionando. Isso e' bem feito agora, mas e' importante ser honesto sobre o limite real: **mesmo otimizado, um arquivo de ~13 milhoes de linhas de dado granular nao cabe no limite de 100 MB por arquivo do git** — isso nao e' falta de otimizacao, e' o tamanho real de 28 anos de serie historica por municipio. Por isso o `.sqlite` final vai como **asset de Release do GitHub** (limite de 2 GB por arquivo, fora do limite de tamanho de blob do git), nao commitado direto no repositorio — o repositorio git em si fica leve (so' codigo + glossario + documentacao).

## Riscos e limites conhecidos (leia antes de usar para serie historica)

- **Sem crosswalk oficial SNIS → SINISA para a maioria das variaveis.** Os codigos antigos (`AG001`, `ES005`...) ficam com `fonte='SNIS_LEGADO'`, separados dos codigos novos (`GTA`, `GTE`...) nas tabelas de fato — nenhum codigo original foi alterado. Para os ~10 indicadores operacionais mais usados ja existe uma correspondencia curada manualmente (`vw_serie_historica`, ver secao acima); para o restante das ~550 variaveis de cada lado (financeiro detalhado, qualidade, cadastro), comparar 1995-2022 com 2023+ ainda exige mapear manualmente — nao fazemos correspondencia automatica por similaridade de nome, que arrisca juntar coisas que nao sao o mesmo conceito. Alguns campos do glossario SINISA citam a correspondencia antiga no campo `referencia_snis` (ex. "Similar a GE018 do SNIS"), bom ponto de partida para expandir o crosswalk.
- **`base_municipal` x `locais_regionais` nao sao identicos.** Ambos tem grao municipio e replicam o prestador regional por municipio atendido, mas a contagem de municipios distintos difere um pouco entre os dois recortes no mesmo ano/modulo (ex.: 2023 agua: 5.241 vs 5.284). Ver `relatorio_validacao.md` para a divergencia exata por ano/modulo. Tratamos como `escopo` distinto de proposito, sem forcar uniao.
- **Heterogeneidade de unidade monetaria no Balanco Patrimonial** (achado replicado dos scripts anteriores do projeto, `process_balanco.py`): parte dos prestadores reporta em R$ mil, outra parte em R$ direto. Este pipeline **nao aplica** a heuristica de correcao — os valores de Balanco estao como no arquivo original.
- **Campos do bloco "Dados Gerais" repetidos entre arquivos-fonte.** Codigos como `CAD0002`/`CAD0003`/`CAD0005`/`CAD0006`/`DFE0001-3` aparecem em varias planilhas diferentes do mesmo escopo (ex.: Indicadores + 2 planilhas de Informacoes de um mesmo modulo/ano), entao a mesma linha de fato aparecia mais de uma vez. As repeticoes com valor **identico** ja' foram removidas na carga (`05_build_sqlite.py`, ~675 mil linhas). Sobraram **13.284 grupos com valor divergente** entre repeticoes (ver `relatorio_validacao.md`): os campos de data `CAD2005/2006/2105/2106` divergem só no formato de serializacao (`04/02/1999` vs `1999-02-04 00:00:00`, mesma data), e 56 grupos de `CAD0002` divergem por motivo nao identificado (baixo risco, mas vale conferir antes de usar esse campo para segmentacao fina).
- **Defeito confirmado em 2 planilhas-fonte: `cod_IBGE` sequencial, nao o codigo real.** `SINISA_AGUA_Informacoes_Administrativo e Financeiro_Prestadores locais e regionais_2023.xlsx` e `SINISA_AGUA_Informacoes_Gestao Tecnica Agua_Prestadores locais e regionais_2023.xlsx` trazem a coluna `cod_IBGE` como uma sequencia incremental (110002, 110003, 110004...) em vez do codigo real (Ariquemes deveria ser `1100023`, nao `110002`) — o nome do municipio na coluna ao lado esta correto, so' o codigo esta errado. Resultado: **nao ha dados de agua/2023/`locais_regionais` em `fato_valor_municipio`** (5.241 linhas de cod_ibge invalido descartadas, listadas em `data/staging/sinisa_cod_ibge_invalidos.csv`) — a mesma informacao para 2023 existe via escopo `base_municipal`. Nao tentamos recuperar por match de nome de municipio (risco de erro maior que o beneficio).
- **Titulo do modulo as vezes errado na propria planilha fonte**: 1 arquivo (`SINISA_ESGOTO_Indicadores_UF_MR_BR_2024.xlsx`) tem o titulo "Modulo Abastecimento de Agua" mas e' de fato esgoto (confirmado pelos codigos de variavel `IES`/`IFE`). O pipeline detecta o modulo pelo prefixo do codigo quando ele diverge do titulo (log em `data/staging/log_arquivos.csv`, procurar por "AVISO").
- **Tabelas de importacao/exportacao bilateral de agua/esgoto bruto entre prestadores** (poucas dezenas de linhas cada) foram deliberadamente deixadas de fora — grao de "aresta" entre dois municipios/prestadores, nao cabe no modelo atual. Candidatas a uma extensao futura.
- **`dim_prestador` nao une nomes entre SINISA e SNIS legado**: a mesma empresa (ex. COPASA) pode ter grafias ligeiramente diferentes nas duas fontes; nao fizemos matching difuso, entao pode haver 2 `id_prestador` para a mesma empresa real.
- **Nomes genericos de prestador colapsam entidades diferentes em 1 so `id_prestador`.** A chave natural de `dim_prestador` e' `nome + sigla`, mas centenas de municipios tem seu proprio servico autonomo local com o **mesmo nome generico** — ex. `id_prestador` da "Serviço Autônomo de Água e Esgoto / SAAE" reune **247 municipios diferentes**, que nao sao a mesma empresa. Isso e' inofensivo em `fato_valor_municipio` (o `cod_ibge` ja' desambigua na propria linha), mas em `fato_valor_prestador`/`vw_*_balanco_prestador` **nao agregue por `id_prestador` sozinho** sem checar tambem o municipio/UF, ou vai misturar dados de dezenas de empresas distintas. Nomes genericos conhecidos: SAAE, DAE, SAE e variantes.

## Fontes originais

- Planilhas e CSVs: pasta `SINISA SINIS/Dados/` (pasta-irma deste projeto).
- Glossarios oficiais (copiados para `glossario/`): `GLOSSARIO_INFORMACOES_SINISA_AGUA_LOCAIS.pdf`, `GlossrioInformaes_ESGOTO_2024-2.pdf` — Ministerio das Cidades / SINISA.
- Municipios IBGE: `cache_ibge/municipios.json` (API de localidades do IBGE).
