#!/usr/bin/env bash
# Dedicated qualified Linux x86_64 builder. No VM, dependency installation or fetching.
set -eo pipefail
usage() { echo 'Usage: build-cf.sh STAGED_AOSP NEW_WORK_DIR'; }
if [[ "$1" == --help || "$1" == -h ]]; then usage; exit 0; fi
if (( $# != 2 || EUID == 0 )); then usage >&2; echo 'Use a normal user.' >&2; exit 2; fi
top=$(realpath -e -- "$1")
parent=$(realpath -e -- "$(dirname -- "$2")")
name=$(basename -- "$2")
work="$parent/$name"
case "$name" in ''|.|..) usage >&2; exit 2;; esac
case "$work/" in "$top/"*) echo 'Output must be outside the Android source tree.' >&2; exit 2;; esac
if [[ "$work$top" == *[[:space:]]* || -e "$work" || -L "$work" ]]; then
  echo 'Use a new private work directory and AOSP builder paths without spaces.' >&2; exit 2
fi
root=$(realpath -e -- "$(dirname -- "$0")")
# Only a lightweight host gate before creating any workspace; no bypass on a gaming host.
python3 -IB - "$root" "$parent" <<'PY'
import sys
sys.path.insert(0,sys.argv[1])
from gate import host_state
s=host_state(sys.argv[2], True)
if not s["ready"]:
    sys.exit("Builder requirements not met: " + ", ".join(k for k,v in s["checks"].items() if not v))
PY
umask 077
mkdir -- "$work"
mkdir -- "$work/tmp"
python3 -IB "$root/cf_builder.py" source "$top" > "$work/pre-build-source.json"
stamp=$(git -C "$top/.repo/manifests" show -s --format=%ct HEAD)
number=$(python3 -IB - "$work/pre-build-source.json" <<'PY'
import hashlib,sys
print("optios.cf."+hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest()[:16])
PY
)
env -i HOME="$HOME" USER="$(id -un)" PATH=/usr/bin:/bin LANG=C.UTF-8 LC_ALL=C.UTF-8 TZ=UTC \
  BUILD_USERNAME=optimulator BUILD_DATETIME="$stamp" BUILD_NUMBER="$number" \
  TMPDIR="$work/tmp" OUT_DIR="$work/out" DIST_DIR="$work/out/dist" bash -e -o pipefail -c '
    top=$1; work=$2; root=$3; number=$4
    cd "$top"
    source build/envsetup.sh
    lunch optios_cf_x86_64-trunk_staging-userdebug
    [[ "$(get_build_var TARGET_PRODUCT)" == optios_cf_x86_64 ]]
    [[ "$(get_build_var TARGET_DEVICE)" == vsoc_x86_64_only ]]
    [[ "$(get_build_var TARGET_BUILD_VARIANT)" == userdebug ]]
    [[ "$(get_build_var TARGET_ARCH)" == x86_64 ]]
    [[ "$ANDROID_PRODUCT_OUT" == "$work/out/target/product/vsoc_x86_64_only" ]]
    # r36: hosttar builds the tar; dist_files (via droid) publishes it.
    # superimage_dist builds from target-files, like updatepackage, not from dev images.
    m -j8 droid target-files-package updatepackage hosttar superimage_dist aapt2 dist
    python3 -IB "$root/cf_builder.py" seal "$top" "$work/out/dist" \
      "$work/pre-build-source.json" "$ANDROID_HOST_OUT/bin/aapt2" "$number"
  ' optios-cf "$top" "$work" "$root" "$number" 2>&1 | tee "$work/private-build.log"
