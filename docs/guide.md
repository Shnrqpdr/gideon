# Getting started without a terminal

[Português](pt-br/guia.md)

This guide takes you from nothing installed to asking Claude about your notes. You will not type any commands. It takes about ten minutes.

You need:

- A computer with Windows, macOS, or Linux.
- A Claude account.
- A folder of notes in markdown (`.md` files), such as an [Obsidian](https://obsidian.md) vault. No notes yet? Make an empty folder; Claude can fill it.

## 1. Install Claude Desktop

Download Claude Desktop from [claude.ai/download](https://claude.ai/download), install it, and sign in. Gideon runs inside Claude Desktop, on your computer.

## 2. Install Gideon

1. Open the [latest Gideon release](https://github.com/Shnrqpdr/gideon/releases/latest).
2. Under **Assets**, download the file whose name ends in `.mcpb` (for example `gideon-1.0.0.mcpb`).
3. Double-click the downloaded file. Claude Desktop opens and shows Gideon's install page.
4. Click **Install**.
5. When asked for the **Vault folder**, choose your notes folder.

Claude Desktop downloads what Gideon needs the first time, which can take a minute. Gideon then shows up in Claude Desktop's list of extensions, switched on. To see that list, open **Settings → Desktop app** and select **Manage** next to **Extensions** (in older versions: **Settings → Extensions**).

> If double-clicking does nothing, open that list of extensions and drag the `.mcpb` file onto it.
>
> No **Extensions** anywhere in Settings? On a work or school account, your organization may have turned extensions off; ask whoever manages your Claude account.

## 3. Ask your first question

Start a new chat in Claude Desktop and type:

> Use Gideon to give me an overview of my notes.

The first time Claude uses a Gideon tool, Claude Desktop asks whether to allow it. Choose **Allow** (or **Always allow** for tools that only read). Claude answers with how many notes you have, in which folders, and your most used tags.

Now ask about what is in your notes:

> What do my notes say about the trip to Lisbon?

Claude searches your notes, reads the ones that match, and tells you which notes it used, so you can open them yourself.

## 4. Teach Gideon your rules

Gideon can keep your notes tidy: ideas in one folder, meeting notes named by date, every note with tags. It writes these rules in a file inside your vault, `.gideon/schema.yaml`. You never have to edit it by hand.

In a new chat, open the **+** menu next to the message box, go to **Connectors → Gideon**, and pick **Adapt this vault to Gideon**. Then send the message. If you don't see it there, type this instead:

> Use Gideon to adapt my vault: suggest rules from how my notes are organized, save them once I agree, then show me each fix before making it.

Claude:

1. Looks at how your notes are organized today and describes the rules it sees.
2. Asks you to confirm or change them. Answer in plain words: "Yes, but meeting notes don't need tags."
3. Saves the rules once you agree.
4. Lists what does not follow them, and shows each fix before making it. Nothing changes until you say yes.

## 5. Everyday use

Things you can ask:

| You want to | Ask |
|---|---|
| Find something | "Find my notes about the kitchen renovation." |
| Save something from the chat | "File this into my notes." (or pick **File this into my notes** under **+ → Connectors → Gideon**) |
| Add to a note | "Add today's decisions to my note on the budget." |
| Check your vault | "Which notes break my vault's rules?" |
| Rename a note | "Rename the note 'misc ideas' to 'garden ideas'." Links to it are updated. |

Claude asks before every change to your notes. If you edit a note in Obsidian while Claude is working on it, Claude's change is refused instead of overwriting yours, and Claude reads the note again.

Every change Claude makes is listed in `.gideon/log.md` in your vault, with the reason, so you can always see what changed.

## Your notes stay yours

- Your notes stay ordinary files in your folder. Uninstalling Gideon leaves them as they are.
- Gideon itself sends nothing over the internet. Claude reads the notes it uses to answer you, as with anything you paste into a chat.
- Gideon can only open `.md` files inside the folder you chose. Hidden folders, such as Obsidian's settings, are off limits.

## If something goes wrong

| Problem | What to do |
|---|---|
| Claude says it has no Gideon tools | In the list of extensions (step 2), Gideon must be switched on. Then restart Claude Desktop and start a new chat. |
| "The vault has no schema" | Run step 4 first, or ask "Use Gideon to suggest rules for my vault." |
| Claude cannot find a note you know exists | Notes must end in `.md` and sit inside the folder you chose, outside hidden folders. |
| You want to use a different notes folder | In the list of extensions, open Gideon's settings and change the vault folder. |
| Updating Gideon | Download the new `.mcpb` from the latest release and install it the same way. |

Still stuck? [Open an issue](https://github.com/Shnrqpdr/gideon/issues/new) and describe what you see. Leave out the content of your notes.
