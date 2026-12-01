#!/usr/bin/env bash
# Run after installing the current debug app and androidTest APKs on a disposable API 35 emulator.
set -euo pipefail
serial="${ANDROID_SERIAL:?Set ANDROID_SERIAL to the isolated emulator}"
adb_cmd=("${ADB:-adb}" -s "$serial")
if [[ "$serial" != emulator-* || "$("${adb_cmd[@]}" shell getprop ro.kernel.qemu | tr -d '\r')" != 1 ||
      "$("${adb_cmd[@]}" shell getprop ro.build.version.sdk | tr -d '\r')" != 35 ]]; then
    echo "A disposable API 35 emulator is required." >&2
    exit 2
fi

run_id="$(uuidgen)"
for phase in seed reopen; do
    if [[ "$phase" == reopen ]]; then
        "${adb_cmd[@]}" shell am force-stop com.webnovel.mobile
        if [[ -n "$("${adb_cmd[@]}" shell pidof com.webnovel.mobile)" ]]; then
            echo "The previous reader process is still running." >&2
            exit 1
        fi
    fi
    output="$("${adb_cmd[@]}" shell am instrument -w \
        -e class 'com.webnovel.mobile.NovelDailyScheduleUiTest#tenDaysWithNoncontiguousReads' \
        -e schedulePhase "$phase" -e scheduleRunId "$run_id" \
        com.webnovel.mobile.test/androidx.test.runner.AndroidJUnitRunner)"
    echo "$phase — $output"
    # am instrument can exit zero on JUnit failure, crash, or an empty filter.
    [[ "$output" =~ OK\ \(1\ test\) ]] || exit 1
done
