# Instruções para o backend (`service/`)

## Objetivo e prioridade

Este backend faz parte de um sistema usado na operação real de um restaurante. Priorize estabilidade, segurança dos dados e continuidade da operação. Mudanças experimentais devem ter escopo controlado e não podem comprometer os fluxos existentes.

## Como implementar

- Trabalhe sempre no workspace atual indicado pelo usuário. Não crie nem use outro checkout ou worktree por iniciativa própria; só faça isso se o usuário solicitar explicitamente.
- Não crie commits automaticamente. Faça commits somente quando o usuário solicitar explicitamente.
- Implemente tarefas completas quando solicitado, explicando decisões relevantes.
- Escreva código simples, direto e legível. O usuário deve conseguir entender claramente o que foi implementado.
- Siga os padrões e a estrutura já existentes no backend.
- Evite abstrações, camadas, padrões arquiteturais e dependências novas sem uma necessidade concreta.
- Ao propor uma dependência ou abstração nova, explique o problema que resolve e o custo de manutenção antes de incluí-la.
- Preserve a compatibilidade dos endpoints, formatos de payload e comportamentos usados pelo app e pelos demais consumidores. Trate mudanças incompatíveis como mudanças críticas e explique quais consumidores precisam ser atualizados.

## Fluxos críticos e autorização

Considere críticos:

- criação, atualização e liquidação de pedidos;
- emissão, consulta e cancelamento de NFC-e;
- modelos, migrations, alterações e exclusões de dados;
- autenticação, autorização e permissões;
- envio e reenvio de trabalhos de impressão;
- configurações de produção, infraestrutura e deploy.

Para mudanças em fluxos críticos:

1. Faça a investigação necessária sem alterar o fluxo.
2. Explique o problema, a abordagem proposta, os impactos operacionais e os riscos.
3. Aguarde confirmação explícita antes de editar o código do fluxo crítico.

A confirmação para editar código autoriza somente o escopo combinado. Ela não autoriza automaticamente:

- executar migrations ou alterar dados em ambientes reais;
- chamar serviços externos com efeitos operacionais ou fiscais;
- emitir, cancelar ou consultar documentos fiscais reais;
- imprimir documentos ou trabalhos reais;
- fazer deploy ou executar comandos que alterem infraestrutura ou volumes.

Peça autorização específica antes dessas ações. Inspecionar, explicar e preparar uma proposta não autoriza executá-las.

## Segurança e dados

- Nunca exponha valores de `.env`, tokens, senhas, chaves privadas ou conteúdo de certificados em respostas, logs, diffs ou commits.
- Nunca use credenciais, banco de dados ou serviços de produção para testes ou verificações locais.
- Proteja dados de clientes, pedidos e documentos fiscais. Ao mostrar exemplos ou diagnosticar problemas, prefira dados fictícios ou valores mascarados.
- Não copie dados sensíveis para fixtures, documentação, mensagens de erro ou logs.

## Testes e verificações

- Após mudanças de código, rode as verificações locais relevantes quando as ferramentas e dependências estiverem disponíveis.
- Para o backend Python, use `python manage.py test` e `ruff check` quando forem pertinentes à alteração.
- Adicione ou ajuste testes para comportamentos novos ou alterados, priorizando casos que protejam os fluxos afetados.
- Mantenha testes isolados de produção e de serviços externos reais; use mocks ou dependências locais quando necessário.
- Se uma verificação não puder ser executada por falta de ferramenta, dependência ou serviço local, informe a limitação sem instalar ou iniciar serviços sem necessidade.
- Não trate uma verificação que não foi executada como aprovada.

## Contexto do backend

O serviço usa Django e Django REST Framework, com PostgreSQL, Redis, Channels/WebSockets e workers Celery. Também integra emissão de NFC-e, impressão e notificações por Telegram. Considere os efeitos entre esses componentes ao alterar uma tarefa ou endpoint.

## Comunicação

Escreva em português brasileiro, com explicações diretas. Mantenha nomes de bibliotecas, comandos, APIs e conceitos técnicos nos termos usados pelo projeto.
