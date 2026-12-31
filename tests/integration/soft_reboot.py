# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# systemctl soft-reboot: a new userspace, without the firmware and the
# initrd.  The data disk opens after the initrd, so the soft-reboot
# closes it.  Without a measured boot, the TPM2 opens it again.  On a
# measured boot PCR 15 moved on, and it asks the password.  The next
# cold boot opens it

from enroll import first_boot
from measured_os import OPTION, keep_bound, measured
from vm import Failure, check_boot, log


def soft_reboot(vm, expect=()):
    prompts = vm.reboot("soft-reboot")
    # haveged of the initrd is killed at a soft-reboot (not ours)
    vm.ssh("systemctl reset-failed haveged.service", check=False)
    check_boot(vm, prompts, expect)
    done = vm.ssh("systemctl show -P SoftRebootsCount").stdout.strip()
    if done != "1":
        raise Failure(f"{done} soft-reboots, expected 1")


def run(vm):
    vm.data_disk = True
    first_boot(vm)
    log("reboot: the TPM2 opens the root and the data disk")
    check_boot(vm, vm.reboot())
    keep_bound(vm, "data")

    if not vm.uki:
        log("soft-reboot: the TPM2 opens the data disk again")
        soft_reboot(vm)
        log(f"add {OPTION} to the entries")
        vm.ssh(f"grep -q . /etc/kernel/cmdline && sed -i 's/$/ {OPTION}/' /etc/kernel/cmdline"
               " && sdbootutil update-all-entries")
        log("reboot: a measured boot")
        check_boot(vm, vm.reboot())
    if not measured(vm):
        raise Failure("the boot is not measured")
    log("soft-reboot of a measured boot: the data disk asks the password")
    soft_reboot(vm, ("for disk data",))

    log("reboot: the next cold boot")
    check_boot(vm, vm.reboot())
