# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: Copyright 2026 SUSE LLC
#
# A KMP with a module of the initrd: weak-modules2 asks sdbootutil for a
# new initrd of that kernel only.  The kernel and the entries of the
# other snapshots stay, and the TPM2 opens the root after the install
# and after the removal

from enroll import first_boot
from kernel import ENTRIES, entry, zypper
from vm import Failure, check_boot, log

NAME = "sdbootutil-test-kmp-default"

# A copy of a module of the system: the real module of the kernel,
# from updates/
SPEC = """%%global debug_package %%{nil}
%%global __os_install_post %%{nil}
%%global _build_id_links none
Name: %(name)s
Version: 1
Release: 1
Summary: Test KMP
License: MIT
%%description
Test KMP.
%%install
mkdir -p %%{buildroot}/usr/lib/modules/%(krel)s/updates
cp /usr/lib/modules/%(krel)s/%(module)s %%{buildroot}/usr/lib/modules/%(krel)s/updates/
%%post
/usr/lib/module-init-tools/weak-modules2 --verbose --add-kmp %%{name}-%%{version}-%%{release}
%%postun
echo /usr/lib/modules/%(krel)s/updates/%(base)s | /usr/lib/module-init-tools/weak-modules2 --verbose --remove-kmp %%{name}-%%{version}-%%{release}
%%files
/usr/lib/modules/%(krel)s/updates
"""


def entries(vm):
    """The linux and initrd files of every entry, by entry name."""
    out = vm.ssh(f"grep -H '^\\(linux\\|initrd\\) ' {ENTRIES}/*.conf").stdout
    files = {}
    for line in out.splitlines():
        path, value = line.split(":", 1)
        key, value = value.split()[:2]
        files.setdefault(path.rsplit("/", 1)[1], {})[key] = value
    return files


def others_stay(vm, before, default):
    after = entries(vm)
    for name, files in before.items():
        if name != default and after.get(name) != files:
            raise Failure(f"the entry {name} changed: {files} -> {after.get(name)}")


def run(vm):
    first_boot(vm)
    krel = vm.ssh("uname -r").stdout.strip()
    # dracut adds the driver of the root disk by name, so from updates/.
    # It adds the crypto modules by directory, always from kernel/
    module = vm.ssh("modinfo -n \"$(basename \"$(readlink -f /sys/block/vda/device/driver/module)\")\""
                    ).stdout.strip().split(f"{krel}/", 1)[-1]
    base = module.rsplit("/", 1)[1]

    log(f"build {NAME} with {base}")
    zypper(vm, "in --no-recommends rpm-build")
    spec = SPEC % {"name": NAME, "krel": krel, "module": module, "base": base}
    vm.ssh("cat > /root/kmp.spec", input=spec)
    vm.ssh("rpmbuild -bb --define '_topdir /root/rpmbuild' /root/kmp.spec > /root/rpmbuild.log 2>&1"
           " || { tail -20 /root/rpmbuild.log; exit 1; }")

    for step, args in (("install", f"in --allow-unsigned-rpm /root/rpmbuild/RPMS/*/{NAME}-1-1.*.rpm"),
                       ("remove", f"rm {NAME}")):
        name = entry(vm, krel)
        before = entries(vm)
        log(f"{step} {NAME}")
        zypper(vm, args)
        after = entries(vm)
        if name not in after:
            raise Failure(f"{step}: the entry {name} is gone")
        if after[name]["linux"] != before[name]["linux"]:
            raise Failure(f"{step}: the kernel of {name} changed")
        if after[name]["initrd"] == before[name]["initrd"]:
            raise Failure(f"{step}: the initrd of {name} did not change")
        others_stay(vm, before, name)
        has = vm.ssh(f"lsinitrd \"$(bootctl -x)\"{after[name]['initrd']} | grep -c '{krel}/updates/{base}'",
                     check=False).stdout.strip() != "0"
        if has != (step == "install"):
            raise Failure(f"{step}: updates/{base} is {'not ' if not has else ''}in the new initrd")
        log(f"reboot: after the {step}")
        check_boot(vm, vm.reboot())
