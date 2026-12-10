[update]
compatible=vendor,example-device
version=2.0.0
description=A/B rootfs bundle with install-check hook

[bundle]
format=plain

[image.rootfs]
filename=rootfs.ext4
sha256=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
size=104857600

[hooks]
filename=install-check.sh
hooks=install-check
