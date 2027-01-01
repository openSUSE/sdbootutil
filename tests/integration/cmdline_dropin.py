# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Drop-ins of the kernel command line (cmdline.d): update-all-entries
# adds an option once, an empty file in /etc masks the one in /usr/lib,
# and the TPM2 opens the root after each change

from enroll import first_boot
from vm import Failure, check_boot, log

ADDED = "integration.dropin=1"
MASKED = "integration.masked=1"


def run(vm):
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    log("a drop-in in /etc, and one in /usr/lib masked by an empty file")
    vm.ssh(f"mkdir -p /etc/kernel/cmdline.d /usr/lib/kernel/cmdline.d"
           f" && echo {ADDED} > /etc/kernel/cmdline.d/50-integration"
           f" && echo {MASKED} > /usr/lib/kernel/cmdline.d/40-integration"
           " && : > /etc/kernel/cmdline.d/40-integration"
           " && sdbootutil update-all-entries")
    log("reboot: the new command line")
    check_boot(vm, vm.reboot())
    args = vm.ssh("cat /proc/cmdline").stdout.split()
    if args.count(ADDED) != 1:
        raise Failure(f"{ADDED} is {args.count(ADDED)} times in the command line")
    if MASKED in args:
        raise Failure(f"the masked {MASKED} is in the command line")

    log("remove the drop-ins")
    vm.ssh("rm /etc/kernel/cmdline.d/50-integration /etc/kernel/cmdline.d/40-integration"
           " /usr/lib/kernel/cmdline.d/40-integration && sdbootutil update-all-entries")
    log("reboot: without them")
    check_boot(vm, vm.reboot())
    if ADDED in vm.ssh("cat /proc/cmdline").stdout.split():
        raise Failure(f"{ADDED} is still in the command line")
