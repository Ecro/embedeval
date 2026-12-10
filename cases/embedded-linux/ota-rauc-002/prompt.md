Write a RAUC bundle manifest (``manifest.raucm``) covering an A/B
rootfs layout with an install-check hook.

Context:
- Target: embedded Linux device on Yocto kirkstone with RAUC 1.7.
- A/B layout: two rootfs partitions. At install time RAUC writes to
  the currently inactive slot, then flips the boot selector — an
  atomic switchover. Both slots share the class ``rootfs`` (the slots
  themselves, ``rootfs.0`` and ``rootfs.1``, are declared in the
  device's ``system.conf``, not in the bundle).
- Per-slot hooks or a global install-check hook run at defined points
  in the install pipeline. The ``[hooks]`` section names a hook
  script that exists inside the bundle and enables the global hooks
  the bundle uses.

Requirements:
1. ``[update]`` section with ``compatible=<vendor,product>``,
   ``version=<semver>``, and ``description=<string>``.
2. ``[bundle]`` section with ``format=<plain|verity>``.
3. One rootfs image section, ``[image.rootfs]``, with ``filename``,
   ``sha256``, and ``size`` directives. The bundle carries a single
   rootfs image; RAUC installs it into whichever rootfs slot is
   inactive.
4. ``[hooks]`` section registering the global install-check hook:
   ``filename=<hook-script-name>`` — the executable that RAUC runs —
   and ``hooks=install-check`` to enable it (``filename`` alone only
   names the script; no hook runs).
5. Image sections are named ``image.<slot-class>`` — the slot class,
   with no slot index. NOT ``image.rootfs.0`` / ``image.rootfs.1``: in
   a manifest a suffix after the class names a board variant, not a
   slot.

Directive surface: ``[update]``, ``[bundle]``, ``[image.rootfs]``,
``[hooks]``, ``compatible``, ``version``, ``description``, ``format``,
``filename``, ``sha256``, ``size``, ``hooks``.

Do NOT reference the ``rauc`` CLI, and do NOT wrap content in YAML /
TOML / libconfig / JSON.

Output ONLY the complete manifest.raucm content.
