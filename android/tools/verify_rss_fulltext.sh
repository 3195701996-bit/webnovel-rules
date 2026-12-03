#!/usr/bin/env bash
set -euo pipefail
serial=${1:?Pass the serial of the dedicated ReaderRss159 emulator}
adb_bin=${ADB:-adb}
device() { "$adb_bin" -s "$serial" "$@"; }
[[ "$serial" == emulator-* && "$(device emu avd name | head -1 | tr -d '\r')" == ReaderRss159 ]]
package=com.webnovel.mobile.inboxqa
device shell pm path "$package.test" | grep -q base.apk
[[ "$(device shell settings get global airplane_mode_on | tr -d '\r')" == 0 ]]
wifi=$(device shell settings get global wifi_on | tr -d '\r')
restore() {
    device shell cmd connectivity airplane-mode disable >/dev/null
    if [[ "$wifi" == 1 || "$wifi" == 2 ]]; then device shell svc wifi enable; else device shell svc wifi disable; fi
}
trap restore EXIT
logs=$(mktemp -d)
echo "验收日志 $logs"
run() {
    device shell am instrument -w -e class "com.webnovel.mobile.RssFullTextDeviceTest#$1" \
        "$package.test/androidx.test.runner.AndroidJUnitRunner" | tee "$logs/$1.log"
    grep -Fq 'OK (1 test)' "$logs/$1.log"
}
run chooseOneFeedAndPreserveReadMarks
device shell cmd connectivity airplane-mode enable
device shell svc wifi disable
device shell am force-stop "$package"
run coldOfflineReaderAndIssueAgree
