# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# Many initrds of another snapshot without a reboot, built in its
# chroot: "transactional-update initrd" (MicroOS), "sdbootutil
# mkinitrd" on a snapper snapshot (Tumbleweed).  Mounts, devices and
# temporary files do not grow (issue 597 stacked a mount at each run).
# The mounts of a container host are there too

from enroll import first_boot
from tu_rollback import tu
from vm import Failure, check_boot, check_state, log

RUNS = 5
NESTED = ("/var/lib/integration-nested", "/home/integration-nested")
# Below an ext4 mount, so the chroot binds the binds too
MOUNTS = r"""set -e
d=/var/lib/integration-nested
mkdir -p $d/src $d/ovl/lower $d/ovl/upper $d/ovl/work $d/ovl/merged
mount -t overlay overlay -o lowerdir=$d/ovl/lower,upperdir=$d/ovl/upper,workdir=$d/ovl/work $d/ovl/merged
for i in $(seq 20); do mkdir -p $d/bind$i && mount --bind $d/src $d/bind$i; done
systemd-mount --automount=yes --type=tmpfs tmpfs /var/lib/integration-auto
ls /var/lib/integration-auto > /dev/null
"""


# After the predictions that the run started.  Services with PrivateTmp
# come and go in /tmp
def footprint(vm, esp):
    vm.ssh("for i in $(seq 60); do systemctl -q is-active sdbootutil-update-predictions.timer"
           " sdbootutil-update-predictions.service || break; sleep 5; done")
    cmd = ("echo mounts $(findmnt -rn | wc -l); echo loop $(losetup -nl | wc -l); echo dm $(dmsetup ls | wc -l);"
           + "".join(f" echo nested {t} $(findmnt -rno TARGET | grep -cx {t});" for t in NESTED) +
           " find /tmp /var/tmp /run/sdbootutil -mindepth 1 -maxdepth 1 ! -name 'systemd-private-*' -printf 'file %p\\n' 2> /dev/null;")
    if esp:
        cmd += " echo esp $(find /boot/efi -type f | wc -l)"
    return set(vm.ssh(cmd).stdout.splitlines())


def run(vm):
    first_boot(vm)
    transactional = vm.ssh("findmnt -no OPTIONS /").stdout.startswith("ro")
    if not transactional:
        snap = vm.ssh("snapper create -p -c number -d integration").stdout.strip()
    log("an overlay, 20 binds and an automount")
    vm.ssh(MOUNTS)
    first = None
    for i in range(1, RUNS + 1):
        if transactional:
            log(f"transactional-update initrd, run {i}")
            tu(vm, "initrd")
        else:
            log(f"sdbootutil mkinitrd {snap}, run {i}")
            vm.ssh(f"sdbootutil mkinitrd {snap} > /root/mkinitrd.log 2>&1 || {{ tail -20 /root/mkinitrd.log; exit 1; }}")
        # On MicroOS each run is a new snapshot, with its files in the ESP
        now = footprint(vm, not transactional)
        wrong = [t for t in NESTED if f"nested {t} 1" not in now]
        if wrong:
            raise Failure(f"not mounted once after run {i}: {' '.join(wrong)}")
        if first is None:
            first = now
        elif now != first:
            raise Failure(f"run {i} changed: {' '.join(sorted(first - now))} -> {' '.join(sorted(now - first))}")
    check_state(vm)

    log("reboot")
    check_boot(vm, vm.reboot())
