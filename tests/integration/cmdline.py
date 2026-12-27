# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# An edited kernel command line, like an edit in the boot menu: the
# TPM2 must not open the root.  A copy of the default entry with one
# more option is booted once.  Then the default entry opens again

from enroll import first_boot
from kernel import ENTRIES, entry
from vm import Failure, check_boot, log

EDITED = "integration-edited.conf"


def run(vm):
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    if vm.uki:
        # The stub takes an edited command line without Secure Boot, and
        # measures it only in PCR 12
        if not vm.secure_boot and "PCR 12 is not in FDE_SEAL_PCR_LIST" not in \
           vm.ssh("sdbootutil status 2>&1", check=False).stdout:
            raise Failure("status does not warn that PCR 12 is not sealed")
        log("UKI: the edited entry is not booted")
        return

    name = entry(vm, vm.ssh("uname -r").stdout.strip())
    log(f"reboot: a copy of {name} with one more option, once")
    vm.ssh(f"sed 's/^options .*/& integration.edited=1/' {ENTRIES}/{name} > {ENTRIES}/{EDITED}"
           f" && bootctl set-oneshot {EDITED}")
    prompts = vm.reboot()
    if "integration.edited=1" not in vm.ssh("cat /proc/cmdline").stdout:
        raise Failure("the edited entry did not boot")
    if len(prompts) != 1 or "passphrase" not in prompts[0]:
        raise Failure(f"prompts on the console: {prompts}, expected the password")
    # No check_boot: without a recovery PIN, update-predictions fails on
    # PCRs that the policy does not have (#250)
    vm.ssh(f"rm {ENTRIES}/{EDITED}")

    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
