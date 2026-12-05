# Calculo simples da distancia das viagens

Decisao aprovada: usar somente Django e Python. Substituir a integracao externa
por duas leituras de hodometro: km_saida e km_chegada. Ao salvar, calcular a
diferenca. Chegada apos o retorno inclui ida e volta.

- Campos decimais opcionais no banco para preservar registros anteriores.
- Formulario exige as duas leituras para novos registros; mantem distancia antiga quando ambas estao vazias em registros legados.
- Validar valores nao negativos e chegada maior ou igual a saida.
- Mostrar leituras e distancia com unidade nos detalhes.
- Remover endpoints, JavaScript e configuracoes dos servicos de mapas.
- Verificar testes de calculo, validacoes, persistencia e registros antigos; aplicar migracao com backup.
