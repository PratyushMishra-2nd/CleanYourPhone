# CleanYourPhone

Free up space and strip bloat from any Android phone over Wi-Fi, with a coding assistant doing the work.
No root, no app to install, nothing uninstalled, and every change is either something apps recreate or
something you approved line by line.

Inspired by [CleanYourTV](https://github.com/Gathin23/cleanyourtv), which does the same for Android TVs.

## What it cleans

The scan reports every category with its size before anything is touched. On a typical phone the
biggest wins are app caches and old messenger media.

| What | How | Risk |
|---|---|---|
| App caches | `pm trim-caches`: apps rebuild what they need | None |
| Old WhatsApp chat backups | WhatsApp keeps a daily local copy; only the newest is needed | None |
| Old messenger media (WhatsApp, WhatsApp Business, Telegram) | Files older than a cutoff you choose, from a list you approve | You review |
| Big files | Listed for review, you pick | You review |
| Exact duplicates | Hashed on the phone; the copy in your own folders (DCIM, Pictures...) is always kept | None |
| Thumbnails, partial downloads, old APKs | Listed, you pick | Low |
| Preinstalled bloat | `pm disable-user`, one-line restore | Low, reversible |

Plus a **Files to review** list: large files and anything a local, on-computer classifier thinks you may
want to look at privately, merged into one neutral list (file, size, date). Nothing on it is deleted unless
you mark it. Images are read in memory on your computer and never uploaded.

## What it can't do

Without root, Android keeps each app's private data locked. It can't delete single WhatsApp chats
(the message text is encrypted inside WhatsApp) or clear another app's private storage. The space is almost
always in the media, which it can reach. For the rest, it gives you the taps.

## Quick start

You need a computer on the same Wi-Fi as the phone, with `adb` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)),
Python 3, Git Bash or any POSIX shell, and a coding assistant (Claude Code, Codex, Gemini CLI...).

1. **On the phone:** Settings > About phone > tap **Build number** 7 times. Then Developer options >
   **Wireless debugging** on > **Pair device with pairing code**. Keep the screen unlocked during the run.
2. **On the computer:** `git clone https://github.com/PratyushMishra-2nd/CleanYourPhone && cd CleanYourPhone`,
   open your assistant there, paste [`PROMPT.md`](PROMPT.md) with your phone model and pairing code.
3. **Read the report, pick what goes.** The assistant runs only what you approve, then shows before and after.

**Claude Code users:** copy `skill/phone-clean` into `~/.claude/skills/` and type `/phone-clean`.

## By hand

```bash
adb pair <IP:PORT> <CODE>              # first time only
scripts/scan.sh                        # read-only report -> reports/<phone>-<date>/scan.txt
scripts/dupes.sh                       # duplicates -> dupes-extra-copies.txt
python -I scripts/build_review.py "$(cat reports/LATEST)"   # files to review
scripts/clean.sh caches                # clear app caches
scripts/clean.sh files   my-list.txt   # delete paths you approved
scripts/clean.sh move    my-list.txt ~/phone-backup   # copy to computer, then delete
scripts/clean.sh disable lists/my-bloat.txt           # disable packages
scripts/restore.sh all                 # re-enable everything disabled from this computer
```

## Safety

- `clean.sh files` refuses paths outside shared storage (`/sdcard/`) and app-private folders.
- `clean.sh disable` refuses anything in [`lists/never-touch.txt`](lists/never-touch.txt) and your current
  launcher, SMS, dialer, browser, assistant and keyboard. Packages are disabled, never uninstalled.
- Reports and logs contain your file paths and stay on your computer (git-ignored).

## Troubleshooting

| Problem | Fix |
|---|---|
| `device offline` or connection refused after a while | Many phones switch Wireless debugging off when the screen locks. Keep the screen on, or use a USB cable. Re-run `scripts/connect.sh`: it finds the new port itself. |
| Phone not listed over USB | Set USB mode to **File transfer** in the notification shade, accept "Allow USB debugging?", try another cable. |
| `adb pair` fails with `protocol fault` | The pairing dialog closed or timed out. Open it again and pair while it is on screen. |
| Paths like `C:/Program Files/Git/data/...` in errors | Git Bash rewrote a phone path. The scripts set `MSYS_NO_PATHCONV=1`; do the same for your own `adb` commands. |

## Contributing

- **A phone model:** copy [`devices/_template/`](devices/_template/) to `devices/<brand>-<model>/` and send a PR. See [`devices/README.md`](devices/README.md).
- **Bloat packages:** add them to `lists/bloat-<brand>.txt` with a `safe` or `ask` verdict and a short note.
- **Never** include scan reports, file paths, or anything from your own storage.
