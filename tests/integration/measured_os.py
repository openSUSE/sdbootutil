# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# systemd.tpm2_measured_os=yes on kernel and initrd entries: systemd
# measures as on a UKI boot.  The TPM2 opens at the first boot with the
# option, and at the next one

from enroll import first_boot
from vm import Failure, check_boot, log

OPTION = "systemd.tpm2_measured_os=yes"


def measured(vm):
    return vm.ssh("systemd-analyze condition ConditionSecurity=measured-os", check=False).returncode == 0


def run(vm):
    first_boot(vm)
    if vm.uki:
        raise Failure("the measured_os scenario is for kernel and initrd entries")
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    if measured(vm):
        raise Failure("the boot is measured without the option")

    log(f"add {OPTION} to the entries")
    vm.ssh(f"grep -q . /etc/kernel/cmdline && sed -i 's/$/ {OPTION}/' /etc/kernel/cmdline"
           " && sdbootutil update-all-entries")
    log("reboot: the first measured boot")
    check_boot(vm, vm.reboot())
    if OPTION not in vm.ssh("cat /proc/cmdline").stdout or not measured(vm):
        raise Failure("the boot is not measured")

    log("reboot: the next measured boot")
    check_boot(vm, vm.reboot())
