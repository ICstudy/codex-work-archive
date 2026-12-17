# Codex Work Archive

Search old Codex and Work conversations on your own computer. Save the decisions you want to carry forward in a separate Markdown note. No Obsidian installation, server, API key or model is required.

[Download v0.1.0](https://github.com/ICstudy/codex-work-archive/releases/download/v0.1.0/Codex-Work-Archive-v0.1.0.zip) · [Checksums](https://github.com/ICstudy/codex-work-archive/releases/download/v0.1.0/SHA256SUMS.txt) · [中文](README.md)

## Try it without opening personal data

Extract the ZIP, open `Start.html` and click **试读虚构示例** for a fictional book exchange. Search for **报名**. The interface and companion record labels are in Chinese. The reader runs offline and displays messages as plain text. Closing the page loses unsaved drafts.

## Collect one conversation

Use Python 3.9 or later. For Zstandard logs use a Python 3.14+ build with `compression.zstd` or install the optional `zstandard` package in your own environment. On Windows, use `py -3` in place of `python3`. Run from the extracted folder.

```sh
python3 -B archive.py scan --json
# Replace the example identifier with one from the scan
python3 -B archive.py save --only 0123456789abcdef --json
python3 -B archive.py verify --json
```

- `scan` reads supported local records. It does not create an archive. `--titles` shows sensitive excerpts in the terminal only when JSON mode is off.
- `--source` selects a profile containing `sessions` or `archived_sessions`. By default the collector uses `CODEX_HOME` when set, then the current user's `.codex` folder. It does not fetch cloud-only chats or browser data.
- `--root` selects a private folder outside all Git checkouts. The default is `AI-Local` in your home folder. Use the same root for later commands.
- Open `Chat-Archive/Codex-Work/Index.md` in a text editor, or select individual `Chats/*.md` in the offline reader. The reader checks each file and accepts up to 250 files and 64 MiB at once.
- `save --all` covers all eligible main conversations in that profile. Use repeated `--exclude` options or `--exclude-file` with one ID per line. `watch --all` runs in the foreground every 300 seconds until stopped with Ctrl+C. No service is installed.
- The application retains visible user messages, final replies, plans and attachment markers. Partial files, unverified splits and conflicting edits are flagged. Missing sources do not delete previously saved notes. Exit status 1 means review is required. Other valid conversations may have been saved.

## Carry a decision into the next session

Keep full transcripts **outside** `AI-Memory`. Optional `python3 -B archive.py init` creates the six blank files from [Maintain AI Preferences v0.2.0](https://github.com/ICstudy/maintain-ai-preferences/tree/v0.2.0/AI-Memory). An existing library is left alone.

In the reader click **整理项目交接**, write a short project handoff and review the preview. Download it and move it to `AI-Memory/Projects/`, or validate it using `python3 -B archive.py project "note.md"`. Append `--reviewed` to save it without overwriting an existing note. The companion workbench can reopen the file. No automatic summarization or memory updates occur.

**This is a private plaintext archive.** Redaction and opt-out detection are incomplete. Review the scope before collecting, protect the destination and share only approved excerpts. Never upload real logs, identities, tokens or transcripts in bug reports. See [privacy and safeguards](SECURITY.md) and [tests](tests/README.md).

Independent community project. No affiliation with OpenAI or Obsidian. [MIT License](LICENSE).
