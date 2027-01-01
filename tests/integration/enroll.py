# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The first boot encrypts the root and enrolls the TPM2, the password
# and a recovery key (examples/combustion/fde-tpm2).  The next boot
# opens it with the TPM2

import os
import subprocess
import time

import vm as vmlib
from vm import TOP, PASSWORD, Failure, check_boot, check_rpms, log


def fde_tpm2(method="tpm2 1", example="fde-tpm2"):
    """The EXAMPLE, with METHOD as the credential of the TPM2 method
    ("NAME VALUE")"""
    # A fixed salt: the same script is the same recipe (first_boot)
    root_hash = subprocess.run(["openssl", "passwd", "-6", "-salt", "integration", PASSWORD],
                               capture_output=True, text=True, check=True).stdout.strip()
    script = open(f"{TOP}/examples/combustion/{example}").read()
    return script.replace("SECRET_PASSWORD", PASSWORD).replace("SECRET_HASH", root_hash) \
        .replace("store sdbootutil-enroll.tpm2 1", f"store sdbootutil-enroll.{method}")


def wait_enroll(vm, timeout=600):
    end = time.monotonic() + timeout
    while True:
        state = vm.ssh("systemctl show -P ActiveState sdbootutil-enroll.service").stdout.strip()
        if state not in ("activating", "reloading"):
            break
        if time.monotonic() > end:
            raise Failure("sdbootutil-enroll.service still running")
        time.sleep(5)
    result = vm.ssh("systemctl show -P Result sdbootutil-enroll.service").stdout.strip()
    if result != "success":
        raise Failure(f"sdbootutil-enroll.service: {state} {result}")
    left = vm.ssh("ls /etc/credstore/sdbootutil-enroll.* /etc/credstore.encrypted/sdbootutil-enroll.*",
                  check=False).stdout.split()
    if left:
        raise Failure(f"the credentials of the enrollment stay: {' '.join(left)}")


def first_boot(vm, script=None, reuse=True):
    """The base of every scenario: a VM with an enrolled TPM2, or what
    the combustion SCRIPT enrolls.  With vmlib.CACHE, a VM with only the
    TPM2 continues after one cold boot.  Its first boot is shared by the
    scenarios with the same recipe"""
    vm.create(script or fde_tpm2())
    # Other methods prompt, and the FIDO2 key has its own state
    saved = vmlib.CACHE and reuse and not script and not vm.fido2 and vm.recipe()
    if saved and os.path.isdir(saved):
        log(f"first boot: from {saved}")
        vm.restore(saved)
        prompts = vm.wait_boot()
    else:
        vm.new_tpm()
        vm.swtpm()
        vm.start()
        log("first boot: encrypt and enroll")
        vm.wait_boot()
        check_rpms(vm)
        wait_enroll(vm)
        # One first boot per cache: each takes GBs of the disk of a runner
        if not saved or [n for n in os.listdir(vmlib.CACHE) if not n.startswith(".")]:
            vm.ready, vm.boots = time.monotonic(), []
            return
        log(f"first boot: saving in {saved}, then a cold boot")
        vm.issue = {n: vm.ssh(f"cat /run/issue.d/{n}").stdout
                    for n in vm.ssh("ls /run/issue.d 2> /dev/null || :").stdout.split()}
        prompts = vm.power_cycle(save=saved)
    # The next boot loses /run
    for n, content in vm.issue.items():
        vm.ssh(f"mkdir -p /run/issue.d && cat > /run/issue.d/{n}", input=content)
    check_boot(vm, prompts)
    vm.ready, vm.boots = time.monotonic(), []


def run(vm):
    # The first boot is what this scenario tests
    first_boot(vm, reuse=False)
    log("reboot: the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    consoles = [a for a in vm.ssh("cat /proc/cmdline").stdout.split() if a.startswith("console=")]
    if consoles[-1:] != ["console=ttyS0,115200"]:
        raise Failure(f"the serial console is not the last one: {' '.join(consoles)}")
    # Tumbleweed: snapper runs in the initrd, where the ESP is not mounted
    num = vm.ssh("snapper --csvout --no-headers list --columns number,description"
                 " | grep ',After combustion configuration$' | cut -d, -f1").stdout.strip()
    if num and not vm.ssh(f"sdbootutil list-entries {num}", check=False).stdout.strip():
        raise Failure(f"the combustion snapshot {num} has no entries")
