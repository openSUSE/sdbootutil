# Combustion examples

Combustion configures a MicroOS image at its first boot.  These scripts
set up the features of sdbootutil there: disk encryption (FDE) and
unified kernel images (UKIs).

## Use

Copy one script as `combustion/script` on a disk with the label
`combustion`:

```
mkdir -p config/combustion
cp fde-tpm2 config/combustion/script
mkisofs -R -full-iso9660-filenames -o combustion.iso -V combustion config
```

Attach `combustion.iso` to the machine before its first boot.

Each script has its settings at the top.  Replace every `SECRET_*`
placeholder.  Make `ROOT_HASH` with `openssl passwd -6`.  The scripts
with partitions also have the disk, the number of the root partition
and the sizes.

## Examples

| Script            | What it does |
|-------------------|--------------|
| `fde-tpm2`        | Encrypt the root.  TPM2, a password and a recovery key open it |
| `fde-home-swap`   | Add /home and swap partitions, and encrypt the three |
| `fde-var-home`    | Add /var and /home partitions, and encrypt the three |
| `fde-var-swap`    | Add /var and swap partitions, and encrypt the three |
| `plain-home-swap` | Add /home and swap partitions, without encryption |
| `uki-local`       | Boot UKIs built and signed on the machine |
| `uki-own-keys`    | Boot UKIs signed with your own key |
| `uki-packages`    | Boot the UKIs of the kernel packages |

A UKI script can follow an FDE one: copy the lines after `exec` of the
UKI script before the `exec` line at the end of the FDE script.

## How it works

disk-encryption-tool encrypts the devices in the initrd, after the
script.  Then `sdbootutil-enroll.service` enrolls the methods in the
`sdbootutil-enroll.*` credentials.  The scripts store them with
`systemd-creds`, encrypted with the TPM2 and the host key.  The service
deletes these files when it starts, so the password does not stay on
the disk.

With `escrow.pem` next to the script, `fde-tpm2` escrows the recovery
key and the recovery PIN instead of showing them (see "Escrow" in
sdbootutil(8)).  The records wait in /var/lib/sdbootutil/escrow until
they are collected, or until the escrow hook of a package uploads them.
The TPM2 recovery slot is enrolled later, by hand, from a boot of a UKI
with Secure Boot: `sdbootutil enroll --method tpm2-recovery`.

`uki-packages` needs the network, to install the package with the UKI.

sdbootutil never makes the key of the UKIs in the image or in
combustion.  `sdbootutil-sync-mok.service` makes it at the first boot,
on the machine.  Without Secure Boot, the UKIs boot from the next boot.
With Secure Boot, MokManager asks at the next boot to enroll the
certificate of the key, with the MOK password of the script.  The
service makes the UKI entries at the boot after that.  The MOK password
stays in the kernel keyring, and is never written to the disk.

`uki-own-keys` brings the keys instead: the key that signs the UKIs,
and with FDE the key of the PCR 11 policy.  For example:

    openssl req -x509 -newkey rsa:4096 -nodes -days 3650 \
        -subj "/CN=My UKI key" -addext extendedKeyUsage=codeSigning \
        -keyout key.pem -out certificate.pem
    openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out pcr-key.pem
    openssl pkey -in pcr-key.pem -pubout -out pcr-public-key.pem

The script stores the private keys encrypted with the TPM2 and the host
key.  Use the same keys on many machines to sign their UKIs with one key.

See sdbootutil(8) for the details.
