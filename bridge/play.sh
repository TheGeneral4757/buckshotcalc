#!/usr/bin/env bash
# Install only the bridge mod (no test bot) into the game, regenerate the hook pack, launch windowed.
# Start the calc first:  cd ~/GitHub/BuckshotCalc && .venv/bin/python -m buckshotcalc.tui.app
# Usage: ./play.sh [game_dir=./game]   (Steam later: pass the Steam game folder)
set -u
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
GAME="$(cd "${1:-${BR_GAME:-$HOME/GitHub/_ref/br-test/game}}" && pwd)"
SRC="${PROBE_SRC:-$HERE/probe-src}"
EXE="./Buckshot Roulette.x86_64"

pkill -x 'Buckshot Roulet' 2>/dev/null
mkdir -p "$GAME/mods"; rm -f "$GAME/mods/Calc-Probe.zip" "$GAME/mods/Calc-Bot.zip"
(cd "$SRC" && python3 -I -c "
import zipfile,os,sys
z=zipfile.ZipFile(sys.argv[1],'w')
for r,_,fs in os.walk('mods-unpacked'):
    for f in fs: z.write(os.path.join(r,f))
z.close()" "$GAME/mods/Calc-Probe.zip")
# the mod set changed, so the hook pack must be rebuilt (a stale one blocks hooks)
rm -f "$GAME/mod-hooks.zip"
(cd "$GAME" && timeout 240 "$EXE" --headless --quit-after 400 >/dev/null 2>&1 &)
prev=-1; stable=0
for _ in $(seq 1 120); do
  sleep 2
  sz=$(stat -c %s "$GAME/mod-hooks.zip" 2>/dev/null || echo 0)
  if [ "$sz" -gt 0 ] && [ "$sz" = "$prev" ]; then stable=$((stable+1)); else stable=0; fi
  prev=$sz
  [ $stable -ge 5 ] && break
done
pkill -x 'Buckshot Roulet' 2>/dev/null; sleep 1
[ -f "$GAME/mod-hooks.zip" ] || { echo "hook pack was not generated"; exit 1; }
cd "$GAME" && exec "$EXE"
