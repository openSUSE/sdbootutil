# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# New EFI variables, as on another machine: the firmware starts shim in
# \EFI\BOOT, and its fallback makes the boot entry again from the
# boot.csv of sdbootutil.  The TPM2 opens the root.  sdbootutil install
# keeps one entry, and the next boot uses it

import re

from enroll import first_boot
from vm import Failure, check_boot, log


def current(vm):
    """The file of the firmware entry of this boot, or None."""
    out = vm.ssh("efibootmgr -v").stdout
    m = re.search(r"^BootCurrent: (\w+)", out, re.M)
    if not m:
        return None
    line = next((x for x in out.splitlines() if x.startswith(f"Boot{m.group(1)}")), "")
    f = re.search(r"File\((\\[^)]*)\)", line)
    return f.group(1).lower() if f else None


def entries(vm, loader):
    return sum(loader in x.lower() for x in vm.ssh("efibootmgr -v").stdout.splitlines() if x.startswith("Boot0"))


def one_entry(vm, loader, when):
    if entries(vm, loader) != 1:
        raise Failure(f"{entries(vm, loader)} firmware entries for {loader} {when}, expected 1")
    if current(vm) != loader:
        raise Failure(f"the firmware booted {current(vm)} {when}, not {loader}")


def run(vm):
    first_boot(vm)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    loader = current(vm)
    if not loader or "\\efi\\boot\\" in loader:
        raise Failure(f"the firmware did not boot an entry of sdbootutil: {loader}")

    log("power cycle with new EFI variables: the fallback of shim")
    check_boot(vm, vm.power_cycle(reset_nvram=True))
    one_entry(vm, loader, "after the fallback")

    log("sdbootutil install")
    vm.ssh("sdbootutil install > /root/install.log 2>&1 || { tail -20 /root/install.log; exit 1; }")
    log("reboot: the same firmware entry")
    check_boot(vm, vm.reboot())
    one_entry(vm, loader, "after install")
