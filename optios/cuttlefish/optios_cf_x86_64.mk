# Preserve the pinned Cuttlefish phone board, its kernel/bootloader, VirtIO and
# Android's stock vendor, graphics, VINTF, verified boot and SELinux configuration.
$(call inherit-product, device/google/cuttlefish/vsoc_x86_64_only/phone/aosp_cf.mk)

PRODUCT_NAME := optios_cf_x86_64
PRODUCT_DEVICE := vsoc_x86_64_only
PRODUCT_BRAND := OptiOS
PRODUCT_MANUFACTURER := Optimulator
PRODUCT_MODEL := OptiOS Cuttlefish

PRODUCT_NOTICE_SPLIT := true
PRODUCT_PACKAGES += OptiLauncher OptiLauncherPreference
