# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The enroll module of jeos-firstboot, through "jeos-config enroll" in
# tmux: the first boot enrolls only a password, the module adds the
# TPM2, and then the TPM2 with a PIN.  The TPM2 opens the root, and
# then asks for the PIN

import shlex
import time

from enroll import fde_tpm2, first_boot
from vm import PASSWORD, Failure, check_boot, log

SESSION = "jeos"


def screen(vm):
    return vm.ssh(f"tmux capture-pane -p -t {SESSION}", check=False).stdout


def wait_screen(vm, text, timeout=120, gone=None):
    """Wait for TEXT on the screen, and for GONE to leave it."""
    end = time.monotonic() + timeout
    while text not in (s := screen(vm)) or (gone and gone in s):
        if time.monotonic() > end:
            raise Failure(f"no '{text}' on the screen of jeos-config: {s.strip()[-400:]}")
        time.sleep(1)


def keys(vm, *k):
    vm.ssh(f"tmux send-keys -t {SESSION} " + " ".join(shlex.quote(x) for x in k))


def jeos_config(vm, choose):
    """jeos-config enroll: the password, CHOOSE (a function that picks in
    the menu), and Done."""
    vm.ssh(f"tmux new-session -d -s {SESSION} -x 120 -y 40"
           " 'jeos-config enroll; echo \"JEOS-EXIT $?\"; sleep infinity'")
    wait_screen(vm, "Enter decryption password")
    keys(vm, PASSWORD, "Enter")
    wait_screen(vm, "Disk Encryption")
    choose()
    wait_screen(vm, "Disk Encryption", gone="Enroll TPM2 based token")
    keys(vm, "End", "Enter")
    wait_screen(vm, "JEOS-EXIT", timeout=600)
    out = screen(vm)
    vm.ssh(f"tmux kill-session -t {SESSION}")
    if "JEOS-EXIT 0" not in out:
        raise Failure(f"jeos-config enroll failed: {out.strip()[-400:]}")
    errors = vm.ssh("journalctl -b -t jeos-firstboot-enroll -p err -o cat", check=False).stdout.strip()
    if errors:
        raise Failure(f"the enroll module: {errors}")
    # The module puts the password in the user keyring for the run
    if vm.ssh("keyctl id %user:cryptenroll", check=False).returncode == 0:
        raise Failure("the password stays in the keyring after jeos-config")


def run(vm):
    vm.packages += ["tmux"]
    # Only the password and the recovery key: the module enrolls the TPM2
    first_boot(vm, fde_tpm2().replace("store sdbootutil-enroll.tpm2 1\n", ""))
    if vm.ssh("grep -q tpm2-device /etc/crypttab", check=False).returncode == 0:
        raise Failure("the first boot enrolled the TPM2")

    log("jeos-config enroll: TPM2")

    def tpm2():
        keys(vm, "Down", "Enter")

    jeos_config(vm, tpm2)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())

    log("jeos-config enroll: TPM2 with a PIN")

    def tpm2_pin():
        keys(vm, "Down", "Down", "Enter")
        wait_screen(vm, "Enter new PIN")
        keys(vm, PASSWORD, "Enter")
        wait_screen(vm, "Confirm PIN")
        keys(vm, PASSWORD, "Enter")

    jeos_config(vm, tpm2_pin)
    log("reboot: the TPM2 asks for the PIN")
    check_boot(vm, vm.reboot(), expect=["PIN"])
