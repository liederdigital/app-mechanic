#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

: "${CODESIGN_IDENTITY:?Set CODESIGN_IDENTITY to your Developer ID Application identity}"
: "${NOTARY_PROFILE:?Set NOTARY_PROFILE to your notarytool Keychain profile}"

source .venv/bin/activate
rm -rf build dist
python3 setup.py py2app

app="dist/App Mechanic.app"
sign() {
    codesign --force --verify --sign "$CODESIGN_IDENTITY" --options runtime --timestamp "$1"
}

# Sign nested binaries before their containing frameworks and the outer bundle.
while IFS= read -r -d '' item; do
    sign "$item"
done < <(find "$app" -depth \( -type f \( -name "*.dylib" -o -name "*.so" \) -o -type d -name "*.framework" \) -print0)
while IFS= read -r -d '' item; do
    sign "$item"
done < <(find "$app/Contents/MacOS" -type f ! -name "App Mechanic" -print0)
sign "$app"
codesign --verify --deep --strict "$app"

ditto -c -k --keepParent --norsrc "$app" dist/AppMechanic-Submit.zip
xcrun notarytool submit dist/AppMechanic-Submit.zip --keychain-profile "$NOTARY_PROFILE" --wait
xcrun stapler staple "$app"
version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Contents/Info.plist")
ditto -c -k --keepParent --norsrc "$app" "dist/AppMechanic-v${version}-Signed.zip"
