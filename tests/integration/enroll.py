# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The first boot encrypts the root and enrolls the TPM2, the password
# and a recovery key (examples/combustion/fde-tpm2).  The next boot
# opens it with the TPM2

import subprocess
import time

from vm import TOP, PASSWORD, Failure, check_boot, check_rpms, log


def fde_tpm2(method="tpm2 1", example="fde-tpm2"):
    """The EXAMPLE, with METHOD as the credential of the TPM2 method
    ("NAME VALUE")"""
    root_hash = subprocess.run(["openssl", "passwd", "-6", PASSWORD], capture_output=True, text=True,
                               check=True).stdout.strip()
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


def first_boot(vm, script=None):
    """The base of every scenario: a VM with an enrolled TPM2, or what
    the combustion SCRIPT enrolls."""
    vm.create(script or fde_tpm2())
    vm.start()
    log("first boot: encrypt and enroll")
    vm.wait_boot()
    check_rpms(vm)
    wait_enroll(vm)
    vm.ready = time.monotonic()


def run(vm):
    first_boot(vm)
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
