#!/usr/bin/env bash
# Download open-source forensic test datasets into test_data/ (excluded from Git).
# Usage:
#   ./download_test_data.sh                      # 'full' profile (~290 MB)
#   ./download_test_data.sh --profile minimal    # 'minimal' profile (~30 MB)
#   ./download_test_data.sh --profile light      # 'light' profile (~90 MB)
#   ./download_test_data.sh --verify             # verify SHA256SUMS without downloading
#   ./download_test_data.sh --force              # re-download existing files
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
TEST_DATA_DIR="$SCRIPT_DIR/test_data"

PROFILE="full"
FORCE=0
VERIFY_ONLY=0
TMP_MVT_DIR=""
CURRENT_TMP_FILE=""

cleanup() {
    if [ -n "${CURRENT_TMP_FILE:-}" ] && [ -f "$CURRENT_TMP_FILE" ]; then
        rm -f "$CURRENT_TMP_FILE"
    fi
    if [ -n "${TMP_MVT_DIR:-}" ] && [ -d "$TMP_MVT_DIR" ]; then
        rm -rf "$TMP_MVT_DIR"
    fi
}
trap cleanup EXIT

show_help() {
    cat <<'EOF'
Usage: ./download_test_data.sh [OPTIONS]

Download open-source forensic samples into test_data/ (Digital Corpora, dfVFS,
Plaso, wa-crypt-tools, iLEAPP/ALEAPP, autopsy-udfr, MVT, exif-samples) used by
the test suite, CLI tools, and REST API.

Options:
  --profile <name>   Select dataset profile to download (default: full):
                       minimal (or 1)  ~30 MB   1 small sample per category
                       light   (or 2)  ~90 MB   all small samples (no >50 MB files)
                       full    (or 3)  ~290 MB  Level 1 (+ vss.raw, bdetogo.raw, nromanoff.pst)
  --force            Re-download and overwrite already existing files
  --verify           Only verify test_data/SHA256SUMS without downloading
  -h, --help         Show this help message

Passwords for encrypted test samples:
  02_cifrati/bdetogo.raw              -> bde-TEST
  02_cifrati/luks1.raw, luks2.raw     -> luksde-TEST  (luks2 requires cryptsetup)
  02_cifrati/apfs_encrypted.dmg       -> apfs-TEST
  05_mobile/android_backup/backup2.ab -> 123456
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --profile)
            [ $# -ge 2 ] || { echo "Error: --profile requires an argument" >&2; exit 1; }
            PROFILE="$2"
            shift 2
            ;;
        --profile=*)
            PROFILE="${1#--profile=}"
            shift
            ;;
        --force)
            FORCE=1
            shift
            ;;
        --verify)
            VERIFY_ONLY=1
            shift
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            echo "Unrecognized option: $1" >&2
            show_help >&2
            exit 1
            ;;
    esac
done

case "$PROFILE" in
    minimal|1) LEVEL=1 ;;
    light|2)   LEVEL=2 ;;
    full|3)    LEVEL=3 ;;
    *)
        echo "Invalid profile: '$PROFILE' (use minimal, light, or full)" >&2
        exit 1
        ;;
esac

require_command() {
    command -v "$1" >/dev/null 2>&1 || {
        echo "Error: required command '$1' not found in PATH." >&2
        exit 1
    }
}

verify_checksums() {
    if [ ! -f "$TEST_DATA_DIR/SHA256SUMS" ]; then
        echo "Error: $TEST_DATA_DIR/SHA256SUMS not found." >&2
        return 1
    fi
    echo "Verifying checksums in $TEST_DATA_DIR/SHA256SUMS..."
    (cd "$TEST_DATA_DIR" && sha256sum -c --quiet SHA256SUMS)
    local file_count
    file_count=$(wc -l < "$TEST_DATA_DIR/SHA256SUMS")
    echo "OK: all $file_count files verified."
}

require_command sha256sum

if [ "$VERIFY_ONLY" -eq 1 ]; then
    verify_checksums
    exit 0
fi

require_command curl
require_command git

download_file() {
    local rel_path="$1"
    local url="$2"
    local dest_path="$TEST_DATA_DIR/$rel_path"
    mkdir -p "$(dirname "$dest_path")"
    if [ "$FORCE" -eq 0 ] && [ -s "$dest_path" ]; then
        echo "[skip] $rel_path"
        return 0
    fi
    echo "[download] $rel_path"
    CURRENT_TMP_FILE="$dest_path.tmp"
    curl -fsSL --retry 3 --retry-delay 2 -o "$CURRENT_TMP_FILE" "$url"
    mv "$CURRENT_TMP_FILE" "$dest_path"
    CURRENT_TMP_FILE=""
}

download_mvt_fixtures() {
    local android_dest="$TEST_DATA_DIR/05_mobile/android_backup"
    local ios_dest="$TEST_DATA_DIR/05_mobile/ios_backup"
    if [ "$FORCE" -eq 0 ] && [ -s "$android_dest/backup2.ab" ] && [ -s "$ios_dest/Manifest.db" ]; then
        echo "[skip] 05_mobile/android_backup/ and 05_mobile/ios_backup/ (MVT)"
        return 0
    fi
    echo "[download] MVT artifacts (05_mobile/android_backup/, 05_mobile/ios_backup/)"
    TMP_MVT_DIR="$(mktemp -d)"
    git clone --depth 1 --filter=blob:none --sparse -q \
        https://github.com/mvt-project/mvt.git "$TMP_MVT_DIR"
    git -C "$TMP_MVT_DIR" sparse-checkout set tests/artifacts/android_backup tests/artifacts/ios_backup
    rm -rf "$android_dest" "$ios_dest"
    mkdir -p "$TEST_DATA_DIR/05_mobile"
    cp -r "$TMP_MVT_DIR/tests/artifacts/android_backup" "$android_dest"
    cp -r "$TMP_MVT_DIR/tests/artifacts/ios_backup" "$ios_dest"
    rm -rf "$TMP_MVT_DIR"
    TMP_MVT_DIR=""
}

DIGITAL_CORPORA_BASE="https://digitalcorpora.s3.amazonaws.com/corpora/drives"
DFVFS_BASE="https://raw.githubusercontent.com/log2timeline/dfvfs/main/test_data"
PLASO_RAW_BASE="https://github.com/log2timeline/plaso/raw/main/test_data"
PLASO_MEDIA_BASE="https://raw.githubusercontent.com/log2timeline/plaso/main/test_data"
WA_CRYPT_BASE="https://raw.githubusercontent.com/ElDavoo/wa-crypt-tools/main/tests/res"
ILEAPP_BASE="https://github.com/abrignoni/iLEAPP/raw/main/admin/test/cases/data"
ALEAPP_BASE="https://github.com/abrignoni/ALEAPP/raw/main/admin/test/cases/data"
UFDR_URL="https://raw.githubusercontent.com/FlorianRudolf/autopsy-udfr/main/testdata/test.ufdr"
EXIF_BASE="https://raw.githubusercontent.com/ianare/exif-samples/master/jpg/gps"

echo "=== Downloading test_data (profile: $PROFILE, level $LEVEL/3) ==="

# --- Level 1: Minimal (~30 MB) ---
download_file "01_dischi/nps-2010-emails.E01" "$DIGITAL_CORPORA_BASE/nps-2010-emails/nps-2010-emails.E01"
download_file "01_dischi/nps-2010-emails.txt" "$DIGITAL_CORPORA_BASE/nps-2010-emails/nps-2010-emails.txt"
download_file "01_dischi/ntfs1-gen1.E01"      "$DIGITAL_CORPORA_BASE/nps-2009-ntfs1/ntfs1-gen1.E01"
download_file "01_dischi/narrative.txt"       "$DIGITAL_CORPORA_BASE/nps-2009-ntfs1/narrative.txt"
download_file "01_dischi/ext2.vmdk"           "$DFVFS_BASE/ext2.vmdk"

download_file "02_cifrati/apfs_encrypted.dmg" "$DFVFS_BASE/apfs_encrypted.dmg"

download_file "04_chat/msgstore.db"           "$WA_CRYPT_BASE/msgstore.db"

download_file "05_mobile/testdata.whatsApp.whatsAppMessages.josh_ios15_ffs.zip" \
              "$ILEAPP_BASE/whatsApp/testdata.whatsApp.whatsAppMessages.josh_ios15_ffs.zip"
download_file "05_mobile/android_ffs_aleapp/testdata.smsmms.get_sms_mms_combined.anne_a15.zip" \
              "$ALEAPP_BASE/smsmms/testdata.smsmms.get_sms_mms_combined.anne_a15.zip"
download_file "05_mobile/ufdr_autopsy_udfr/test.ufdr" "$UFDR_URL"
download_mvt_fixtures

for filename in DSCN0010.jpg DSCN0012.jpg DSCN0021.jpg; do
    download_file "06_media/$filename" "$EXIF_BASE/$filename"
done
for filename in Document.docx example.lnk NTUSER.DAT SysEvent.Evt; do
    download_file "06_media/documenti_e_artefatti/$filename" "$PLASO_MEDIA_BASE/$filename"
done

# --- Level 2: Light (~90 MB) ---
if [ "$LEVEL" -ge 2 ]; then
    for filename in ext2.E01 ext2.split.E01 ext2.split.E02 ntfs-fixed.vhdx ext2.qcow2 gpt.raw lvm.raw; do
        download_file "01_dischi/$filename" "$DFVFS_BASE/$filename"
    done
    for filename in luks1.raw luks2.raw; do
        download_file "02_cifrati/$filename" "$DFVFS_BASE/$filename"
    done
    for filename in msgstore.db.crypt14 key msgstore.db.crypt15 encrypted_backup.key; do
        download_file "04_chat/$filename" "$WA_CRYPT_BASE/$filename"
    done
    download_file "05_mobile/testdata.sms.sms.josh_ios15_ffs.zip" \
                  "$ILEAPP_BASE/sms/testdata.sms.sms.josh_ios15_ffs.zip"
fi

# --- Level 3: Full (~290 MB) ---
if [ "$LEVEL" -ge 3 ]; then
    download_file "01_dischi/vss.raw"      "$DFVFS_BASE/vss.raw"
    download_file "02_cifrati/bdetogo.raw" "$DFVFS_BASE/bdetogo.raw"
    download_file "03_email/nromanoff.pst" "$PLASO_RAW_BASE/nromanoff%40stark-research-labs.com.pst"
fi

echo "=== Updating and verifying test_data/SHA256SUMS ==="
(
    cd "$TEST_DATA_DIR"
    find . -type f ! -name SHA256SUMS ! -name .gitkeep ! -name '*.tmp' | sort | sed 's|^\./||' | xargs sha256sum > SHA256SUMS.tmp
    mv SHA256SUMS.tmp SHA256SUMS
)
verify_checksums

echo "=== Done ==="
du -sh "$TEST_DATA_DIR"
echo "Encrypted sample passwords: bdetogo.raw=bde-TEST | luks1/luks2=luksde-TEST | apfs_encrypted.dmg=apfs-TEST | backup2.ab=123456"
