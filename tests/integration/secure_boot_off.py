# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Secure Boot turned off (PCR 7): the boot asks the password.  The
# recovery PIN replaces the policy, and the next boot asks nothing (man
# page, "The system asks for the password")

import re

from enroll import first_boot
from recovery import KEY
from vm import Failure, check_boot, log


def run(vm):
    if not vm.secure_boot:
        raise Failure("the secure_boot_off scenario needs --secure-boot")
    first_boot(vm)
    # The first enrollment uses the recovery key as the recovery PIN
    key = re.search(KEY, vm.ssh("cat /run/issue.d/90-recovery-key.*").stdout).group(0)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    # Without PK the firmware is in setup mode: no Secure Boot.  The boot
    # service cannot replace the policy without the recovery PIN
    log("power cycle with Secure Boot off: the password")
    prompts = vm.power_cycle(vars_args=("-d", "PK"))
    vm.secure_boot = False
    if len(prompts) != 1 or "passphrase" not in prompts[0]:
        raise Failure(f"prompts on the console: {prompts}, expected one passphrase")

    log("update-predictions with the recovery PIN")
    r = vm.ssh(f"RECOVERY_PIN={key} sdbootutil update-predictions", check=False)
    if r.returncode != 0:
        raise Failure(f"update-predictions failed: {r.stderr.strip()[-500:]}")
    log("reboot: no prompt, and Secure Boot is off")
    check_boot(vm, vm.reboot())
