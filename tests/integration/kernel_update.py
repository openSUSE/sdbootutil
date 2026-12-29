# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# The kernel update of a user: a newer kernel-default next to the one
# of the image, then purge-kernels removes the old one.  Tumbleweed
# purges at the next boot (purge-kernels.service), MicroOS in the next
# transaction

import time

from enroll import first_boot
from kernel import entry, zypper
from vm import Failure, check_boot, check_state, log

# TEST ONLY: a newer kernel when the image has the one of the repo
STABLE = "https://download.opensuse.org/repositories/Kernel:/stable/standard/"


def newer(vm, pkg, repo, have):
    """True when REPO has a version of PKG newer than HAVE.  zypper vcmp
    exits 11 when the first version is newer."""
    out = vm.ssh(f"zypper -n se -s --match-exact -t package -r {repo} {pkg}", check=False).stdout
    for line in out.splitlines():
        cols = [c.strip() for c in line.split("|")]
        if len(cols) == 6 and cols[1] == pkg and not cols[0].startswith("i") and \
           vm.ssh(f"zypper -n vcmp {cols[3]} {have}", check=False).returncode == 11:
            return True
    return False


def wait_purge(vm):
    """Until purge-kernels.service, of this boot, is done."""
    for _ in range(60):
        # zypper holds a shutdown inhibitor while it runs
        state = vm.ssh("systemctl show -P ActiveState purge-kernels.service").stdout.strip()
        if state not in ("activating", "active"):
            return
        time.sleep(5)


def run(vm):
    first_boot(vm)
    old = vm.ssh("uname -r").stdout.strip()
    # kernel-default-base in Minimal-VM, kernel-default in MicroOS
    pkg, have = vm.ssh("rpm -qf --qf '%{NAME} %{VERSION}-%{RELEASE}'"
                       f" /usr/lib/modules/{old}/vmlinuz").stdout.split()
    args = f"in --no-recommends {pkg}"
    if not newer(vm, pkg, "repo-oss", have):
        log(f"the repo has the {pkg} of the image: kernel-default of Kernel:stable")
        vm.ssh(f"zypper -n ar -G -p 90 {STABLE} kernel-stable && zypper -n ref kernel-stable")
        if not newer(vm, "kernel-default", "kernel-stable", have):
            raise Failure(f"no kernel-default newer than {old}")
        args = "in --no-recommends --from kernel-stable --allow-vendor-change kernel-default"
    # The default keeps latest-1 too, so one update purges nothing
    vm.ssh("mkdir -p /etc/zypp/zypp.conf.d && printf '[main]\\nmultiversion.kernels = latest,running\\n'"
           " > /etc/zypp/zypp.conf.d/90-integration-purge.conf")

    log(f"update the kernel, from {old}")
    zypper(vm, args)
    armed = vm.ssh("test -e /boot/do_purge_kernels", check=False).returncode == 0
    log("reboot: the new kernel")
    prompts = vm.reboot()
    # The checks see a half done purge: the files of the kernel are gone
    # before its entry
    if armed:
        wait_purge(vm)
    check_boot(vm, prompts)
    new = vm.ssh("uname -r").stdout.strip()
    if new == old:
        raise Failure(f"{old} booted, not the new kernel")

    log(f"purge-kernels: {old} goes")
    ro = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    if ro:
        vm.ssh("transactional-update -n run zypper -n purge-kernels > /root/purge.log 2>&1")
        log("reboot: the purge")
        check_boot(vm, vm.reboot())
    else:
        # A new package name: its first install does not arm the service
        if not armed:
            vm.ssh("zypper -n purge-kernels > /root/purge.log 2>&1")
        check_state(vm)
    if vm.ssh(f"test -e /usr/lib/modules/{old}/vmlinuz", check=False).returncode == 0:
        raise Failure(f"{old} is still installed")
    if entry(vm, old):
        raise Failure(f"the entry of {old} is still there")
    log("reboot: after the purge")
    check_boot(vm, vm.reboot())
