# SC Transportes

Aplicação web para o gerenciamento de frotas. O sistema reúne veículos, viagens, cargas, abastecimentos, manutenções, despesas e usuários. Foi desenvolvido para a disciplina de Práticas de Software Web II no Instituto Federal Baiano, Campus Guanambi.

## Funcionalidades

- Painel com informações da frota e acesso por perfil.
- Cadastro, listagem, detalhe, edição e exclusão nos sete módulos, conforme as permissões e regras de cada registro.
- Planejamento de viagens de ida e volta, prévia de rota, mapa, cache de rotas e acompanhamento do status da viagem.
- Controle da capacidade de carga, registro de frete e acompanhamento do resultado da viagem.
- Registro de abastecimentos com identificação do posto, despesas gerais ou vinculadas a viagens e acompanhamento de manutenções.
- Vínculo entre funcionário e veículo, observações do veículo e históricos de quilometragem de veículos e viagens.

## Tecnologias

Python 3.12 ou superior, Django 6.0.3, SQLite, HTML, CSS, JavaScript, Bootstrap e Gentelella. Os mapas usam Leaflet com mosaicos do OpenStreetMap. O cálculo de rotas usa Valhalla por padrão e pode usar OpenRouteService.

O diagrama reúne os modelos e suas relações no [PNG](Diagramas/Diagrama_classe.png) e no [SVG editável](Diagramas/Diagrama_classe.svg).

## Instalação e execução local

Instale Python 3.12 ou superior e Git. Para rodar os testes JavaScript, instale também Node.js com suporte a `node --test`. Execute os comandos a seguir na ordem indicada.

### 1. Clone o repositório e entre na pasta do projeto

```powershell
git clone https://github.com/anajuliacsalles09/Projeto---Controle-de-Frota.git
cd Projeto---Controle-de-Frota
```

Execute os próximos comandos na pasta que contém `manage.py`.

### 2. Crie o ambiente virtual

```powershell
python -m venv .venv
```

### 3. Ative o ambiente virtual

No PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

No Linux ou macOS:

```bash
source .venv/bin/activate
```

### 4. Instale as dependências

```bash
python -m pip install -r requirements.txt
```

### 5. Configure a chave do Django e o serviço de rotas

Defina as variáveis no terminal em que vai executar o Django. No Linux ou macOS, use a sintaxe `export NOME='valor'` para as variáveis dos exemplos abaixo. O projeto lê as variáveis do processo.

| Variável | Uso |
| --- | --- |
| `DJANGO_SECRET_KEY` | Chave privada do Django. Quando a variável está ausente, o projeto gera uma chave local em `.django-secret-key` e reutiliza esse arquivo. |
| `ROUTE_PROVIDER` | Use `valhalla` (padrão) ou `openrouteservice`. |
| `VALHALLA_URL` | URL base do Valhalla. O padrão é `https://valhalla1.openstreetmap.de`. |
| `OPENROUTESERVICE_API_KEY` | Chave exigida ao usar OpenRouteService. |
| `OPENSTREETMAP_TILE_URL` | URL dos mosaicos do mapa. O padrão é `https://tile.openstreetmap.org/{z}/{x}/{y}.png`. |

Para gerar uma chave para a sessão atual do PowerShell:

```powershell
$env:DJANGO_SECRET_KEY = python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```

Para usar o Valhalla, mantenha a configuração padrão ou defina explicitamente o provedor. A busca de municípios usa a base local e o cálculo de rotas consulta o serviço Valhalla.

```powershell
$env:ROUTE_PROVIDER = 'valhalla'
```

Para usar o OpenRouteService, defina o provedor e informe sua própria chave no terminal. Mantenha as chaves privadas fora do repositório.

```powershell
$env:ROUTE_PROVIDER = 'openrouteservice'
$env:OPENROUTESERVICE_API_KEY = Read-Host 'Chave pessoal do OpenRouteService'
```

O mapa e o cálculo de novas rotas dependem do acesso aos respectivos serviços. Com o provedor configurado, use `python manage.py diagnosticar_rota` para verificar a integração. Esse comando faz uma consulta externa.

### 6. Aplique as migrações e crie o superusuário

```bash
python manage.py migrate
python manage.py createsuperuser
```

### 7. Inicie o servidor de desenvolvimento

```bash
python manage.py runserver
```

Abra [a aplicação](http://127.0.0.1:8000/) ou [o Django Admin](http://127.0.0.1:8000/admin/) no navegador.

## Autenticação e permissões

O login em `/usuarios/login/` usa um formulário único. Ao autenticar, o usuário é direcionado ao painel correspondente ao seu perfil. O logout está disponível pelo menu da aplicação e encerra a sessão por POST.

| Perfil | Acesso |
| --- | --- |
| Administrador | Superusuário ou conta com perfil `ADMIN`. As operações de cada módulo dependem das permissões Django da conta e das regras de negócio. O superusuário inicial pode acessar o Django Admin e gerenciar permissões. |
| Funcionário | Consulta o veículo vinculado, as próprias viagens, as cargas dessas viagens e os respectivos abastecimentos. Pode iniciar e concluir as viagens atribuídas quando as condições do fluxo são satisfeitas, adicionar observações ao veículo vinculado e registrar abastecimentos durante uma viagem própria em andamento com esse veículo. |

Contas de funcionários são vinculadas ao grupo `Funcionario`. O cadastro de contas é interno e exige um administrador com a permissão `usuario.add_usuario`.

## Fretes e registros existentes

Para novas viagens, informe o frete no cadastro de cada carga. O resumo soma os fretes conhecidos, sinaliza quando o resultado financeiro é parcial e só apresenta a margem depois que todos os fretes forem informados. Uma viagem nova sem cargas tem receita zero. A migração `viagem.0012` identifica as viagens que já existiam e preserva o frete antigo e o comportamento de cálculo desses registros.

## Preparação para hospedagem

A configuração atual é para desenvolvimento local. Antes de publicar, configure `DEBUG=False`, os nomes em `ALLOWED_HOSTS`, os domínios HTTPS necessários para CSRF, cookies seguros de sessão e CSRF, redirecionamento HTTPS e HSTS após validar o HTTPS. Forneça uma chave nova pelo ambiente e valide a configuração com `python manage.py check --deploy`.

Se uma chave ou credencial já esteve no Git, substitua-a e invalide o valor anterior. Mantenha o banco e as credenciais fora do versionamento. Avalie com a equipe quem teve acesso aos dados históricos e, caso decidam tratar cópias antigas do repositório, planejem o procedimento separadamente.

## Verificações e testes

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate --plan
python manage.py test
node --test controle_frota/tests/viagem-form-mapa.test.js
```

A suíte Django usa um banco de testes. Os testes JavaScript verificam o comportamento do mapa, da prévia de rota e do preenchimento de cidades.

## Equipe

- Lara Pereira Gomes Fausto (@larafausto1)
- Ana Júlia Costa Salles (@anajuliacsalles09)
- Maria Luiza Lopes de Carvalho (@luizacarvalhobom-maker)

Projeto de finalidade educacional e acadêmica. Todos os direitos reservados às desenvolvedoras.
