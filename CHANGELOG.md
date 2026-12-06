# Changelog

## [1.1.0](https://github.com/TheGeneral4757/buckshotcalc/compare/v1.0.1...v1.1.0) (2026-12-06)


### Features

* **tui:** watch view grows with the terminal ([232c9e8](https://github.com/TheGeneral4757/buckshotcalc/commit/232c9e842e97e1041d4178f78647801e04a6b4de))

## [1.0.1](https://github.com/TheGeneral4757/buckshotcalc/compare/v1.0.0...v1.0.1) (2026-10-28)

Windows and macOS support, and the solver's reload table now ships in the package.


### Features

* cross-platform: Windows and macOS CI, Windows quick start, portable `start.sh`, spawn-safe `__main__` ([f8e2ccb](https://github.com/TheGeneral4757/buckshotcalc/commit/f8e2ccb))
* ship the reload table in the package, document the long builds ([e97d352](https://github.com/TheGeneral4757/buckshotcalc/commit/e97d352))

### Bug Fixes

* `reload_bench` imports cleanly on Windows (no `resource` module) ([4682543](https://github.com/TheGeneral4757/buckshotcalc/commit/4682543))
* pin `rules.toml` to LF (it is hashed byte for byte), portable devnull in tests ([a39a259](https://github.com/TheGeneral4757/buckshotcalc/commit/a39a259))
* tests: utf-8 devnull so box drawing survives on Windows ([cbad6fc](https://github.com/TheGeneral4757/buckshotcalc/commit/cbad6fc))

## 1.0.0 (2026-10-28)

First release: an exact expectimax solver for Buckshot Roulette (Double or Nothing and base modes), a calculator-only CLI, an optional Textual TUI, a Monte Carlo validation harness and a live game bridge.


### Features

* exact expectimax solver with optional TUI ([ab59883](https://github.com/TheGeneral4757/buckshotcalc/commit/ab59883))
* quick start README, calc-only CLI, formal contributing and AI disclosure ([f1ef6a4](https://github.com/TheGeneral4757/buckshotcalc/commit/f1ef6a4))
