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

You need a computer (Windows, macOS or Linux) with `adb` ([platform-tools](https://developer.android.com/tools/releases/platform-tools)),
Python 3.10 or newer, and a coding assistant (Claude Code, Codex, Gemini CLI...). USB or Wi-Fi both work.

1. **On the phone:** Settings > About phone > tap **Build number** 7 times. Then Developer options >
   **Wireless debugging** on > **Pair device with pairing code**. Keep the screen unlocked during the run.
2. **On the computer:** `git clone https://github.com/PratyushMishra-2nd/CleanYourPhone && cd CleanYourPhone`,
   open your assistant there, paste [`PROMPT.md`](PROMPT.md) with your phone model and pairing code.
3. **Read the report, pick what goes.** The assistant runs only what you approve, then shows before and after.

**Claude Code users:** copy `skill/phone-clean` into `~/.claude/skills/` and type `/phone-clean`.

## Ask in plain language

Run `cyp index` once, then just say what you want; the assistant turns it into `cyp find` filters, shows totals,
and deletes only after you say yes.

- "What's taking space since last month?" runs `cyp find --since 1m --group-by app`.
- "Keep my passport and Aadhaar photos, delete other document scans." runs
  `cyp find --kind image --check-content --tag document --not-tag 'id-*' --out list.txt`. `--check-content` reads only
  the images the other filters match, each once (results are cached), with local OCR.
- Every `cyp clean files` run checks the images in its list for identity documents first and leaves those out
  (written to `logs/<stamp>-guarded-list.txt`). If the check can't run it refuses; `--no-id-guard` skips it.
- "Delete old WhatsApp videos I sent." runs `cyp find --app whatsapp --kind video --tag sent-copy --before 6m --out list.txt`.
- "Delete everything from groups I left." Without root WhatsApp's chat database can't be read, so `cyp wa-chats`
  lists chats by size and you get the exact Manage storage taps.

**NVIDIA graphics card?** Text reading runs about 20x faster on it (measured on an RTX 4050 laptop: about 0.8 s per
text-heavy image instead of 15-30 s on the CPU). Swap in the GPU build; `cyp` picks it up by itself:

```bash
pip uninstall -y onnxruntime
pip install "onnxruntime-gpu[cuda,cudnn]"   # about 2-3 GB, brings its own CUDA libraries
```

Other Windows GPUs (AMD, Intel): `pip uninstall -y onnxruntime && pip install onnxruntime-directml` (about 4x
the CPU in our test). Apple silicon uses Core ML through the standard `onnxruntime` (untested).

The index is a local SQLite file (`reports/index.db`, git-ignored) holding paths, sizes, dates and tags only, never file contents.
`cyp find` never deletes; `--out` writes a list for `cyp clean files`, which has `--dry-run` and refuses protected paths.

## By hand

```bash
pip install .                          # or run from the repo with `python -m cyp`; add .[review] for the image pass
adb pair <IP:PORT> <CODE>              # first time only (Wireless debugging)
cyp connect                            # prints the serial of the phone (USB or Wi-Fi)
cyp scan                               # read-only report -> reports/<phone>-<date>/scan.txt
cyp dupes                              # duplicates -> dupes-extra-copies.txt
cyp review --out cand.csv              # optional: local image pass (needs .[review])
cyp review-list --candidates cand.csv  # neutral list of files to review (path, size, date)
cyp index                              # local index of every file (metadata only)
cyp find --since 1m --group-by app     # what grew recently; see `cyp find --help`
cyp clean caches                       # clear app caches
cyp clean files   my-list.txt          # delete paths you approved
cyp clean move    my-list.txt ~/phone-backup   # copy to computer, verify, then delete on the phone
cyp clean disable lists/my-bloat.txt   # disable packages
cyp restore all                        # re-enable everything disabled from this computer
```

Every `clean` and `restore` command takes `--dry-run`. Reports go to `reports/`, logs to `logs/`
(both git-ignored). `--serial` picks a device when several are connected.

Run the tests (no phone needed, adb is mocked): `pip install .[dev] && pytest -q`.

## Safety

- `clean files` refuses paths outside shared storage (`/sdcard/`), app-private folders and the live WhatsApp chat database.
- `clean disable` refuses anything in [`lists/never-touch.txt`](lists/never-touch.txt) and your current
  launcher, SMS, dialer, browser, assistant and keyboard. Packages are disabled, never uninstalled.
- Reports and logs contain your file paths and stay on your computer (git-ignored).

## Troubleshooting

| Problem | Fix |
|---|---|
| `device offline` or connection refused after a while | Many phones switch Wireless debugging off when the screen locks. Keep the screen on, or use a USB cable. Re-run `cyp connect`: it finds the new port itself. |
| Phone not listed over USB | Set USB mode to **File transfer** in the notification shade, accept "Allow USB debugging?", try another cable. |
| `adb pair` fails with `protocol fault` | The pairing dialog closed or timed out. Open it again and pair while it is on screen. |

## Contributing

- **Bloat packages:** add them to `lists/bloat-<brand>.txt` (create the file for a new brand) with a `safe` or `ask`
  verdict and a short note. Only list packages you disabled and then used the phone for a few days without problems.
- **Never** include scan reports, file paths, or anything from your own storage.
