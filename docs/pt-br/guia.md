# Primeiros passos sem terminal

[English](../guide.md)

Este guia vai do zero até você fazer perguntas ao Claude sobre as suas notas, sem digitar nenhum comando. Leva uns dez minutos.

Você precisa de:

- Um computador com Windows, macOS ou Linux.
- Uma conta no Claude.
- Uma pasta de notas em markdown (arquivos `.md`), como um cofre (vault) do [Obsidian](https://obsidian.md). Ainda não tem notas? Crie uma pasta vazia, e o Claude pode preenchê-la.

## 1. Instale o Claude Desktop

Baixe o Claude Desktop em [claude.ai/download](https://claude.ai/download), instale e entre na sua conta. O Gideon roda dentro do Claude Desktop, no seu computador.

## 2. Instale o Gideon

1. Abra a [versão mais recente do Gideon](https://github.com/Shnrqpdr/gideon/releases/latest).
2. Em **Assets**, baixe o arquivo cujo nome termina em `.mcpb` (por exemplo `gideon-1.0.0.mcpb`).
3. Dê dois cliques no arquivo baixado. O Claude Desktop abre a página de instalação do Gideon.
4. Clique em **Install** (Instalar).
5. Quando ele pedir a **Vault folder** (pasta do cofre), escolha a sua pasta de notas.

Na primeira vez, o Claude Desktop baixa o que o Gideon precisa, o que pode levar um minuto. Depois disso, o Gideon aparece nas configurações do Claude Desktop, em **Extensions** (Extensões), ativado.

> Se os dois cliques não fizerem nada, abra o Claude Desktop, vá em **Settings → Extensions** (Configurações → Extensões) e arraste o arquivo `.mcpb` para essa janela.

## 3. Faça a primeira pergunta

Abra uma conversa nova no Claude Desktop e escreva:

> Use o Gideon para me dar uma visão geral das minhas notas.

Na primeira vez que o Claude usa uma ferramenta do Gideon, o Claude Desktop pergunta se pode. Escolha **Allow** (Permitir), ou **Always allow** (Sempre permitir) para as ferramentas que só leem. O Claude responde quantas notas você tem, em quais pastas e quais são as suas tags mais usadas.

Agora pergunte sobre o conteúdo das notas:

> O que as minhas notas dizem sobre a viagem a Lisboa?

O Claude busca nas suas notas, lê as que combinam e diz quais usou, para você poder abri-las também.

## 4. Ensine as suas regras ao Gideon

O Gideon mantém as notas organizadas: ideias numa pasta, atas de reunião com a data no nome, toda nota com tags. Ele guarda essas regras num arquivo dentro do cofre, `.gideon/schema.yaml`, que você nunca precisa editar à mão.

Numa conversa nova, abra o menu **+** ao lado da caixa de mensagem, encontre **Gideon** e escolha **Adapt this vault to Gideon** (Adaptar este cofre ao Gideon). Depois envie a mensagem. O Claude então:

1. Olha como as suas notas estão organizadas hoje e descreve as regras que percebe.
2. Pede que você confirme ou mude essas regras. Responda com palavras simples: "Sim, mas atas de reunião não precisam de tags."
3. Salva as regras quando você concorda.
4. Lista o que não segue as regras e mostra cada correção antes de fazê-la. Nada muda até você dizer sim.

## 5. No dia a dia

Coisas que você pode pedir:

| Você quer | Peça |
|---|---|
| Encontrar algo | "Encontre minhas notas sobre a reforma da cozinha." |
| Guardar algo da conversa | "Guarde isso nas minhas notas." (ou escolha **File this into my notes** no menu **+**) |
| Acrescentar a uma nota | "Acrescente as decisões de hoje à minha nota sobre o orçamento." |
| Verificar o cofre | "Quais notas não seguem as regras do meu cofre?" |
| Renomear uma nota | "Renomeie a nota 'ideias soltas' para 'ideias do jardim'." Os links para ela são atualizados. |

O Claude pede autorização antes de cada mudança nas suas notas. Se você editar uma nota no Obsidian enquanto o Claude trabalha nela, a mudança dele é recusada em vez de apagar a sua, e o Claude lê a nota de novo.

Toda mudança que o Claude faz fica registrada em `.gideon/log.md`, dentro do cofre, com o motivo. Assim você sempre sabe o que mudou.

## Suas notas continuam suas

- As notas continuam sendo arquivos comuns na sua pasta. Se você desinstalar o Gideon, elas ficam como estão.
- O Gideon em si não envia nada pela internet. O Claude lê as notas que usa para responder, como acontece com qualquer coisa que você cola numa conversa.
- O Gideon só abre arquivos `.md` dentro da pasta que você escolheu. Pastas ocultas, como as configurações do Obsidian, ficam fora do alcance.

## Se algo der errado

| Problema | O que fazer |
|---|---|
| O Claude diz que não tem ferramentas do Gideon | Veja em **Settings → Extensions** se o Gideon está ativado. Depois abra uma conversa nova. |
| "The vault has no schema" (o cofre não tem regras) | Faça o passo 4 antes, ou peça "Use o Gideon para sugerir regras para o meu cofre." |
| O Claude não acha uma nota que existe | A nota precisa terminar em `.md` e estar dentro da pasta escolhida, fora de pastas ocultas. |
| Você quer usar outra pasta de notas | Em **Settings → Extensions → Gideon**, troque a pasta do cofre. |
| Atualizar o Gideon | Baixe o novo `.mcpb` da versão mais recente e instale do mesmo jeito. |

Ainda com dúvida? [Abra uma issue](https://github.com/Shnrqpdr/gideon/issues/new) contando o que aparece na tela, em português mesmo. Não inclua o conteúdo das suas notas.
