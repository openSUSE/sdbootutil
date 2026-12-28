# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# UKI entries (tests/integration-vm --uki yes|local): the first boot
# enrolls the signed PCR 11 policy, the next boots are UKIs that the
# TPM2 opens.  Then a second kernel, a boot of it, and its removal

import re

from enroll import first_boot
from kernel import snapshot, zypper
from vm import Failure, check_boot, log


def uki_entry(vm, version):
    """The UKI entry of the kernel version in the default snapshot, or
    None.  bootctl link names it: its version is "<snapshot>.1.<kernel>",
    and ".<variant>" for a UKI of a package."""
    return vm.ssh(f"bootctl list --json=short 2> /dev/null | jq -r --arg s '{snapshot(vm)}.' --arg v '.{version}.'"
                  " 'first(.[] | select(.uki and (.version // \"\" | startswith($s) and (. + \".\" | contains($v)))))"
                  " | .id'").stdout.strip() or None


def tpm2_slots(vm):
    """The TPM2 slots of the root: "uki" (the signed PCR 11 policy and
    PCR 15) or "plain" (the kernel and the initrd)."""
    dev = vm.ssh('cryptsetup status "$(findmnt -nvo SOURCE /)" | sed -n "s/^ *device: *//p"').stdout.strip()
    return vm.ssh(f"cryptsetup luksDump --dump-json-metadata {dev} | jq -r '.tokens[]"
                  ' | select(.type == "systemd-tpm2")'
                  ' | if .tpm2_pubkey_pcrs == [11] and (.["tpm2-pcrs"] | index(15)) then "uki" else "plain" end\'').stdout.split()


def is_uki_boot(vm):
    return vm.ssh("ls /sys/firmware/efi/efivars/StubInfo-*", check=False).returncode == 0


def default_is_uki(vm):
    return bool(vm.ssh("bootctl list --json=short 2> /dev/null"
                       " | jq -r 'first(.[] | select(.isDefault)) | .uki // empty'").stdout.strip())


def check_uki(vm):
    """The default entry and the running boot are UKIs."""
    if not default_is_uki(vm):
        raise Failure("the default entry is not a UKI")
    if not is_uki_boot(vm):
        raise Failure("the boot is not a UKI (no systemd-stub)")


def run(vm):
    if not vm.uki:
        raise Failure("the uki scenario needs --uki")
    first_boot(vm)
    if "uki" not in tpm2_slots(vm):
        raise Failure("the root has no TPM2 slot with the signed PCR 11 policy and PCR 15")

    log("reboot: a UKI, the TPM2 opens the root")
    check_boot(vm, vm.reboot())
    check_uki(vm)

    package = "kernel-longterm-uki-virt" if vm.uki == "yes" else "kernel-longterm"
    log(f"install {package}")
    zypper(vm, f"in --no-recommends {package}")
    longterm = vm.ssh("ls /usr/lib/modules | grep -- -longterm$").stdout.strip()
    if not uki_entry(vm, longterm):
        raise Failure(f"no entry for {longterm}")
    log(f"reboot: the entry of {longterm}, once")
    oneshot = re.sub(r"\+[0-9-]+\.conf$", ".conf", uki_entry(vm, longterm))
    vm.ssh(f"bootctl set-oneshot {oneshot}")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != longterm:
        raise Failure(f"{longterm} did not boot")
    if not is_uki_boot(vm):
        raise Failure(f"{longterm} is not a UKI")

    # Its UKI package goes with it
    log("remove kernel-longterm")
    zypper(vm, "rm kernel-longterm")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
    check_uki(vm)
    if uki_entry(vm, longterm):
        raise Failure(f"the entry of {longterm} is still there")

    log("a snapshot with chars that bootctl link refuses")
    num = vm.ssh("snapper create -p -d \"x [y] 'z' *?\"").stdout.strip()
    vm.ssh(f"sdbootutil add-all-kernels {num}")
    if not vm.ssh(f"sdbootutil list-entries {num}").stdout.strip():
        raise Failure(f"snapshot {num} has no entries")
