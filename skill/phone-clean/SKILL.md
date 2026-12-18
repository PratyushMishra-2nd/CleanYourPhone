---
name: phone-clean
description: Clean an Android phone over Wireless debugging (ADB) with no root - scan storage, clear app caches, prune WhatsApp media and old chat backups, remove duplicates, build a private "files to review" list, and disable preinstalled bloat with a one-line restore. Use when the user asks to clean, free up space on, or debloat an Android phone, or types /phone-clean.
---

# phone-clean

The tool is the `cyp` Python CLI in the CleanYourPhone repo. Set `REPO` to its path (clone https://github.com/PratyushMishra-2nd/CleanYourPhone if missing) and run everything from there as `python -m cyp <command>` (or `cyp <command>` after `pip install .`). Needs `adb` (platform-tools) and Python 3.10+. Reports go to `reports/`, logs to `logs/`; `--root` changes that base folder.

## Hard rules

1. **Scan first, change nothing** until the user has seen the report and said which actions to run.
2. **Every deletion goes through a list the user approved.** Never delete by pattern on the fly.
3. **Never `pm uninstall`.** Only `pm disable-user` via `python -m cyp clean disable`, so `python -m cyp restore` can undo it. Never edit `lists/never-touch.txt` to get past a block.
4. **The review list is neutral.** It merges big files and the local classifier's picks with no labels, scores or reasons. Never describe, guess at, or comment on what a file in it contains. Never open, view or display those images. Present rows as file, size, date, and ask keep or delete.
5. **Private data stays local.** Images stream from the phone straight into the local classifier in memory (`python -m cyp review`); nothing is written to disk but paths. Nothing is uploaded. Reports and logs are git-ignored.
6. **App-private data is out of reach without root** (WhatsApp message text, other apps' storage). Say so and give tap steps instead of trying.
7. Clean up temp files on the phone (`/data/local/tmp/cyp*`) and the computer when done.

## Flow

### 1. Connect
- Already paired: `python -m cyp connect` prints the serial (USB or Wi-Fi; finds the changing port over mDNS). Other commands find the phone themselves; use `--serial` if several are connected.
- Not paired: the user opens Developer options > Wireless debugging > Pair device with pairing code and tells you the 6-digit code. Find the pairing port with `adb mdns services` (`_adb-tls-pairing`), run `adb pair IP:PORT CODE`, then `python -m cyp connect`.
- Tell the user to keep the screen unlocked: many phones switch Wireless debugging off on lock. On `device offline` or refused, re-run `python -m cyp connect`.

### 2. Scan (read-only)
```
python -m cyp scan       # storage, folders, WhatsApp, chat backups, caches, APKs, bloat -> reports/<id>/scan.txt
python -m cyp dupes      # byte-identical files, hashed on the phone
```
Optional, only if the user agrees to the private review pass:
```
python -m cyp review --out ~/cyp-work/candidates.csv   # streams phone -> classifier, nothing hits disk (needs: pip install .[review])
python -m cyp review-list --candidates ~/cyp-work/candidates.csv
```
Without it: `python -m cyp review-list` (big files only).

### 3. Report
One table, biggest win first: category, space, risk, what happens. Categories:

| Category | Action | Risk |
|---|---|---|
| App caches | `clean caches` | none (apps feel slower for a day while they rebuild; say so, and don't suggest doing it often) |
| Thumbnail caches (`.thumbnails`) | approved list | none, regenerate |
| Game asset packs (`Android/obb`) | report only; delete only if the game is uninstalled or the user accepts a re-download | low |
| Old WhatsApp chat backups (`Databases/msgstore-YYYY-MM-DD.*`) | delete all but `msgstore.db.crypt14` | none |
| WhatsApp media older than N days | approved list | user reviews |
| WhatsApp `Sent/` copies | approved list | low, the recipient still has them |
| Exact duplicates | `dupes-extra-copies.txt` (one copy always kept, the one in DCIM/Pictures/Documents first; hidden app folders never scanned) | none |
| Files to review (big files + classifier picks, merged) | per-row keep/delete | user decides each |
| Old APKs, downloads older than 90 days | approved list | low |
| Preinstalled bloat | `clean disable`, `safe` rows by default, `ask` rows only if the user says | low, reversible |

End with total space recoverable and free space before -> after.

### 4. Act on what the user approved
- Write the approved paths to a list file in the report folder, run `python -m cyp clean --dry-run files <list>`, show the count and MB, then `python -m cyp clean files <list>`. The tool refuses anything outside shared storage, `Android/data`, `Android/obb` and the live WhatsApp database; never work around a refusal.
- Offer `python -m cyp clean move <list> <pc folder>` for anything the user is unsure about.
- Never run raw `adb shell` commands with file paths built by hand; use the tool, which quotes every path.
- For the review list: show `review.md`, collect the numbers to delete, write only those paths.
- Bloat: write chosen packages to a file, `python -m cyp clean --dry-run disable <file>`, then `python -m cyp clean disable <file>`. Report the undo command (`python -m cyp restore <log>`).

### 5. Verify and close
Re-run `python -m cyp scan` (or `adb shell df -h /storage/emulated`), report before -> after, list what was done, delete temp files.

### Optional extras (offer, never default)
- Ad-blocking Private DNS: `adb shell settings put global private_dns_mode hostname` and `adb shell settings put global private_dns_specifier dns.adguard-dns.com`. Undo: `private_dns_mode opportunistic`. Ask first: some work/college Wi-Fi blocks custom DNS.
- Battery: point the user to Settings > Battery > usage per app before disabling anything for battery reasons.
- Never suggest RAM cleaners or task killers; Android manages memory itself.

## Plain-language requests

When the user asks in their own words ("what's taking space?", "delete old stuff from X"), translate the sentence into `cyp find` filters yourself. The tool underneath is the local phone index: `cyp index` lists every file once (metadata and tags only, no contents), `cyp find` queries it and never deletes. `cyp find` warns when the index is older than 24h; re-run `cyp index`.

Filters (all combinable): `--since/--before 30d|2w|6m|1y|YYYY-MM-DD`, `--app`, `--kind`, `--in /sdcard/...`, `--name 'GLOB'`, `--min-size/--max-size 10M`, `--tag`, `--not-tag` (trailing `*` ok), `--group-by app|kind|folder|month|tag`, `--top N`, `--sort size|date`, `--out list.txt`. Apps: whatsapp, whatsapp-business, telegram, camera, screenshots, downloads, documents, instagram, snapchat, music, movies, other. Kinds: image, video, audio, document, archive, apk, other. Tags: document, id-* (ID documents), screenshot, sent-copy, review, near-dup, blurry.

Recipes:
- **"What's taking space since last month?"** `cyp index`, then `cyp find --since 1m --group-by app`, then drill into the biggest: `cyp find --since 1m --app whatsapp --group-by folder`, then `--top 20` for single files. Report the table; change nothing.
- **"Keep my passport and Aadhaar photos, delete other document scans."** `cyp index`, then `cyp find --kind image --check-content --tag document --not-tag 'id-*' --out reports/list.txt`. `--check-content` runs local OCR on only the images the other filters match, each once (cached; tags only, text is never stored). Narrow with `--app`, `--in` or `--before` first so it reads hundreds of images, not the whole phone. Don't run `cyp tag-docs` over everything. Show the total and a sample of file names, then `cyp clean --dry-run files reports/list.txt`, then ask. Delete only after a yes.
- **"Delete old WhatsApp videos I sent."** `cyp find --app whatsapp --kind video --tag sent-copy --before 6m --out reports/list.txt`, show totals, dry run, ask. Use the user's own cutoff if they give one.
- **"Delete everything from groups I left."** Without root this can't be done automatically: WhatsApp's chat database is encrypted, so files can't be mapped to chats. Run `cyp wa-chats` to show chats by size, let the user name the dead ones, then give the taps: WhatsApp > Settings > Storage and data > Manage storage > pick the chat > select all > delete (or long-press the chat > Delete chat).
- **"Clear out old screenshots and blurry or duplicate photos."** `cyp find --tag screenshot --before 3m`, or `--tag blurry` / `--tag near-dup` (these tags exist after `cyp index --blur ... --near-dups ...` or `--import-review ...`). Show totals and ask.

Rules for this section:
- Always show the total (files and MB) and a few sample names, then get a yes before any delete. Deletion is only ever `cyp clean files <list>`, after `--dry-run`.
- ID documents (`id-*` tags) are never in a delete list unless the user names them explicitly. Keep `--not-tag 'id-*'` on any document delete.
- `cyp clean files` runs an ID guard by default: it checks the images in the list (only those not checked before) and leaves out ID documents, saving them to `logs/<stamp>-guarded-list.txt`. Tell the user how many were kept. Use `--no-id-guard` only when the user explicitly wants an ID document deleted. If the guard can't run (no OCR installed), the delete is refused; install `.[review]` rather than skipping the guard.
- Never print OCR text or describe what an image shows. Present rows as file, size and date. The neutral review rules above still apply.
- `--out` leaves out paths the tool refuses (app-private folders, the live WhatsApp database) and says how many.

## Things only the user can do (give steps)
- Delete whole dead WhatsApp chats: WhatsApp > Settings > Storage and data > Manage storage > pick chat > select all > delete. Or long-press chat > Delete chat.
- Clear one app's private storage: Settings > Apps > app > Storage > Clear storage (logs out of that app).
