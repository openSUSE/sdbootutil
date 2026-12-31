# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# /var and /home on their own LUKS2 partitions
# (examples/combustion/fde-var-home).  The initrd opens the root (the
# anchor) and /var, /home opens after it.  The TPM2 opens the three
# with the slots bound to PCR 15, also on measured boots

from enroll import fde_tpm2, first_boot
from measured_os import keep_bound, measured_boots
from vm import Failure, check_boot, log


def run(vm):
    script = fde_tpm2(example="fde-var-home")
    first_boot(vm, script)
    names = vm.ssh("awk '!/^#/ && NF {print $1}' /etc/crypttab | sort").stdout.split()
    if names != ["home", "root", "var"]:
        raise Failure(f"crypttab has {names}, expected home, root and var")
    # The new /var has the content of the old one
    if vm.ssh("test -d /var/lib/openSUSE-build-key", check=False).returncode != 0:
        raise Failure("/var lost its content: no /var/lib/openSUSE-build-key")
    log("reboot: the TPM2 opens root, var and home")
    check_boot(vm, vm.reboot())
    keep_bound(vm, "var")
    keep_bound(vm, "home")
    log("reboot: the bound slots open var and home")
    check_boot(vm, vm.reboot())
    measured_boots(vm)
