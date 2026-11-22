# conversation-stopper

Pick up a [Claude Code](https://claude.com/claude-code) or [Antigravity](https://antigravity.google) (`agy`) conversation again after you've exited it, without having to remember `claude --resume <uuid>` or `agy --conversation <uuid>`.

Each time a Claude Code session ends or an Antigravity turn stops, `conv-stop` saves it to `~/.conv-stop`. You can then list your recent conversations across every project folder and reopen one by its short id.

```
$ conv-stop list
ID  CLI     DATE              FOLDER                        SUMMARY
8   agy     2026-11-22 13:18  ~/projects/conversation-stop  Adding Antigravity support and hook tests
7   claude  2026-11-13 00:38  ~/projects/party-defi         Building conversation-stopper tool with GitHub publishing setup
4   claude  2026-11-12 18:02  ~/projects/ergates/sport      Fixing fixture parser for weekend league results
2   claude  2026-11-11 09:15  ~/projects/trades-mtm         Choosing interpolation scheme for SONIA discount curve

$ conv-stop load 8        # cds to ~/projects/conversation-stop and runs agy --conversation <id>
$ conv-stop load 4        # cds to ~/projects/ergates/sport and runs claude --resume <id>
```

## Requirements

- macOS or Linux
- Python 3.8+ (standard library only)
- Claude Code (`claude` on your `PATH`) and/or Antigravity CLI (`agy` on your `PATH`)

## Install

```sh
git clone git@github.com:hardlianotion/conversation-stopper.git
cd conversation-stopper
./install.sh
```

or, without cloning:

```sh
curl -fsSL https://raw.githubusercontent.com/hardlianotion/conversation-stopper/main/install.sh | sh
```

`install.sh` copies `conv-stop` to `~/.local/bin` (set `PREFIX` to choose another prefix, e.g. `PREFIX=/usr/local`), so you can delete the clone afterwards. It then runs `conv-stop install`, which registers hooks for each installed CLI it detects:

- **Claude Code:** adds a `SessionEnd` hook to `~/.claude/settings.json` (backed up to `settings.json.bak`).
- **Antigravity:** adds a `Stop` hook under `"conv-stop"` in `~/.gemini/config/hooks.json` (backed up to `hooks.json.bak`).

Pass `--claude` or `--agy` to `conv-stop install` / `uninstall` to target just one CLI. Running `install.sh` again is safe, and it upgrades to the newest version.

To remove the hooks and the installed file, run `./install.sh --uninstall`. Your saved conversations in `~/.conv-stop` are kept. To remove only the hooks, run `conv-stop uninstall`.

## Commands

| Command | What it does |
|---|---|
| `conv-stop list` | Lists the most recent conversation in each folder |
| `conv-stop list --all` | Lists every recorded conversation |
| `conv-stop load <id>` | Resumes conversation `<id>` in its own folder with `claude` or `agy` |
| `conv-stop show <id>` | Shows one entry's details, including CLI and full resume command |
| `conv-stop delete <id>` | Forgets conversation `<id>` (`rm` also works) |
| `conv-stop install [--claude] [--agy]` | Adds Claude Code and/or Antigravity hooks |
| `conv-stop uninstall [--claude] [--agy]` | Removes Claude Code and/or Antigravity hooks |

When `conv-stop load` exits, you're back in the shell and folder you started from.

## How it works

1. When a Claude Code session ends (`SessionEnd`) or an Antigravity turn finishes (`Stop`), the CLI runs `conv-stop record` and passes the conversation id, folder, and transcript path on stdin. For Antigravity `Stop` hooks, `conv-stop` immediately responds with `{"decision": "allow"}` so the turn is never blocked.
2. `conv-stop` parses either transcript format (Claude's `user`/`assistant` JSONL or Antigravity's `USER_INPUT`/`PLANNER_RESPONSE` JSONL, with `lastUserInput` fallback) and saves or updates that session's entry in `~/.conv-stop`, a JSON map. A resumed or multi-turn session updates its existing entry and keeps its short id.
3. To begin with, the summary is the first seven words of your last message. A background process then replaces it with a 7-word summary of the end of the conversation, written by a one-off `claude -p --model haiku` call (or `agy -p` if `claude` is not installed). That call doesn't delay your exit or turn, and is guarded against recording itself.
   - If the summary call fails, the existing or first-seven-words summary stays.
4. Sessions in which nothing was said aren't recorded.

Each entry in `~/.conv-stop` holds: a short id, the CLI (`claude` or `agy`; older entries without `cli` default to `claude`), the folder, the resume command, the date, and the summary.

## Configuration

These environment variables are optional:

| Variable | Default | Purpose |
|---|---|---|
| `CONV_STOP_FILE` | `~/.conv-stop` | Where conversations are stored |
| `CONV_STOP_MODEL` | `haiku` | Claude model used for summaries |
| `CONV_STOP_AGY_MODEL` | *(CLI default)* | Antigravity model used when summarising via `agy` fallback |
| `CONV_STOP_SETTINGS` | `~/.claude/settings.json` | Claude Code settings file used by `install` and `uninstall` |
| `CONV_STOP_AGY_HOOKS` | `~/.gemini/config/hooks.json` | Antigravity hooks file used by `install` and `uninstall` |

## Testing

```sh
python3 -m unittest discover -v
```

## Related commands

- Claude Code: `claude --continue` resumes the most recent conversation in the current folder; `claude --resume` opens a picker for the current folder.
- Antigravity: `agy --continue` (`agy -c`) resumes the most recent conversation; `agy --conversation <id>` resumes a specific conversation by ID.

`conv-stop` adds a single unified list across both CLIs and every folder, short ids, and a summary of where each conversation stopped.

## Licence

MIT
