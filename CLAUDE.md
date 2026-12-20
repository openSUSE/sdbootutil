# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

`sdbootutil` is a bootctl wrapper for BLS (Boot Loader Specification) boot loaders (systemd-boot and grub2-bls) designed for btrfs-based, snapper-managed systems. It manages the full lifecycle of bootloader installations with Full Disk Encryption (FDE) support based on systemd.

**Key Capabilities:**
- Installs and updates systemd-boot with shim for secure boot
- Manages kernel entries in ESP (EFI System Partition) with snapshot awareness
- Handles btrfs snapshots via snapper integration
- Implements full disk encryption enrollment (TPM2, FIDO2, password)
- Uses checksums for kernel/initrd deduplication across snapshots
- Manages PCR (Platform Configuration Register) predictions for TPM2

## Architecture

### Core Components

1. **`sdbootutil` (main bash script)** - 4400+ lines
   - Primary interface for all bootloader operations
   - Handles kernel/entry management, snapshot integration, FDE enrollment
   - Entry point for snapper hooks and RPM triggers

2. **Integration Scripts:**
   - `10-sdbootutil.snapper` - Snapper plugin for snapshot lifecycle hooks
   - `10-sdbootutil.tukit` - Tukit plugin for transactional systems

3. **FDE/TPM Components:**
   - `measure-pcr-generator.sh` - Enables and orders the PCR 15 volume key measurements
   - `measure-pcr-boundary.service` - Measures the end of the initrd into PCR 15
   - `tpm2-recovery-initrd.sh` (+ `.service`) - After `tpm2-recovery-restore`,
     adds a temporary key slot in the initrd through the recovery token, and
     puts its key in the "cryptsetup" keyring of root
   - `sdbootutil-pcrlock-generator.sh` - Makes a TPM2 device opened after
     the initrd wait for /var, where the pcrlock policy is
   - `pcrlock-socket-override.conf`, `pcrlock-service-override.conf` - Drop-ins
     for `systemd-pcrlock.socket` / `systemd-pcrlock@.service`, so fwupd can
     unlock the firmware measurements before an update (`sync_pcrlock_policy`)
   - `sdbootutil-enroll` - Enrollment service wrapper
   - `jeos-firstboot-enroll` - JEOS integration for first-boot enrollment

### How Snapshots Work

Unlike standard systemd-boot which assumes one OS instance per kernel version, sdbootutil extends this for btrfs snapshots where multiple subvolumes share kernels:

- **Entry naming:** `{machine-id}-{version}-{snapshot}.conf` (e.g., `2ceda9f-6.2.1-1-default-15.conf`)
- **Kernel/initrd deduplication:** Uses checksums instead of snapshot numbers in filenames
  - Example: `linux-b021b508eb42b2afd06de8f0242b9727aa7dc494`
  - Allows multiple snapshots to share same kernel/initrd files
- **Reference counting:** Uses `bootctl unlink` and `bootctl cleanup` to safely remove entries
- **Initrd reuse:** Intelligently reuses initrds from parent snapshots when possible

### System Integration Points

**Snapper Hooks** (`10-sdbootutil.snapper`):
- `create-snapshot-post`: Updates bootloader, adds entries (Tumbleweed) or defers to set-default (transactional)
- `delete-snapshot-pre`: Removes the entries of the kernels in the snapshot
- `delete-snapshot-post`: Cleans up the entries left for the deleted snapshot
- `set-default-snapshot-post`: Sets bootloader default, adds entries (transactional systems only)

**Kernel package install/remove** (the kernel scriptlets of suse-module-tools):
- Call `sdbootutil add-kernel` / `remove-kernel` directly
- Only when `sdbootutil is-installed` succeeds, and never inside
  `transactional-update`: there the snapper plugin adds the entries
- This replaced an rpm file trigger: file triggers were unreliable with zypper
  and cannot make an rpm transaction fail

**`kernel-install`** is not used.  `kernel-install.conf` (installed as
`/usr/lib/kernel/install.conf.d/50-sdbootutil.conf`) sets `layout=other`.
With the layout `bls`, `kernel-install remove` deletes the entries of every
snapshot for that kernel, and the directory they share.

**Transactional vs Non-Transactional:**
- **Transactional (MicroOS):** Kernel entries added in `set-default-snapshot-post` after transaction completes
- **Non-Transactional (Tumbleweed):** Kernel entries added immediately in `create-snapshot-post`

## Common Commands

### Build

Nothing to compile: everything is shell.  For the RPM build, see
sdbootutil.spec (%install section).

### Testing sdbootutil

```bash
# Enable trace mode (outputs to /var/log/sdbootutil.log)
sudo ./sdbootutil --start-trace-code <command>
sudo ./sdbootutil --stop-trace-code

# Verbose output
sudo ./sdbootutil -v <command>

# Check bootloader status
sudo ./sdbootutil is-installed
sudo ./sdbootutil bootloader

# List entries/kernels for snapshot
sudo ./sdbootutil list-entries [snapshot]
sudo ./sdbootutil list-kernels [snapshot]
sudo ./sdbootutil list-snapshots

# Test kernel entry management
sudo ./sdbootutil add-kernel <version> [snapshot]
sudo ./sdbootutil remove-kernel <version> [snapshot]
sudo ./sdbootutil cleanup [snapshot]
```

### Full Disk Encryption Operations

```bash
# Enroll TPM2 with PIN
sudo ./sdbootutil enroll --method tpm2+pin

# Enroll FIDO2 key
sudo ./sdbootutil enroll --method fido2

# Update PCR predictions after kernel/bootloader changes
sudo ./sdbootutil update-predictions

# List tracked encrypted devices
sudo ./sdbootutil list-devices
```

### Bootloader Management

```bash
# Install bootloader with shim (secure boot)
sudo ./sdbootutil install --secure-boot

# Check if bootloader needs update
sudo ./sdbootutil needs-update

# Update bootloader (only if newer version available)
sudo ./sdbootutil update

# Force update bootloader to match system version
sudo ./sdbootutil update --sync
```

## Configuration

### Config File Hierarchy
1. `/etc/sdbootutil.conf` - User configuration (loaded if exists)
2. Auto-generated from defaults if bootloader installed but no config exists
3. CLI arguments override config file values

**Key Config Variables:**
- `ENTRY_TOKEN` - Entry identifier (default: machine-id)
- `ESP_PATH` - ESP mount point
- `BOOTLOADER_TYPE` - "systemd-boot" or "grub2-bls"
- `UPDATE_NVRAM` - Whether to update EFI variables
- `REUSE_INITRD` - Whether to reuse initrds from parent snapshots

### ESP Directory Structure

```
ESP/
├── {entry-token}/              # e.g., 2ceda9f/
│   └── {kernel-version}/       # e.g., 6.2.1-1-default/
│       ├── linux-{checksum}    # Deduplicated kernel
│       └── initrd-{checksum}   # Deduplicated initrd
├── EFI/
│   ├── BOOT/
│   │   └── BOOTX64.EFI         # Shim for removable media
│   └── systemd/
│       ├── systemd-bootx64.efi
│       ├── shim.efi
│       └── grub.efi            # Actually systemd-boot when using shim
└── loader/
    ├── entries/
    │   └── {entry-token}-{version}-{snapshot}.conf
    └── loader.conf             # Default entry, timeout
```

## Important Implementation Details

### Entry Configuration Format

Entries include snapshot-specific `rootflags=subvol=` parameter:

```
title      openSUSE Tumbleweed
version    15_6.2.1-1-default
machine-id 2ceda9f
sort-key   opensuse-tumbleweed
options    root=UUID=... rootflags=subvol=@/.snapshots/15/snapshot
linux      /2ceda9f/6.2.1-1-default/linux-{checksum}
initrd     /2ceda9f/6.2.1-1-default/initrd-{checksum}
```

### Checksum-Based Deduplication

Function `install_kernel()` uses SHA-256 checksums to:
1. Check if identical kernel/initrd already exists in ESP
2. Reuse existing files instead of copying duplicates
3. Maintain reference counts for safe cleanup

### Initrd Reuse Logic

`reuse_initrd()` function (lines 901+):
- Compares kernel versions between snapshots
- If kernel version matches, reuses parent snapshot's initrd
- Checks both vmlinuz and modules to ensure compatibility
- Can be disabled with `--no-reuse-initrd`

### PCR Prediction System

Full disk encryption relies on PCR (Platform Configuration Register)
predictions made with `systemd-pcrlock`.  The policy lives in an NV index
that `update-predictions` rewrites without a PIN, so it accepts the PCR
values of the running system too.  PCR 15 is not part of it: it is bound
in each TPM2 slot instead, which is what keeps the slots from unsealing
once the initrd is gone.

1. **Measurement** (initrd): only the anchor (the first tracked device
   behind the root file system, `measure_anchor`) has
   `tpm2-measure-pcr=yes`.  `systemd-cryptsetup` extends PCR 15 with an
   HMAC of its volume key, `measure-pcr-generator.sh` orders every other
   TPM2 device after it, and `measure-pcr-boundary.service` extends PCR 15
   with `leave-initrd` just before switching root.

2. **Binding** (`pcr15_slot_value`): each slot is the pcrlock policy AND
   a static PCR 15 value.  The anchor is bound to 0, the other devices
   that the initrd unlocks (its crypttab) to PCR 15 after the anchor, and
   the rest to that value after `leave-initrd`.  The value comes from the
   measurement log of the boot (`pcr15_bound_value`), never from the
   volume key.  Slots enrolled before the binding get a bound one next to
   them after an update (`rebind_tpm2_slots`), and lose the old one once
   every boot entry has an initrd that supports it.

### State File for Transactional Systems

`/var/lib/misc/transactional-update.state` stores state across reboots for read-only root systems.

### Debug Tracing

When `--start-trace-code` is used:
- Creates `/var/log/sdbootutil.log`
- Enables `set -x` with BASH_XTRACEFD=3
- Custom PS4 with timestamps and source locations
- WARNING: May contain secrets (encryption keys, passwords)

## Common Development Patterns

### Writing Style

Commit messages and code comments are short, in simple language.

- One fact per sentence, in plain words.
- A commit body has 3-4 short sentences: what was wrong, what changes.
- A test comment has one line.
- Leave out reasoning that the code or the bug report already shows.

### Comments

- Comment only what the code cannot say: why it is done, a hidden
  constraint, an outside fact (a systemd behaviour, a bug number).
- Never restate the code.  If a name says it, do not comment it.
- One short comment above a block of related code, not one per step.
  A long function gets a few of these group comments.
- A function comment says what it returns or changes, in 1-2 lines,
  only when the name is not enough.
- No comment is better than an obvious one.

### Adding New Commands

1. Add command handler function (e.g., `my_command()`)
2. Add to help text in `helpandquit()`
3. Add case in main command switch (line 4353+)
4. Update bash completion in `completions/bash_sdbootutil`

### Working with Snapshots

Always use `${snapshot:-$root_snapshot}` pattern for optional snapshot argument, where `$root_snapshot` is the current/default snapshot.

### Error Handling

- Use `err()` for fatal errors (exits with status 1)
- Use `warn()` for non-fatal warnings
- Use `info()` for user-facing messages
- Use `dbg()` / `dbg_var()` / `dbg_cat()` for debug output (only when verbose mode enabled)

### Rollback Support

Functions can use `install_with_rollback()` to backup files before modification. On cleanup (error or exit), `rollback[@]` array is processed to restore backups.

## Dependencies

**Runtime:**
- systemd (for bootctl, systemd-pcrlock)
- snapper (for snapshot integration)
- dracut (for initrd generation)
- btrfs-progs (for btrfs operations)
- tpm2-tools, keyutils (for FDE)
- efibootmgr (for NVRAM management)
- jq, sed, qrencode (utilities)

**Build:**
- systemd-rpm-macros (for packaging)

## Testing Considerations

- Changes to bootloader logic should be tested in VMs with btrfs + snapper
- FDE enrollment requires TPM2 device or FIDO2 hardware
- Snapshot operations require active snapper configuration
- Secure boot testing requires shim + signed binaries in `/usr/share/efi/$(uname -m)`
- Always test both transactional and non-transactional paths

## Related Documentation

- **README.md** - Features and examples for users
- **sdbootutil_man.adoc** - The sdbootutil(8) manual page (asciidoctor, built by the spec); update it with every user-visible change
- **ARCHITECTURE.md** - Detailed explanation of bootloader spec implementation with snapshots
- **sdbootutil.spec** - RPM packaging, subpackages, dependencies
- See upstream: [Boot Loader Specification](https://uapi-group.org/specifications/specs/boot_loader_specification/)
