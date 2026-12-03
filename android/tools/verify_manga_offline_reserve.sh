#!/usr/bin/env bash
# Integration test for the inboxqa build on the disposable API 35 AVD.
set -euo pipefail
serial=${1:?Pass the ReaderReserve140 emulator serial}
adb_bin=${ADB:-adb}
device() { "$adb_bin" -s "$serial" "$@"; }
[[ "$serial" == emulator-* && "$(device emu avd name | head -1 | tr -d '\r')" == ReaderReserve140 ]]
suite=com.webnovel.mobile.inboxqa
device shell pm path "$suite.test" | grep -q 'base.apk'
airplane=$(device shell settings get global airplane_mode_on | tr -d '\r')
wifi=$(device shell settings get global wifi_on | tr -d '\r')
[[ "$airplane" == 0 ]] || { echo "请先将隔离模拟器联网"; exit 1; }
restore() {
    device shell cmd connectivity airplane-mode disable >/dev/null
    if [[ "$wifi" == 1 || "$wifi" == 2 ]]; then device shell svc wifi enable; else device shell svc wifi disable; fi
}
trap restore EXIT
log_dir=$(mktemp -d)
run_id="reserve-$$-$RANDOM"
run() {
    device shell am instrument -w -e reserve_interrupt_run "$run_id" -e class "com.webnovel.mobile.MangaOfflineReserveDeviceTest#$1" \
        "$suite.test/androidx.test.runner.AndroidJUnitRunner" | tee "$log_dir/$1.log"
    grep -Fq 'OK (1 test)' "$log_dir/$1.log"
}
echo "验收日志 $log_dir"
run startOnlineAndInterruptChapter22
device shell am force-stop "$suite"
run reopenReadOfflineAndFillOnlyMissingPages
run changedCatalogRefusesOldSelectionAndReopensUpdatedDetail
# The first method intentionally kills the QA process with a real transfer still in flight.
# The next method checks its unique checkpoint, original PID and both unaffected files.
device shell am instrument -w -e reserve_interrupt_run "$run_id" -e class \
    "com.webnovel.mobile.MangaOfflineReserveDeviceTest#terminateWithMiddlePageInFlight" \
    "$suite.test/androidx.test.runner.AndroidJUnitRunner" > "$log_dir/terminate.log" || true
grep -Fq 'shortMsg=Process crashed.' "$log_dir/terminate.log"
run recoverSingleMissingPageAndCloseSwitch
device shell am force-stop "$suite"
run closedSwitchSurvivesRestartWithReadablePages
