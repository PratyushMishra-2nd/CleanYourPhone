# Device profiles

One folder per tested phone model: `devices/<brand>-<model>/`, copied from [`_template/`](_template/).

| File | What goes in it |
|---|---|
| `device.json` | Brand, model, Android version, OEM skin, test date, quirks |
| `debloat.txt` | Packages disabled with `scripts/clean.sh disable` and used for a few days without problems |

New packages that apply to a whole brand belong in `lists/bloat-<brand>.txt` with a `safe` or `ask` verdict,
so every phone of that brand benefits. Never include file paths, scan reports, or anything personal.
