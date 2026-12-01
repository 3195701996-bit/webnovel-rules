#!/usr/bin/env bash
# Requires the debug app and androidTest APK installed on a disposable emulator.
# Verify AlarmManager independently of the app before opening any activity after boot.
set -euo pipefail
serial="${ANDROID_SERIAL:?Select a disposable emulator}"
avd="${REMINDER_TEST_AVD:?Name the disposable AVD which may be rebooted}"
adb=("${ADB:-adb}" -s "$serial")
[[ "$serial" == emulator-* ]]
[[ "$("${adb[@]}" emu avd name | head -1 | tr -d '\r')" == "$avd" ]]
[[ "$("${adb[@]}" shell getprop ro.kernel.qemu | tr -d '\r')" == 1 ]]
run="$(uuidgen)"
zone="$("${adb[@]}" shell getprop persist.sys.timezone | tr -d '\r')"
auto="$("${adb[@]}" shell settings get global auto_time_zone | tr -d '\r')"
restore_zone() {
    "${adb[@]}" shell cmd alarm set-timezone "${zone:-UTC}"
    if [[ "$auto" == null ]]; then
        "${adb[@]}" shell settings delete global auto_time_zone
    else
        "${adb[@]}" shell settings put global auto_time_zone "$auto"
    fi
}
trap restore_zone EXIT
"${adb[@]}" shell settings put global auto_time_zone 0
"${adb[@]}" shell cmd alarm set-timezone UTC
phase() {
    local result
    result="$("${adb[@]}" shell am instrument -w \
        -e class com.webnovel.mobile.DailyReminderRecoveryTest \
        -e reminderPhase "$1" -e reminderRun "$run" \
        com.webnovel.mobile.test/androidx.test.runner.AndroidJUnitRunner)"
    echo "$result"
    [[ "$result" == *"OK (1 test)"* ]]
}
alarm_epoch() {
    "${adb[@]}" shell dumpsys alarm | awk '
        /RTC_WAKEUP #[0-9]+: Alarm\{/ { epoch = ""; for (i=1;i<NF;i++) if ($i=="origWhen") epoch=$(i+1) }
        /tag=\*walarm\*:com.webnovel.mobile.DAILY_READING_ALARM$/ { found=epoch }
        END { if (found) print found }'
}
await_alarm() {
    local expected="$1" actual
    for _ in {1..90}; do
        actual="$(alarm_epoch)"
        if [[ -n "$actual" && ( -z "$expected" || "$actual" == "$expected" ) ]]; then
            echo "$actual"
            return 0
        fi
        sleep 1
    done
    echo "Alarm did not reach the expected epoch ($expected), observed $actual" >&2
    return 1
}
# The fixture starts two local calendar days after creation in UTC.
today="$("${adb[@]}" shell date -u +%F | tr -d '\r')"
expected_utc="$(python3 -c 'from datetime import date, timedelta; import sys; print((date.fromisoformat(sys.argv[1]) + timedelta(days=2) - date(1970,1,1)).days * 86400000)' "$today")"
phase seed
# Instrumentation teardown can stop the test process. A foreground launcher visit
# leaves the installed package in its normal user-launched state for boot broadcasts.
"${adb[@]}" shell am start -W -n com.webnovel.mobile/.MainActivity >/dev/null
"${adb[@]}" shell input keyevent KEYCODE_HOME
# A real timezone broadcast must recreate the alarm even after process teardown.
"${adb[@]}" shell cmd alarm set-timezone Asia/Tokyo
tokyo="$(await_alarm "$((expected_utc - 9 * 60 * 60 * 1000))")"
"${adb[@]}" shell cmd alarm set-timezone UTC
utc="$(await_alarm "$expected_utc")"
old_boot="$("${adb[@]}" shell cat /proc/sys/kernel/random/boot_id | tr -d '\r')"
"${adb[@]}" reboot
ready=false
for _ in {1..120}; do
    boot="$("${adb[@]}" shell cat /proc/sys/kernel/random/boot_id 2>/dev/null | tr -d '\r' || true)"
    if [[ -n "$boot" && "$boot" != "$old_boot" &&
          "$("${adb[@]}" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" == 1 ]]; then
        ready=true
        break
    fi
    sleep 1
done
[[ "$ready" == true ]]
"${adb[@]}" shell wm dismiss-keyguard
boot_zone="$("${adb[@]}" shell getprop persist.sys.timezone | tr -d '\r')"
# Emulator telephony can restore the host timezone on boot. Preserve the civil due date.
expected_boot="$(python3 -c 'from datetime import datetime, timezone; from zoneinfo import ZoneInfo; import sys; print(int(datetime.fromtimestamp(int(sys.argv[1])/1000, timezone.utc).replace(tzinfo=ZoneInfo(sys.argv[2])).timestamp())*1000)' "$utc" "$boot_zone")"
restored="$(await_alarm "$expected_boot")"
echo "Tokyo alarm $tokyo, UTC alarm $utc, restored after reboot in $boot_zone $restored"
phase reopen
