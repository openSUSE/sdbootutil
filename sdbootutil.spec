#
# spec file for package sdbootutil
#
# Copyright (c) 2026 SUSE LLC
#
# All modifications and additions to the file contributed by third parties
# remain the property of their copyright owners, unless otherwise agreed
# upon. The license for this file, and modifications and additions to the
# file, is the same license as for the pristine package itself (unless the
# license for the pristine package is not an Open Source License, in which
# case the license is the MIT License). An "Open Source License" is a
# license that conforms to the Open Source Definition (Version 1.9)
# published by the Open Source Initiative.

# Please submit bugfixes or comments via https://bugs.opensuse.org/
#


# Body shared by the file triggers below.  `sdbootutil update` is the
# one command that reconciles the ESP with the system: the bootloader,
# the shim and the extra entries that other packages drop in
# `entries.d`.  It is asked here for all of them, because the answer
# to "did any of them change" is the same command.
#
# The `--disable-predictions` marker is set by the snapper plugin,
# which already scheduled a deferred update-predictions for this
# transaction.  The plugin sets it in the pre snapshot, so it is here
# before this trigger runs, and the deferred service runs after the
# post snapshot, once the entries that this trigger does not touch are
# in place.  Updating the predictions here too builds the pcrlock
# policy and rewrites the TPM2 NVIndex a second time, inside the rpm
# transaction, and that first policy is discarded by the deferred run
# seconds later.
#
# Without the snapper plugin there is no marker and no deferral, so
# the trigger stays the only chance to update the predictions
%global sdbootutil_update_trigger()					\
cat > /dev/null || :							\
[ "$YAST_IS_RUNNING" != 'instsys' ] || exit 0				\
[ -e /sys/firmware/efi/efivars ] || exit 0				\
[ -z "$TRANSACTIONAL_UPDATE" ] || exit 0				\
[ -z "$VERBOSE_FILETRIGGERS" ] || echo "%{name}-%{version}-%{release}: updating bootloader" \
predictions=								\
[ ! -e /run/sdbootutil/update-predictions ] || predictions=--disable-predictions \
if [ -e /etc/sysconfig/bootloader ]; then				\
	. /etc/sysconfig/bootloader &> /dev/null			\
	if [ "$LOADER_TYPE" = "grub2-bls" ] || [ "$LOADER_TYPE" = "systemd-boot" ]; then \
		sdbootutil update $predictions				\
	fi								\
else									\
	sdbootutil update $predictions					\
fi									\
%{nil}

Name:           sdbootutil
Version:        0
Release:        0
Summary:        Bootctl wrapper for BLS boot loaders
License:        MIT
URL:            https://github.com/openSUSE/sdbootutil
Source:         %{name}-%{version}.tar
BuildRequires:  rubygem(asciidoctor)
BuildRequires:  systemd-rpm-macros
# For tests/unit
BuildRequires:  binutils
BuildRequires:  cpio
BuildRequires:  cryptsetup
BuildRequires:  jq
BuildRequires:  keyutils
BuildRequires:  libtss2-tcti-device0
BuildRequires:  openssl
BuildRequires:  systemd
BuildRequires:  systemd-boot
BuildRequires:  tpm2.0-tools
BuildRequires:  udev
Requires:       %{name}-dracut-measure-pcr
Requires:       (%{name}-snapper if (snapper and btrfsprogs))
Requires:       (%{name}-tukit if read-only-root-fs)
# objcopy and objdump, to build, read and sign the UKIs and addons
Requires:       binutils
Requires:       cpio
# 2.4.0 for --disable-external-tokens, used to validate a password
Requires:       cryptsetup >= 2.4.0
Requires:       diffutils
Requires:       dracut
Requires:       dracut-pcr-signature
Requires:       e2fsprogs
Requires:       efibootmgr
Requires:       jq
Requires:       keyutils
Requires:       libtss2-tcti-device0
Requires:       openssl
Requires:       qrencode
Requires:       sed
Requires:       tpm2.0-tools
# For bootctl and systemd-pcrlock
Requires:       udev
Requires:       util-linux-systemd
Supplements:    ((grub2-x86_64-efi-bls and shim) unless (grub2-x86_64-efi or grub2-arm64-efi or grub2-riscv64-efi))
Supplements:    ((systemd-boot and shim) unless (grub2-x86_64-efi or grub2-arm64-efi or grub2-riscv64-efi))
# Removes the dropped kernel-install plugin from installed systems
Obsoletes:      %{name}-kernel-install < %{version}-%{release}
Conflicts:      fde-tools
BuildArch:      noarch
ExclusiveArch:  aarch64 %{arm} riscv64 x86_64
%{?systemd_requires}

%description
bootctl wrapper for BLS boot loaders, like systemd-boot and grub2-bls.
Implements also the life cycle of a full disk encryption installation,
based on systemd.

%package snapper
Summary:        Plugin script for snapper
Requires:       %{name} = %{version}
Requires:       btrfsprogs
Requires:       snapper
BuildArch:      noarch

%description snapper
Plugin scripts for snapper to handle BLS config files

%package tukit
Summary:        Plugin script for tukit
Requires:       %{name} = %{version}
Requires:       tukit
BuildArch:      noarch

%description tukit
Plugin scripts for tukit to handle BLS config files

%package enroll
Summary:        Full disk encryption enrollment
Requires:       %{name} = %{version}
BuildArch:      noarch

%description enroll
Systemd service and script for full disk encryption enrollment.

%package jeos-firstboot-enroll
Summary:        JEOS module for full disk encryption enrollment
Requires:       %{name} = %{version}
Requires:       %{name}-enroll = %{version}
Requires:       jeos-firstboot
BuildArch:      noarch

%description jeos-firstboot-enroll
JEOS module for full disk encryption enrollment. The module
present the different options and delegate into sdbootutil-enroll
service the effective enrollment.

%package jeos-firstboot-uki
Summary:        JEOS module for the kind of boot entry and the key of the UKIs
Requires:       %{name} = %{version}
Requires:       jeos-firstboot
Requires:       mokutil
BuildArch:      noarch

%description jeos-firstboot-uki
JEOS module that chooses between the kernel and the initrd, the UKIs
of the kernel packages and the UKIs built on the machine.  With Secure
Boot it enrolls in MOK the key that signs them, explains the reboots,
and shows what to do in MokManager.

%package bash-completion
Summary:        Bash completions for sdbootutil
Requires:       %{name} = %{version}
Requires:       bash
Requires:       bash-completion
Supplements:    (%{name} and bash-completion)
BuildArch:      noarch

%description bash-completion
Bash completions script for sdbootutil.
Allows the user to press TAB to see available commands,
options and parameters.

%package dracut-measure-pcr
Summary:        Dracut module to measure PCR 15 and finish a TPM2 recovery
BuildRequires:  pkgconfig
BuildRequires:  rpm-config-SUSE
BuildRequires:  pkgconfig(dracut)
Requires:       cryptsetup
Requires:       dracut
Requires:       keyutils
BuildArch:      noarch

%description dracut-measure-pcr
Dracut module from sdbootutil to measure PCR 15 in non-UKIs systems,
and to add a temporary key slot in the initrd after a TPM2 recovery

%prep
%autosetup -p1

%build
asciidoctor -b manpage -a version=%{version} sdbootutil_man.adoc -o sdbootutil.8

%install
install -D -m 755 %{name} %{buildroot}%{_bindir}/%{name}
install -D -m 644 %{name}.8 %{buildroot}%{_mandir}/man8/%{name}.8
sed -i 's/^version=git$/version="%{version}"/' %{buildroot}%{_bindir}/%{name}
grep -q '^version="%{version}"$' %{buildroot}%{_bindir}/%{name}

# Update prediction service
install -D -m 644 %{name}-update-predictions.service \
	%{buildroot}%{_unitdir}/%{name}-update-predictions.service
install -D -m 644 %{name}-sync-mok.service \
	%{buildroot}%{_unitdir}/%{name}-sync-mok.service
install -D -m 644 %{name}-tpm2-recovery.service \
	%{buildroot}%{_unitdir}/%{name}-tpm2-recovery.service
install -D -m 755 sdbootutil-pcrlock-generator.sh %{buildroot}%{_systemdgeneratordir}/sdbootutil-pcrlock-generator

# fwupd unlocks the firmware measurements through systemd-pcrlock
install -D -m 644 pcrlock-socket-override.conf \
	%{buildroot}%{_unitdir}/systemd-pcrlock.socket.d/sdbootutil-override.conf
install -D -m 644 pcrlock-service-override.conf \
	%{buildroot}%{_unitdir}/systemd-pcrlock@.service.d/sdbootutil-override.conf

# Enrollment service
install -m 755 %{name}-enroll %{buildroot}%{_bindir}/%{name}-enroll
install -D -m 644 %{name}-enroll.service %{buildroot}%{_unitdir}/%{name}-enroll.service

# Jeos module
install -D -m 644 jeos-firstboot-enroll-override.conf \
	%{buildroot}%{_unitdir}/jeos-firstboot.service.d/jeos-firstboot-enroll-override.conf
install -D -m 644 jeos-firstboot-enroll %{buildroot}%{_datadir}/jeos-firstboot/modules/enroll
install -D -m 644 jeos-firstboot-uki %{buildroot}%{_datadir}/jeos-firstboot/modules/uki
install -D -m 644 jeos-firstboot-uki-override.conf \
	%{buildroot}%{_unitdir}/jeos-firstboot.service.d/jeos-firstboot-uki-override.conf

# Snapper
install -D -m 755 10-%{name}.snapper %{buildroot}%{_prefix}/lib/snapper/plugins/10-%{name}.snapper
install -D -m 644 snapper-override.conf \
	%{buildroot}%{_unitdir}/snapperd.service.d/sdbootutil-override.conf
for service in backup boot cleanup timeline; do
	install -D -m 644 snapper-override.conf \
		%{buildroot}%{_unitdir}/snapper-"$service".service.d/sdbootutil-override.conf
done

# Tukit
install -D -m 755 10-%{name}.tukit %{buildroot}%{_prefix}/lib/tukit/plugins/10-%{name}.tukit
install -D -m 644 10-%{name}.tukit.conf %{buildroot}%{_prefix}%{_sysconfdir}/tukit.conf.d/10-%{name}.conf

# Bash completions
install -D -m 644 completions/bash_sdbootutil %{buildroot}%{_datadir}/bash-completion/completions/sdbootutil

# Dracut module
install -D -m 755 module-setup.sh %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/module-setup.sh
install -D -m 755 measure-pcr-generator.sh %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/measure-pcr-generator.sh
install -D -m 644 measure-pcr-boundary.service %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/measure-pcr-boundary.service
install -D -m 644 measure-pcr-pcrextend.conf %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/measure-pcr-pcrextend.conf
install -D -m 755 tpm2-recovery-initrd.sh %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/tpm2-recovery-initrd.sh
install -D -m 644 tpm2-recovery-initrd.service %{buildroot}%{_prefix}/lib/dracut/modules.d/50measure-pcr/tpm2-recovery-initrd.service

# kernel-install must not touch the entries of sdbootutil
install -D -m 644 kernel-install.conf %{buildroot}%{_prefix}/lib/kernel/install.conf.d/50-%{name}.conf

# tmpfiles
install -Dpm 0644 %{name}.conf %{buildroot}%{_tmpfilesdir}/%{name}.conf

# tmpfiles_create macro is a noop, and the directories in /var/lib
# will be present in the next reboot.  The problem is that when the
# package is installed by YaST / Agama, this directory needs to be
# present, as sdbootutil is called for enrollment
install -d -m 700 %{buildroot}%{_sharedstatedir}/%{name}

# Drop-in point for the extra boot entries of other packages.  It is
# owned here, and not only by whoever drops a file in it, because it
# is the interface and because the file trigger below watches it
install -d -m 755 %{buildroot}%{_prefix}/lib/%{name}/entries.d

%check
tests/unit || test $? = 77

# The package is noarch: %%{_build_arch} would be "noarch"
%transfiletriggerin -- %{_prefix}/lib/systemd/boot/efi %{_datadir}/grub2/x86_64-efi %{_datadir}/grub2/arm64-efi %{_datadir}/grub2/riscv64-efi %{_datadir}/efi/x86_64 %{_datadir}/efi/aarch64 %{_datadir}/efi/riscv64 %{_prefix}/lib/%{name}/entries.d
%sdbootutil_update_trigger

# An extra entry is removed by the same `sdbootutil update` that adds
# it: `install_extra_entries` deletes the ESP binary and the loader
# entry of every `entries.d` file that is no longer there.  Nothing
# else would notice the removal, so without this trigger the menu
# keeps offering an entry whose package is gone.  The bootloader
# directories are deliberately not watched here: a bootloader is
# removed only to install another one, and that installation fires the
# trigger above
%transfiletriggerpostun -- %{_prefix}/lib/%{name}/entries.d
%sdbootutil_update_trigger

%preun
%service_del_preun %{name}-update-predictions.service %{name}-sync-mok.service %{name}-tpm2-recovery.service

%postun
%service_del_postun %{name}-update-predictions.service %{name}-sync-mok.service %{name}-tpm2-recovery.service

%pre
%service_add_pre %{name}-update-predictions.service %{name}-sync-mok.service %{name}-tpm2-recovery.service

%post
%service_add_post %{name}-update-predictions.service %{name}-sync-mok.service %{name}-tpm2-recovery.service
%tmpfiles_create %{name}.conf

%preun enroll
%service_del_preun %{name}-enroll.service

%postun enroll
%service_del_postun %{name}-enroll.service

%pre enroll
%service_add_pre %{name}-enroll.service

%post enroll
%service_add_post %{name}-enroll.service

%post dracut-measure-pcr
%{?regenerate_initrd_post}

%posttrans dracut-measure-pcr
%{?regenerate_initrd_posttrans}

%postun dracut-measure-pcr
%{?regenerate_initrd_post}

%files
%license LICENSE
%doc README.md examples
%{_bindir}/%{name}
%{_mandir}/man8/%{name}.8%{?ext_man}
%{_unitdir}/%{name}-update-predictions.service
%{_unitdir}/%{name}-sync-mok.service
%{_unitdir}/%{name}-tpm2-recovery.service
%{_systemdgeneratordir}/sdbootutil-pcrlock-generator
%dir %{_unitdir}/systemd-pcrlock.socket.d
%{_unitdir}/systemd-pcrlock.socket.d/sdbootutil-override.conf
%dir %{_unitdir}/systemd-pcrlock@.service.d
%{_unitdir}/systemd-pcrlock@.service.d/sdbootutil-override.conf
%dir %{_sharedstatedir}/%{name}
%ghost %attr(0700,root,root) %dir %{_rundir}/%{name}
%{_tmpfilesdir}/%{name}.conf
%dir %{_prefix}/lib/kernel
%dir %{_prefix}/lib/kernel/install.conf.d
%{_prefix}/lib/kernel/install.conf.d/50-%{name}.conf
%dir %{_prefix}/lib/%{name}
%dir %{_prefix}/lib/%{name}/entries.d

%files snapper
%dir %{_prefix}/lib/snapper
%dir %{_prefix}/lib/snapper/plugins
%{_prefix}/lib/snapper/plugins/*
%dir %{_unitdir}/snapperd.service.d
%{_unitdir}/snapperd.service.d/sdbootutil-override.conf
%dir %{_unitdir}/snapper-backup.service.d
%{_unitdir}/snapper-backup.service.d/sdbootutil-override.conf
%dir %{_unitdir}/snapper-boot.service.d
%{_unitdir}/snapper-boot.service.d/sdbootutil-override.conf
%dir %{_unitdir}/snapper-cleanup.service.d
%{_unitdir}/snapper-cleanup.service.d/sdbootutil-override.conf
%dir %{_unitdir}/snapper-timeline.service.d
%{_unitdir}/snapper-timeline.service.d/sdbootutil-override.conf

%files tukit
%dir %{_prefix}/lib/tukit
%dir %{_prefix}/lib/tukit/plugins
%{_prefix}/lib/tukit/plugins/*
%dir %{_prefix}%{_sysconfdir}/tukit.conf.d
%{_prefix}%{_sysconfdir}/tukit.conf.d/*

%files enroll
%{_bindir}/%{name}-enroll
%{_unitdir}/%{name}-enroll.service

%files jeos-firstboot-enroll
%dir %{_datadir}/jeos-firstboot
%dir %{_datadir}/jeos-firstboot/modules
%{_datadir}/jeos-firstboot/modules/enroll
%dir %{_unitdir}/jeos-firstboot.service.d
%{_unitdir}/jeos-firstboot.service.d/jeos-firstboot-enroll-override.conf

%files jeos-firstboot-uki
%dir %{_datadir}/jeos-firstboot
%dir %{_datadir}/jeos-firstboot/modules
%{_datadir}/jeos-firstboot/modules/uki
%dir %{_unitdir}/jeos-firstboot.service.d
%{_unitdir}/jeos-firstboot.service.d/jeos-firstboot-uki-override.conf

%files bash-completion
%dir %{_datadir}/bash-completion
%dir %{_datadir}/bash-completion/completions
%{_datadir}/bash-completion/completions/sdbootutil

%files dracut-measure-pcr
%dir %{_prefix}/lib/dracut
%dir %{_prefix}/lib/dracut/modules.d
%{_prefix}/lib/dracut/modules.d/50measure-pcr

%changelog
