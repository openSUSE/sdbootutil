# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A TPM2 PIN: the first boot enrolls it, the boot asks it, the harness
# types it.  Then back to the TPM2 alone, and the PIN again with enroll

from enroll import fde_tpm2, first_boot
from vm import PASSWORD, check_boot, log


def enroll(vm, method):
    vm.ssh(f"CURRENT_PW={PASSWORD} PIN={PASSWORD} sdbootutil enroll --method {method}")


def run(vm):
    first_boot(vm, fde_tpm2().replace("store sdbootutil-enroll.tpm2 1",
                                      f"store sdbootutil-enroll.tpm2+pin {PASSWORD}"))
    log("reboot: the TPM2 PIN of the first boot")
    check_boot(vm, vm.reboot(), expect=("PIN",))

    log("enroll tpm2")
    enroll(vm, "tpm2")
    log("reboot: no prompt")
    check_boot(vm, vm.reboot())

    log("enroll tpm2+pin")
    enroll(vm, "tpm2+pin")
    log("reboot: the TPM2 PIN")
    check_boot(vm, vm.reboot(), expect=("PIN",))
