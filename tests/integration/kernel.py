# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Kernel updates on an enrolled system: a second kernel, a boot of it
# once and as the default, its removal, and a new initrd only.  The
# TPM2 opens the root at every boot.  On a read-only root (MicroOS), the
# change is in a new snapshot

import re
import subprocess
import time

from enroll import first_boot
from vm import Failure, Infra, check_boot, log

# A shell expression: the entries are on XBOOTLDR, if there is one
ENTRIES = "$(bootctl -x)/loader/entries"


def snapshot(vm):
    return vm.ssh("btrfs subvolume get-default / | grep -o '[0-9]*/snapshot$' | cut -d/ -f1").stdout.strip()


def entry(vm, version):
    """The entry file of the kernel version in the default snapshot, or None."""
    # The name starts with the sort key (grub2-bls) or the entry token,
    # and can end with a boot counter
    end = re.compile(rf"-{re.escape(version)}-{snapshot(vm)}(\+[0-9-]+)?\.conf$")
    return next((n for n in vm.ssh(f"ls {ENTRIES}").stdout.split() if end.search(n)), None)


def initrd(vm, version):
    return vm.ssh(f"grep -o 'initrd-[0-9a-f]*' {ENTRIES}/{entry(vm, version)}").stdout.strip()


def predictions_since(vm, since):
    """The units that updated the predictions after the time SINCE (from
    `date +%s`), in this boot and the one before.  At shutdown the
    journal stops before the end of the run, so only its start counts"""
    units = set()
    for boot in ("-1", "0"):
        units |= set(vm.ssh(
            f"journalctl -b {boot} --since @{since} -o json -u sdbootutil-update-predictions.service"
            " -u sdbootutil-update-predictions-shutdown.service"
            " | jq -r 'select(.MESSAGE | strings | test(\"Updating predictions\"))"
            " | ._SYSTEMD_UNIT'", check=False).stdout.split())
    return units


def zypper(vm, args):
    """zypper, or transactional-update on a read-only root: the change is
    then in the next boot."""
    ro = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    cmd = f"transactional-update -n pkg {args}" if ro else f"zypper -n --gpg-auto-import-keys {args}"
    try:
        r = vm.ssh(f"{cmd} > /root/zypper.log 2>&1 || {{ tail -20 /root/zypper.log; exit 1; }}", check=False)
    except subprocess.TimeoutExpired:
        # A slow mirror (seen at 110 KB/s)
        raise Infra(f"{cmd}: still running after 10 minutes")
    if r.returncode != 0:
        raise Failure(f"{cmd}: {r.stdout.strip()}")


def run(vm):
    first_boot(vm)
    default = vm.ssh("uname -r").stdout.strip()

    # A reboot at once: the shutdown service updates the predictions
    log("install kernel-longterm")
    since = vm.ssh("date +%s").stdout.strip()
    zypper(vm, "in --no-recommends kernel-longterm")
    log("reboot: the default entry, at once")
    check_boot(vm, vm.reboot())
    units = predictions_since(vm, since)
    if not units:
        raise Failure("no unit updated the predictions before the reboot")
    log(f"the predictions were updated by {', '.join(sorted(units))}")
    longterm = vm.ssh("ls /usr/lib/modules | grep -- -longterm$").stdout.strip()
    if not entry(vm, longterm):
        raise Failure(f"no entry for {longterm}")
    if vm.ssh("uname -r").stdout.strip() != default:
        raise Failure("the default entry is not the default kernel anymore")

    log(f"reboot: the entry of {longterm}, once")
    oneshot = re.sub(r"\+[0-9-]+\.conf$", ".conf", entry(vm, longterm))
    vm.ssh(f"bootctl set-oneshot {oneshot}")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != longterm:
        raise Failure(f"{longterm} did not boot")

    log(f"set-default: the entry of {longterm}")
    vm.ssh(f"sdbootutil set-default {oneshot}")
    log(f"reboot: the entry of {longterm}, the default")
    check_boot(vm, vm.reboot())
    if vm.ssh("uname -r").stdout.strip() != longterm:
        raise Failure(f"{longterm} did not boot")

    # The default kernel goes.  The timer updates the predictions
    log("remove kernel-longterm, the default")
    since = vm.ssh("date +%s").stdout.strip()
    zypper(vm, "rm kernel-longterm")
    # The timer is 30 s, and its AccuracySec (1 min by default) can delay it
    for _ in range(20):
        time.sleep(5)
        if "sdbootutil-update-predictions.service" in predictions_since(vm, since):
            break
    else:
        raise Failure("the timer did not update the predictions within 100 s")
    log("reboot: the default entry")
    check_boot(vm, vm.reboot())
    if entry(vm, longterm):
        raise Failure(f"the entry of {longterm} is still there")
    if vm.ssh("uname -r").stdout.strip() != default:
        raise Failure(f"{default} did not boot")

    # dracut-fips adds a dracut module, and asks for a new initrd in %post
    log("a new initrd only: install dracut-fips")
    before = initrd(vm, default)
    zypper(vm, "in --no-recommends dracut-fips")
    log("reboot: the new initrd")
    check_boot(vm, vm.reboot())
    if initrd(vm, default) == before:
        raise Failure("the initrd did not change")
