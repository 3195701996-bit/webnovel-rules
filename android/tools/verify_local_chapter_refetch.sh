#!/usr/bin/env bash
set -euo pipefail
serial=${1:?pass the dedicated ReaderChapterRefetch emulator serial}
device() { "${ADB:-adb}" -s "$serial" "$@"; }
[[ "$serial" == emulator-* && "$(device emu avd name | head -1 | tr -d '\r')" == ReaderChapterRefetch ]]
package=com.webnovel.mobile.chapterrefetchqa
device shell pm path "$package.test" | grep -q base.apk
[[ "$(device shell settings get global airplane_mode_on | tr -d '\r')" == 0 ]]
wifi=$(device shell settings get global wifi_on | tr -d '\r')
restore() {
    device shell cmd connectivity airplane-mode disable
    if [[ "$wifi" == 1 || "$wifi" == 2 ]]; then device shell svc wifi enable; else device shell svc wifi disable; fi
}
run() {
    local output
    output=$(device shell am instrument -w -e class "com.webnovel.mobile.LocalChapterRefetchDeviceTest#$1" \
        "$package.test/androidx.test.runner.AndroidJUnitRunner")
    echo "$output"
    grep -Fq 'OK (1 test)' <<<"$output"
}
run networkFailureThenInterruptedStaging
device shell am force-stop "$package"
run retryAfterProcessDeath
trap restore EXIT
device shell cmd connectivity airplane-mode enable
device shell svc wifi disable
device shell am force-stop "$package"
run coldOfflineReader
