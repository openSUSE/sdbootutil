# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A TPM2 PIN: the boot asks it, the harness types it.  Then back to the
# TPM2 alone, and the boot asks nothing

from enroll import first_boot
from vm import PASSWORD, check_boot, log


def enroll(vm, method):
    vm.ssh(f"CURRENT_PW={PASSWORD} PIN={PASSWORD} sdbootutil enroll --method {method}")


def run(vm):
    first_boot(vm)

    log("enroll tpm2+pin")
    enroll(vm, "tpm2+pin")
    log("reboot: the TPM2 PIN")
    check_boot(vm, vm.reboot(), expect=("PIN",))

    log("enroll tpm2")
    enroll(vm, "tpm2")
    log("reboot: no prompt")
    check_boot(vm, vm.reboot())
