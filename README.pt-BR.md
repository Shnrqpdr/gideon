<p align="center">
  <img src="docs/assets/gideon.jpg" alt="Gideon Ofnir, the All-Knowing, bent over his books by candlelight in the Roundtable Hold library" width="720">
  <br>
  <sub>Gideon Ofnir, o Onisciente. Captura de tela de <i>Elden Ring</i>, © FromSoftware / Bandai Namco, fora da licença deste projeto.</sub>
</p>

<h1 align="center">Gideon</h1>

<p align="center">
  Mantenha sua base de conhecimento em markdown em ordem e deixe seu agente de IA usá-la.
</p>

<p align="center">
  <a href="https://github.com/Shnrqpdr/gideon/releases"><img src="https://img.shields.io/github/v/release/Shnrqpdr/gideon" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue" alt="License: Apache-2.0"></a>
</p>

<p align="center"><a href="README.md">English</a> · Português</p>

O Gideon é um servidor [MCP](https://modelcontextprotocol.io) que roda no seu computador e cuida de uma pasta de notas em markdown: um cofre (vault) do Obsidian, uma pasta de documentação, um segundo cérebro. O seu cliente de IA (Claude, ChatGPT, Cursor, Copilot) faz o raciocínio. O Gideon dá a ele busca rápida, leitura completa e um verificador que conhece as regras do seu cofre.

**Não é desenvolvedor?** Siga o [guia sem terminal](docs/pt-br/guia.md): instale pelo Claude Desktop com dois cliques e comece a perguntar.

## Por quê

Toda base de conhecimento tem regras: ideias ficam numa pasta, atas de reunião levam a data no nome, toda nota tem um `type` e algumas tags. Essas regras costumam viver num README ou num prompt de agente, onde nada as verifica, e por isso se perdem. Aparece uma pasta que nenhuma regra menciona, a mesma tag ganha duas grafias, links quebram quando uma nota é renomeada.

O Gideon escreve as regras num schema (`.gideon/schema.yaml`), deduz a primeira versão a partir do cofre que você já tem e verifica cada nota contra ele. Os agentes veem o mesmo pelo MCP, então buscam, leem e arquivam notas do jeito que você faria.

## O que ele faz

- **Busca** notas por palavras, ignorando maiúsculas e acentos, com filtro por pasta, tipo, status ou tag.
- **Lê** uma nota com o frontmatter, os arquivos para onde os links apontam e as notas que apontam de volta para ela.
- **Começa** um cofre novo a partir de um modelo, ou **descreve** as convenções do seu cofre num schema que você revisa e edita.
- **Verifica** o cofre contra esse schema: frontmatter obrigatório, `type` e `status` permitidos por pasta, nomes de arquivo, links quebrados, notas órfãs, tags quase duplicadas, parágrafos quebrados no meio da frase.
- **Corrige** o que a verificação encontra quando a correção é mecânica: tags com alias ou grafia errada, `type` faltando, parágrafos quebrados. Você vê um diff antes de qualquer escrita.
- **Cria** notas que seguem o schema: o Gideon dá nome ao arquivo e recusa uma nota que quebraria as regras. Ele nunca sobrescreve um arquivo existente.
- **Atualiza** notas sem perder as suas edições: a mudança de um agente só é gravada se a nota ainda estiver na versão que ele leu.
- **Renomeia** ou move notas e reescreve todos os links para elas, sem quebrar nada.
- **Registra** cada escrita em `.gideon/log.md`, para você ver o que os agentes mudaram e por quê.

## Início rápido (com terminal)

Você precisa do [uv](https://docs.astral.sh/uv/getting-started/installation/), que também instala o Python. O Gideon está no PyPI como `gideon-kb`:

```bash
uvx gideon-kb --version
alias gideon='uvx gideon-kb'
```

### 1. Descreva o seu cofre

Ainda não tem cofre? `gideon init ~/notas --template para` cria um; [os modelos](docs/schema.md#start-a-new-vault-from-a-template) são `minimal`, `para` e `llm-wiki`. Depois pule para o passo 2.

Para um cofre que você já tem:

```bash
gideon schema infer --vault ~/notas
```

Revise o YAML que ele imprime e salve como `~/notas/.gideon/schema.yaml`. [O schema do cofre](docs/schema.md) explica cada chave.

### 2. Verifique

```bash
gideon lint --vault ~/notas
```

[Verificando um cofre](docs/lint.md) lista todas as regras. `gideon fix --vault ~/notas` mostra como diff as correções que ele sabe fazer, e `--apply` grava essas correções.

### 3. Conecte o seu cliente de IA

Claude Desktop: baixe `gideon-<versão>.mcpb` da [versão mais recente](https://github.com/Shnrqpdr/gideon/releases/latest), dê dois cliques e escolha a pasta do cofre. Sem terminal.

Claude Code, Cursor, VS Code e Claude Desktop de uma vez:

```bash
gideon setup --vault ~/notas
```

Ele descobre quais desses clientes estão instalados, mostra a entrada `gideon` que vai acrescentar à configuração de cada um e grava quando você confirma. Outros servidores nessas configurações são mantidos, e rodar de novo não muda nada.

Ou à mão, no Claude Code:

```bash
claude mcp add --scope user gideon -- uvx gideon-kb serve --vault /caminho/absoluto/para/notas
```

Clientes que não conseguem iniciar um processo local, como o Claude na web e no celular, podem acessar o cofre por HTTP com token ou login OAuth: veja [Acesso remoto](docs/remote.md).

Para adotar o Gideon num cofre que você já tem, use o prompt `adapt_vault` (`/mcp__gideon__adapt_vault` no Claude Code): o agente propõe um schema, salva quando você aprova e passa pelas correções com você. Depois pergunte coisas como "o que minhas notas dizem sobre cache?" ou "quais notas quebram as regras do meu cofre?".

## Ferramentas

| Ferramenta | O que o agente recebe |
|---|---|
| `vault_overview` | O schema e a contagem de notas por pasta, tipo, status e tag. Os agentes chamam esta primeiro. |
| `search_notes` | Notas com todas as palavras da busca, as melhores primeiro, com um trecho. |
| `list_notes` | Notas por pasta, tipo, status ou tag. |
| `read_note` | Uma nota com frontmatter, links resolvidos, backlinks e um hash do conteúdo. |
| `lint_vault` | Problemas de schema, contados por regra. |
| `create_note`, `update_note`, `rename_note` | Escritas que seguem o schema e nunca sobrescrevem as suas edições nem quebram links. |
| `list_fixes`, `apply_fix` | Correções para o que a verificação encontrou, como diffs, e um jeito de aplicar as que você aprovar. |

Os detalhes estão em [Ferramentas MCP](docs/tools.md) (em inglês). Notas que você edita com o servidor rodando aparecem em até dois segundos, e mudanças no schema também.

## Seus dados

- As suas notas continuam sendo arquivos markdown comuns. O Gideon nunca é a única cópia de nada.
- O Gideon não chama nenhum modelo de IA e não faz chamadas de rede. Ele só escuta na rede quando você roda `gideon serve --http`, somente leitura e atrás de um token.
- O índice de busca fica na pasta de cache do seu usuário, legível só por você, nunca dentro do cofre. Pastas sincronizadas e arquivos SQLite não combinam.
- Os agentes só leem arquivos `.md` dentro do cofre. Pastas ocultas e as pastas listadas em `ignore` ficam fora do alcance.

## Compatibilidade

A partir da 1.0.0, atualizar dentro da 1.x não quebra o seu schema, as suas notas nem os agentes que usam o Gideon: veja [Compatibilidade](docs/compatibility.md) (em inglês).

## Documentação

[docs/README.md](docs/README.md) lista todas as páginas, em inglês. Em português: o [guia sem terminal](docs/pt-br/guia.md) e este README.

## Desenvolvimento

```bash
uv sync
uv run ruff check && uv run ruff format --check
uv run pytest
```

O [AGENTS.md](AGENTS.md) cobre o fluxo de trabalho e as convenções, e o [ADR 0001](docs/adr/0001-architecture.md) explica a arquitetura.

## Licença

[Apache-2.0](LICENSE)
