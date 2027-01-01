#!/bin/bash
# Life Mandate for the iPhone and iPad, on a Mac: from the private file our own server made (server/deploy.sh, ios_project) to TestFlight. Run by
# the workflow life-testflight.yml of the public iPhone builder repo, in the folder where that file was unpacked:
#   project/ (the Xcode project Godot wrote on the server; the game file in it is locked)  ci/ (this file and asc.py)
#   keys/ (asc-key.p8 asc-key-id asc-issuer-id apple-team-id)  IOS_INPUT.json {"version","build","source"}
# No game code and no key to it comes here. That repository's logs are public: nothing private is printed. TestFlight only: App Review comes after
# the owner has played it. UPLOAD=false: only sees whether it can be built and signed.
set -euo pipefail
HERE="$PWD"; mkdir -p dist
export ASC_KEYS="$HERE/keys" ASC_STATE="${RUNNER_TEMP:-/tmp}/life-ios-signing/state.json"
TEAM="$(tr -d '\r\n ' < keys/apple-team-id)"; KEY_ID="$(tr -d '\r\n ' < keys/asc-key-id)"; ISSUER="$(tr -d '\r\n ' < keys/asc-issuer-id)"
VERSION="$(python3 -c 'import json;print(json.load(open("IOS_INPUT.json"))["version"])')"; BUILD="$(python3 -c 'import json;print(json.load(open("IOS_INPUT.json"))["build"])')"
export BUILD
ASC="python3 ci/asc.py"
said() { echo "== $(date -u +%H:%M:%S) $1"; }
trouble() { [ -s "$1" ] || { echo "::error title=$2::no log"; exit 1; }; { grep -E "error:|Error|failed" "$1" || tail -15 "$1"; } | tail -25 | cut -c1-280 | while IFS= read -r l; do echo "::error title=$2::$l"; done; exit 1; }

said "Life Mandate $VERSION ($BUILD): is the app at Apple?"
$ASC bundle
if ! $ASC app | grep -q "is there"; then echo "::error::The app is not in App Store Connect"; exit 1; fi
test -d project/LifeMandate.xcodeproj && du -h project/LifeMandate.pck | cut -f1
x=$(ls -d /Applications/Xcode_*.app 2>/dev/null | grep -v -i beta | sort -V | tail -1); [ -z "$x" ] || sudo xcode-select -s "$x"
xcodebuild -version

said "certificate and profile"
$ASC setup
# (the Mac's own bash is 3.2, which reads nothing from ". <(...)": by way of a file)
grep -E '^IOS_(PROFILE_NAME|KEYCHAIN)=' "$GITHUB_ENV" | sed -E 's/=(.*)$/="\1"/' > "$RUNNER_TEMP/life-ios-names"; . "$RUNNER_TEMP/life-ios-names"; rm -f "$RUNNER_TEMP/life-ios-names"

said "building"
( cd project && xcodebuild -project LifeMandate.xcodeproj -scheme LifeMandate -configuration Release -destination 'generic/platform=iOS' \
    -archivePath "$RUNNER_TEMP/LifeMandate.xcarchive" DEVELOPMENT_TEAM="$TEAM" CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY="Apple Distribution" \
    PROVISIONING_PROFILE_SPECIFIER="$IOS_PROFILE_NAME" OTHER_CODE_SIGN_FLAGS="--keychain $IOS_KEYCHAIN" archive > "$HERE/dist/archive.log" 2>&1 ) || trouble dist/archive.log archive

said "packing"
cat > "$RUNNER_TEMP/ExportOptions.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>method</key><string>app-store-connect</string>
  <key>destination</key><string>export</string>
  <key>teamID</key><string>$TEAM</string>
  <key>signingStyle</key><string>manual</string>
  <key>signingCertificate</key><string>Apple Distribution</string>
  <key>provisioningProfiles</key><dict><key>com.lifemandate.game</key><string>$IOS_PROFILE_NAME</string></dict>
  <key>uploadSymbols</key><true/>
  <key>manageAppVersionAndBuildNumber</key><false/>
</dict></plist>
PLIST
xcodebuild -exportArchive -archivePath "$RUNNER_TEMP/LifeMandate.xcarchive" -exportOptionsPlist "$RUNNER_TEMP/ExportOptions.plist" -exportPath "$HERE/dist/ios-out" > dist/export.log 2>&1 || trouble dist/export.log export
IPA=$(ls dist/ios-out/*.ipa | head -1); echo "the app is $(( $(stat -f %z "$IPA") / 1048576 )) MB"

mkdir -p "$HOME/.appstoreconnect/private_keys"; cp keys/asc-key.p8 "$HOME/.appstoreconnect/private_keys/AuthKey_$KEY_ID.p8"; chmod 600 "$HOME/.appstoreconnect/private_keys/AuthKey_$KEY_ID.p8"
if [ "${UPLOAD:-true}" != "true" ]; then
  said "asking Apple whether it would take it (nothing is sent)"
  xcrun altool --validate-app -f "$IPA" -t ios --apiKey "$KEY_ID" --apiIssuer "$ISSUER" --output-format normal > dist/check.log 2>&1 || trouble dist/check.log check
  echo "It can be built and signed, and Apple finds nothing wrong with it. Nothing was sent."
  exit 0
fi
said "sending it to TestFlight"
xcrun altool --upload-app -f "$IPA" -t ios --apiKey "$KEY_ID" --apiIssuer "$ISSUER" --output-format normal > dist/upload.log 2>&1 || trouble dist/upload.log upload
echo "Sent $VERSION ($BUILD) to App Store Connect."
$ASC cleanup

said "internal testing"
$ASC testers
