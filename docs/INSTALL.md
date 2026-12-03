# Installing KalebOS to disk

The live ISO already boots in VirtualBox/VMware. For a permanent install the ISO also carries
Debian's installer (d-i, with `live-installer`), which copies the live system to disk.
See the build notes in `build/build.sh` (`--debian-installer live`).

1. Boot the ISO and choose **Install** from the boot menu.
2. Follow the installer (language, disk, user). It unpacks the KalebOS image onto the disk and installs GRUB.
3. On first boot, log in on the first console: the KalebOS session starts automatically
   (`~/.bash_profile` from `/etc/skel`), and the installer's late command enables auto-login.

Your Stream (`~/.kaleb/stream.jsonl`) lives in your home directory. On the live ISO the home directory
is RAM-backed, so notes and history vanish at shutdown; on an installed system they persist.
