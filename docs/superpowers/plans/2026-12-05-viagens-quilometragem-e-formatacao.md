# Melhorias de viagens, quilometragem e apresentação — Plano de implementação

> **Para execução:** seguir este plano por etapas e validar cada etapa antes de avançar. Não executar `git add`, `git commit` ou `git push` sem autorização.

**Objetivo:** calcular e mostrar a distância prevista antes de salvar viagens, remover a coleta de hodômetro no fluxo de viagem e controlar a quilometragem estimada dos veículos com histórico de correções administrativas.

**Arquitetura:** reutilizar `viagem.routing.calculate_route` e o `RotaCache` existente para pré-visualizar e confirmar as rotas no servidor. Manter os campos históricos de hodômetro e distância, usando um marcador de conclusão criado somente no novo fluxo para separar viagens antigas das novas na soma da quilometragem. Calcular os indicadores do veículo a partir da quilometragem inicial, das rotas concluídas após a implantação e da correção administrativa mais recente.

**Tecnologias:** Django 6, SQLite existente, Leaflet já carregado no projeto, JavaScript sem dependências adicionais e templates Gentelella.

**Especificação:** solicitação do usuário anexada em `C:\Users\Maria Luiza\.codex\attachments\2077ade9-edbc-49df-bf9a-787a1719949a\Texto colado.txt`.

## Abordagens consideradas

- **Chamar OpenRouteService diretamente pelo navegador:** descartada porque exporia credencial e confiaria no cálculo do cliente.
- **Somar as viagens concluídas existentes ao valor atual do veículo:** descartada porque viagens históricas podem já estar incluídas na leitura registrada e seriam contadas duas vezes.
- **Prévia e confirmação da rota no servidor; baseline do veículo preservado; viagens novas identificadas por timestamp de conclusão; totais derivados e correções auditadas:** recomendada. Usa o cache já existente, mantém a API key no servidor e distingue registros antigos sem backfill arriscado.
- **Converter modelos financeiros e quilogramas armazenados:** descartada. A interface pode formatar valores e converter kg/t sem migrações destrutivas ou mudanças de precisão nos registros.

## Restrições globais

- Preservar os endpoints, o POST, `driving-hgv`, a geocodificação, o cache, a variável `OPENROUTESERVICE_API_KEY`, a política de referência e as atribuições atuais dos serviços de mapas.
- Validar tokens de cidade e calcular/confirmar a rota no servidor; nunca confiar na distância enviada pelo navegador.
- Não apagar nem reescrever registros históricos de viagens, hodômetros, veículos ou finanças.
- Manter os funcionários limitados ao próprio veículo e às próprias viagens; correções de quilometragem e cargas financeiras permanecem administrativas.
- Não adicionar GPS, rastreamento, novos serviços pagos ou dependências desnecessárias.
- Manter pesos e capacidades armazenados em quilogramas; converter somente a apresentação e a entrada da interface para toneladas, após confirmar essa unidade nos dados existentes.
- Não alterar arquivos não relacionados nem descartar mudanças que já existam no workspace.

## Foco de revisão

- Uma resposta de rota antiga não deve substituir a seleção atual de cidades — testar mudança rápida de origem/destino e cancelamento de requisições anteriores.
- Funcionário não pode chamar o endpoint de prévia nem corrigir quilometragem por URL ou POST direto — testar permissões no backend.
- Viagens concluídas antes da implantação não podem voltar a ser somadas — manter seu marcador de conclusão novo nulo e testar valores de veículo existentes após a migration.
- Recalcular a rota, repetir a conclusão ou excluir uma viagem não pode duplicar nem deixar quilometragem rodada desatualizada — testar repetição, edição de rota e exclusão.
- Valores em toneladas exibidos em formulários devem voltar a quilogramas corretamente, sem conversão dupla, e moeda deve usar vírgula decimal e agrupamento brasileiro.

## Etapas

### Etapa 1 — Prévia de rota no formulário de viagem

**Arquivos:** `viagem/views.py`, `viagem/urls.py`, `viagem/forms.py`, `viagem/templates/viagem/viagem_form.html`, `controle_frota/static/js/viagem-autocomplete.js`, novo `controle_frota/static/js/viagem-form-mapa.js` e `controle_frota/static/css/viagem-mapa.css`.

- Criar endpoint administrativo POST para prévia de rota; receber os tokens assinados de origem/destino, resolver as coordenadas no servidor e chamar `calculate_route`, aproveitando o cache existente.
- Disparar a prévia assim que as duas cidades tiverem seleções válidas, sem botão. `calculate_route` deve devolver uma rota em cache mesmo com a API indisponível; quando não houver cache, falha deve manter os valores preenchidos e permitir nova tentativa.
- Na gravação final de cadastro/edição, recalcular ou obter a rota pelo cache no servidor, associá-la à viagem e rejeitar a gravação se cidades ou rota não forem válidas. A distância apresentada será uma saída somente para leitura, não um valor confiado do POST.
- Montar o mapa ao lado do formulário existente. Ao selecionar uma sugestão municipal válida, atualizar percurso, marcadores e distância prevista; ao editar texto, invalidar o token e limpar a prévia até uma nova seleção válida.
- Debounce, abortar a requisição anterior e conferir um identificador crescente da solicitação antes de atualizar o mapa. Mostrar estado de carregamento e erro sem alterar a rota salva.
- Preservar sugestões automáticas e o preenchimento de origem/destino invertidos para volta.
- Manter a disposição responsiva do tema Gentelella; se o servidor de rotas estiver indisponível no envio, reter os campos e mostrar o erro sem persistir uma distância estimada inexistente.
- Testes: permissão e payload do endpoint; rota retorna distância/GeoJSON; edição usa cache; troca de cidades descarta resposta atrasada; seleção de volta continua pré-preenchida.

### Etapa 2 — Fluxo de viagem sem hodômetro e apresentação da distância

**Arquivos:** `viagem/forms.py`, `viagem/views.py`, `viagem/models.py`, `viagem/templates/viagem/viagem_detail.html`, `viagem/templates/viagem/viagem_list.html` e migrations de `viagem` se necessárias.

- Remover quilometragem de saída/chegada dos formulários de iniciar e concluir e simplificar a conclusão para a data de chegada.
- Manter `km_saida`, `km_chegada` e `distancia` no banco; não apagar nem sobrescrever os valores históricos. Para viagens com rota, exibir a previsão de `RotaCache` como distância principal e nas listas, sem apresentar `0,00 km` como se fosse distância percorrida.
- Simplificar detalhes para código, funcionário, veículo, tipo, viagem relacionada, origem, destino, datas, distância prevista, frete, despesas, resultado e status; manter o mapa ao lado e retirar o formulário permanente de origem/destino abaixo dele.
- Se uma viagem antiga não tiver rota, não inventar distância; mostrar estado não calculado e ação administrativa para tentar calcular novamente usando a origem/destino salvos.
- Testes: cadastro, início e conclusão sem campos de hodômetro; registro histórico preservado; lista e detalhe usam a mesma previsão; viagem sem rota não mostra distância inventada; retry restrito ao administrador.

### Etapa 3 — Quilometragem estimada e correções administrativas

**Arquivos:** `veiculo/models.py`, `veiculo/forms.py`, `veiculo/views.py`, `veiculo/urls.py`, `viagem/models.py`, `viagem/views.py`, novo `veiculo/services.py`, `veiculo/templates/veiculo/veiculo_form.html`, `veiculo/templates/veiculo/veiculo_detail.html`, `veiculo/templates/veiculo/veiculo_list.html`, `templates/dashboard.html`, `veiculo/tests.py`, `controle_frota/test_workflows.py` e migrations de `veiculo` e `viagem`.

- Renomear o campo atual `Veiculo.quilometragem` para `quilometragem_inicial`, preservando os valores existentes por migration de renomeação. Esses valores serão a referência inicial na implantação; nenhuma viagem concluída antiga será importada para a soma.
- Adicionar `Viagem.concluida_em`, inicialmente nulo para todos os registros. Preencher uma única vez na transição nova para concluída. Assim, apenas viagens concluídas pelo fluxo implantado entram na quilometragem do sistema; pendentes e em andamento ficam de fora. O modelo atual não tem status cancelado, portanto esta etapa não acrescenta um status novo.
- Criar histórico unificado de quilometragem com veículo, tipo de evento (correção atual ou alteração inicial), valor anterior, novo valor, horário, administrador e motivo. Corrigir a leitura atual estabelece nova referência sem mudar a quilometragem inicial nem distâncias anteriores; alterar a inicial é auditado e só muda a estimativa atual quando não existe uma referência de correção posterior.
- Calcular “rodada no sistema” como soma das distâncias previstas das viagens com `concluida_em`; calcular “atual estimada” como a última leitura corrigida mais viagens concluídas depois dela, ou inicial mais as viagens novas quando ainda não há correção. Viagens de ida e volta contam separadamente por serem registros separados.
- Usar operação atômica para concluir/corrigir e manter o cálculo idempotente. Remoção de viagem apaga sua contribuição por relacionamento; atualizar uma rota atualiza sua contribuição sem criar lançamentos duplicados.
- Mostrar leitura inicial, rodada no sistema e atual estimada a funcionário e administrador; mostrar formulário e histórico somente ao administrador. Restringir também as URLs e validar leituras não negativas, valor corrigido não inferior à quilometragem inicial e motivo obrigatório. Permitir correção abaixo da estimativa atual quando ela estiver superestimada. Ao editar a quilometragem inicial, exigir motivo e registrar o valor anterior e o novo.
- Testes: valores antigos viram somente referência; repetição não duplica; ida/volta somam separadas; sem rota não soma; correção serve de nova base; exclusão/recalculo consistentes; funcionário vê apenas seu veículo e não edita valores.

### Etapa 4 — Formatação monetária e unidades

**Arquivos:** `controle_frota/settings.py`, novo `controle_frota/templatetags/formatos.py` e `__init__.py`, `templates/partials/form_fields.html`, formulários de `viagem`, `veiculo`, `abastecimento`, `carga`, `despesa` e `manutencao`, templates de listagem/detalhe/exclusão desses módulos e `templates/dashboard.html`.

- Criar formatadores reutilizáveis para moeda e números brasileiros e aplicá-los a linhas, detalhes, totais, resultados e painéis. Manter os campos financeiros numéricos; não converter os modelos de valores para texto nem criar migration financeira.
- Mostrar `R$` junto aos controles de entrada de valores financeiros por meio do padrão de campo compartilhado.
- Apresentar quilômetros e litros com suas unidades. Como o detalhe de carga já usa `kg` e os campos atuais guardam valores numéricos nessa escala, manter kg no banco e converter entrada/saída visual de peso e capacidade para toneladas.
- Não criar campos de preço por litro ou consumo médio, pois não existem nos modelos atuais.
- Testes: `R$ 8.000,00`, `R$ 350,50`, agrupamento/decimais; km e L; conversão t↔kg em criação/edição; todas as unidades coerentes com os valores persistidos.

### Etapa 5 — Verificação integrada

**Arquivos de teste:** `viagem/tests.py`, `controle_frota/test_workflows.py`, `veiculo/tests.py`, `abastecimento/tests.py`, `carga/tests.py`, `despesa/tests.py`, `manutencao/tests.py` e testes dos formatadores.

- Completar testes para prévia em mapa, ordem e corrida assíncrona, fluxos sem hodômetro, transições de status, acumulação de quilômetros, correções, histórico, isolamento por funcionário, dinheiro, unidades e regressões dos módulos existentes.
- Executar `python manage.py check`, `python manage.py makemigrations --check --dry-run` e `python manage.py test`.
- Não usar os testes com respostas simuladas como comprovação de chamadas reais da API; a integração real de mapas já foi testada pelo usuário.

## Migrações previstas

- `viagem`: adicionar `concluida_em` anulável sem preencher viagens históricas.
- `veiculo`: renomear `quilometragem` preservando os valores e criar a tabela de correções. Não haverá backfill de viagens históricas nem alteração dos registros financeiros.

## Decisões propostas para aprovação

- Usar a quilometragem atualmente gravada em cada veículo como baseline na implantação; a quilometragem rodada pelo sistema começa em zero e cresce apenas com novas viagens concluídas com rota calculada.
- Manter a distância/hodômetro histórico separado da distância prevista calculada pelo OpenRouteService.
- Manter pesos e capacidades armazenados em kg, exibindo toneladas na interface com conversão explícita nos formulários.
- Bloquear o salvamento de uma nova viagem se o servidor não puder confirmar a rota; manter os dados digitados e mostrar erro para nova tentativa, sem criar distância fictícia.
