# Perfis e vínculo funcionário-veículo — Plano de implementação

> **Para agentes:** implementar as tarefas em sequência e manter este plano atualizado.

**Objetivo:** Administradores gerenciam todos os módulos; funcionários acessam somente o próprio veículo e as próprias viagens.

**Arquitetura:** Manter a autenticação e o modelo `Usuario` do Django. Associar `Usuario` a no máximo um `Veiculo`, restringir querysets e ações nas views no servidor e mostrar um painel adequado ao perfil usando os templates existentes.

**Tecnologias:** Django 6, SQLite, templates Gentelella existentes.

**Especificação:** confirmação do usuário em 2026-12-05. Funcionários existentes ficam sem veículo até associação administrativa.

## Restrições gerais

- Preservar módulos, rotas nomeadas e identidade visual existente.
- Somente administradores podem cadastrar funcionários, veículos e viagens.
- Funcionário não pode consultar ou alterar registros de terceiros por URL ou requisição direta.
- Não executar commits ou pushes.

## Foco da revisão

- Funcionário sem veículo: mostrar estado vazio sem dados alheios.
- Funcionário com acesso a ID de outro veículo/viagem: retornar 404 ou negar acesso.
- Tentativa de POST com referências alheias: rejeitar sem gravar.
- Usuário que é `ADMIN` mas não superusuário: preservar o acesso administrativo da aplicação sem conceder administração Django implicitamente.
- Usuário legado comum sem `Usuario`: não conceder privilégio de funcionário nem acesso global.

## Arquivos e responsabilidades

- `usuario/models.py`: vínculo exclusivo nullable entre perfil e veículo.
- `usuario/forms.py`, `usuario/views.py`: associação no cadastro e acesso restrito a administradores.
- `usuario/permissions.py`, `usuario/signals.py`, migrações: permissões de leitura necessárias sem concessões operacionais amplas.
- `controle_frota/views.py`, `controle_frota/urls.py`, `controle_frota/settings.py`: painel por perfil, entrada na raiz e destino após login.
- `veiculo/views.py`, `viagem/views.py`: escopo de leitura e restrição de mutações no backend.
- `veiculo/models.py`, `veiculo/forms.py`, migração de veículo: incluir a cor, mantendo compatibilidade com registros existentes.
- `templates/dashboard.html`, `templates/base.html`: navegação coerente com os perfis, preservando o tema.
- Views de abastecimento, manutenção, carga e despesa: negar acesso aos funcionários conforme o escopo definido (somente veículo e viagens).

## Tarefas

### 1. Relação de veículo e formulário administrativo

- Adicionar `OneToOneField` nullable de `Usuario` para `Veiculo`, com `related_name` claro e proteção contra exclusões inválidas se compatível com a cascata existente.
- Criar migração sem atribuições automáticas; incluir seleção de veículo no formulário administrativo e restringi-la a veículos sem funcionário ou já associados à instância editada.
- Garantir que cadastro/edição de usuários permaneça exclusivo de administrador.

### 2. Autorização e visibilidade

- Atualizar o grupo `Funcionario` para permitir somente leitura de veículo e viagem; não depender apenas de permissões de grupo.
- Centralizar a distinção de administrador e funcionário com negação segura para contas não classificadas.
- Bloquear nos módulos fora do escopo qualquer leitura ou mutação feita por funcionário.

### 3. Escopo de veículo e viagens

- Listas e detalhes de funcionários consultam somente o veículo associado e viagens com `usuario=request.user.usuario` e veículo associado.
- Cada viagem mantém seus próprios vínculos ao funcionário e ao veículo de origem; trocar o veículo atual no perfil não altera os registros históricos de viagem.
- Funcionários não acessam criação, edição ou exclusão de viagens/veículos. Administradores mantêm CRUD existente.
- Forms de viagem não permitem que funcionário escolha outro motorista/veículo; escritas administrativas verificam a regra de um veículo por funcionário.

### 4. Login, destinos e painel

- Fazer a raiz apresentar login para visitante e enviar usuários autenticados ao painel.
- Depois do login, administrador e funcionário chegam ao painel apropriado.
- O painel do funcionário mostra apenas seu veículo e viagens; painel administrativo mantém os indicadores existentes.
- Exibir no menu somente rotas permitidas ao perfil atual, preservando classes e estilos atuais.

### 5. Revisão final

- Inspecionar diff e consistência de migrações/rotas/templates.
- Não executar testes ou verificações automatizadas sem pedido explícito do usuário.
- Confirmar ausência de commit e push.
