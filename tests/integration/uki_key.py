# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The keys of UKI="local" (tests/integration-vm uki_key --uki local),
# without Secure Boot: they are never in clear, the TPM2 does not open
# the root after the initrd, update-mok keeps a key that opens, and
# replaces a key that does not open anymore

from enroll import first_boot
from uki import check_uki, is_uki_boot, uki_entry
from kernel import zypper
from vm import PASSWORD, Failure, check_boot, log

ROOT = '"$(cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p")"'
# A copy of the LUKS2 header on a loop device: the live root cannot be
# attached twice
COPY = f"""cryptsetup luksHeaderBackup {ROOT} --header-backup-file /root/header
truncate -s 64M /root/header.img
dd if=/root/header of=/root/header.img conv=notrunc status=none
loop="$(losetup -f --show /root/header.img)"
"""


def ukis(vm):
    return vm.ssh('cd "$(bootctl -x)" && sha256sum $(bootctl list --json=short 2> /dev/null'
                  " | jq -r '.[] | .uki // empty' | sed 's|^/||')").stdout


def run(vm):
    if vm.uki != "local":
        raise Failure("the uki_key scenario needs --uki local")
    first_boot(vm)
    log("reboot: a UKI")
    check_boot(vm, vm.reboot())
    check_uki(vm)

    log("the keys are not in clear")
    clear = vm.ssh("grep -rlsI -e '-----BEGIN [A-Z ]*PRIVATE KEY' /etc /var/lib /root --exclude-dir=ssh || :").stdout.split()
    if clear:
        raise Failure(f"private keys in clear: {clear}")
    mode = vm.ssh("stat -c %a /etc/credstore.encrypted").stdout.strip()
    if mode != "700":
        raise Failure(f"/etc/credstore.encrypted has the mode {mode}")
    log("the TPM2 does not open the root after the initrd")
    r = vm.ssh(COPY + 'timeout 120 /usr/lib/systemd/systemd-cryptsetup attach itest "$loop" - tpm2-device=auto,headless=yes;'
               ' rc=$?; systemd-cryptsetup detach itest 2> /dev/null; losetup -d "$loop"; exit $rc', check=False)
    if r.returncode == 0:
        raise Failure("the TPM2 opens a copy of the root after the initrd")

    # Without Secure Boot a key that opens is kept (the mok scenario
    # changes it)
    log("update-mok without Secure Boot: nothing to change")
    cert = vm.ssh("cat /etc/kernel/secureboot-certificate.pem").stdout
    vm.ssh("sdbootutil update-mok")
    if vm.ssh("cat /etc/kernel/secureboot-certificate.pem").stdout != cert:
        raise Failure("update-mok changed a key that opens, without Secure Boot")

    # Only the PCR 11 key does not open: the TPM2 is enrolled again
    log("the PCR 11 key does not open: update-mok enrolls the TPM2 again")
    vm.ssh("echo broken > /etc/credstore.encrypted/tpm2-pcr-initrd-private-key.pem")
    vm.ssh(f"CURRENT_PW={PASSWORD} sdbootutil update-mok > /root/update-mok.log 2>&1"
           " || { tail -5 /root/update-mok.log; exit 1; }")
    if vm.ssh("grep -c 'signed PCR 11 policy is new' /root/update-mok.log", check=False).returncode:
        raise Failure("update-mok did not enroll the TPM2 again")
    if vm.ssh("cat /etc/kernel/secureboot-certificate.pem").stdout != cert:
        raise Failure("update-mok changed the key that signs, for the PCR 11 key")
    log("reboot: a UKI with the new PCR 11 key")
    check_boot(vm, vm.reboot())
    if not is_uki_boot(vm):
        raise Failure("the boot is not a UKI")

    # As on another machine: the credentials do not open
    log("the keys do not open: a new kernel gets the kernel and the initrd")
    vm.ssh("rm /var/lib/systemd/credential.secret")
    zypper(vm, "in --no-recommends kernel-longterm")
    longterm = vm.ssh("ls /usr/lib/modules | grep -- -longterm$").stdout.strip()
    if uki_entry(vm, longterm):
        raise Failure(f"{longterm} has a UKI, with a key that does not open")
    if "does not open" not in vm.ssh("sdbootutil status 2>&1", check=False).stdout:
        raise Failure("status does not say that the key does not open")
    # It makes the UKI entries again too
    log("update-mok: new keys")
    vm.ssh(f"CURRENT_PW={PASSWORD} sdbootutil update-mok > /root/update-mok.log 2>&1"
           " || { tail -5 /root/update-mok.log; exit 1; }")
    if vm.ssh("cat /etc/kernel/secureboot-certificate.pem").stdout == cert:
        raise Failure("update-mok did not replace the key that does not open")
    if not uki_entry(vm, longterm):
        raise Failure(f"{longterm} has no UKI with the new keys")
    log("reboot: a UKI with the new keys")
    check_boot(vm, vm.reboot())
    if not is_uki_boot(vm):
        raise Failure("the boot is not a UKI")
