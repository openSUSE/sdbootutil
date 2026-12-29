# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# mokutil --set-sbat-policy latest: at the next boot shim writes its
# latest SBAT revocations into SbatLevel, that PCR 7 measures.  The
# TPM2 must still open the root

from enroll import first_boot
from vm import Failure, check_boot, log

LEVEL = "tail -c +5 /sys/firmware/efi/efivars/SbatLevelRT-605dab50-e046-4300-abb6-3dd810dd8b23"


def run(vm):
    vm.packages += ["mokutil"]
    first_boot(vm)
    before = vm.ssh(LEVEL).stdout

    log("mokutil --set-sbat-policy latest")
    vm.ssh("mokutil --set-sbat-policy latest")
    # In a package, the snapper plugin updates the predictions after it
    vm.ssh("sdbootutil update-predictions")

    log("reboot: shim applies the latest SBAT level")
    prompts = vm.reboot()
    after = vm.ssh(LEVEL).stdout
    if after == before:
        raise Failure(f"SbatLevel did not change: {before.strip()!r}")
    # The first line has the date of the revocations
    log(f"SbatLevel: {before.partition(chr(10))[0]} -> {after.partition(chr(10))[0]}")
    check_boot(vm, prompts)

    # Without Secure Boot, shim puts back the original level
    log("reboot: the boot after")
    check_boot(vm, vm.reboot())
