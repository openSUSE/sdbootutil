# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# systemctl kexec: the default entry boots without the firmware.  The
# TPM keeps PCR 15 of the boot before, so the TPM2 must not open the
# root, and the password does.  The next cold boot opens it again

from enroll import first_boot
from kernel import snapshot
from tu_rollback import booted, tu
from vm import Failure, check_boot, log


def run(vm):
    first_boot(vm)
    # The first boot opens the root with a key file, and leaves PCR 15 at 0
    log("reboot: the TPM2 opens the root, PCR 15 changes")
    check_boot(vm, vm.reboot())
    # On a read-only root, the default entry is a new snapshot
    if vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro"):
        log("a new snapshot: transactional-update initrd")
        tu(vm, "initrd")
    default = snapshot(vm)

    log(f"kexec: snapshot {default}")
    check_boot(vm, vm.reboot("kexec"), expect=["passphrase"])
    if not booted(vm, default):
        raise Failure(f"the root is not snapshot {default}")
    if vm.firmware_ran():
        raise Failure("the firmware ran: a reboot, not a kexec")

    log("reboot: the TPM2 opens the root again")
    check_boot(vm, vm.reboot())
