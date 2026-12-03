#!/bin/bash
# BUG-05 playback depends on the stock parameter smoother's fractional MAC.
# Assert the selected interpreter's guest arithmetic before running the sequencer.
set -euo pipefail
if [ "${1:-}" = --results ]; then
    dest=${2:?calibration results directory required}
    shift 2
else
    dest=${EMAC_RESULTS:?writable calibration directory required}
fi
python=${1:?ColdFire Python interpreter required}
shift
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$dest"

if "$python" "$here/emac_vectors.py" > "$dest/native.json"; then
    exec "$python" "$@"
fi

# Only this measured Linux build has a known faulty helper and structure layout.
lib=$("$python" - "$dest/native.json" <<'PY'
import hashlib
import json
import platform
import sys
from pathlib import Path

result = json.loads(Path(sys.argv[1]).read_text())
if (result["count"], result["fail_count"]) != (156, 152):
    raise SystemExit("BUG-05 unknown fractional MAC behavior; see native.json")
if sys.platform != "linux" or platform.machine() != "x86_64":
    raise SystemExit("BUG-05 cannot correct this CPU emulator; see native.json")
from unicorn.unicorn_py3.unicorn import uclib
library = Path(uclib._name).resolve(strict=True)
pinned = "4b45d53537257145016f6f639e2cbd042eb4f2f2a999c4c2f536c74ec4256bbb"
if hashlib.sha256(library.read_bytes()).hexdigest() != pinned:
    raise SystemExit(f"BUG-05 unverified ColdFire emulator at {library}")
print(library)
PY
)
printf '%s\n' "$lib" > "$dest/base-library.txt"
dest=$(cd "$dest" && pwd)
cc -O2 -fPIC -shared -Wall -Wextra -Werror -o "$dest/coldfire-emac.so" "$here/coldfire_emac.c"
export LIBUNICORN_PATH="$(dirname "$lib")"
export LD_PRELOAD="$dest/coldfire-emac.so${LD_PRELOAD:+:$LD_PRELOAD}"
"$python" "$here/emac_vectors.py" > "$dest/corrected.json"
exec "$python" "$@"
