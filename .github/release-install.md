### Install

**From the wheel below** (leave out `[tui]` for the calculator only; needs Python 3.11 or newer on Linux, Windows or macOS):

```sh
curl -LO https://github.com/TheGeneral4757/buckshotcalc/releases/download/@TAG@/buckshotcalc-@VERSION@-py3-none-any.whl
curl -LO https://github.com/TheGeneral4757/buckshotcalc/releases/download/@TAG@/SHA256SUMS
sha256sum -c --ignore-missing SHA256SUMS
pipx install "./buckshotcalc-@VERSION@-py3-none-any.whl[tui]"
```

Then run `buckshotcalc --help` or `buckshotcalc-tui` (use Windows Terminal on Windows). The solver's reload table ships in the package, so there is nothing to build. The live game bridge (`start.sh`) is Linux-only and needs a git clone; see the [README](https://github.com/TheGeneral4757/buckshotcalc#readme).
