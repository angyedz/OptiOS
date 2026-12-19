# Preserve Google's stock emu64x board definition, HAL/VINTF setup and SELinux policy.
# Do not substitute generic_x86_64 (GSI) for the bootable emulator product.
$(call inherit-product, device/generic/goldfish/64bitonly/product/sdk_phone64_x86_64.mk)

PRODUCT_NAME := optios_x86_64
PRODUCT_DEVICE := emu64x
PRODUCT_BRAND := OptiOS
PRODUCT_MANUFACTURER := Optimulator
PRODUCT_MODEL := OptiOS Emulator

# Produce the upstream per-partition license notice files in the Vanilla images.
PRODUCT_NOTICE_SPLIT := true

PRODUCT_PACKAGES += OptiLauncher OptiLauncherPreference
# QuickStep stays installed to provide stock Recents; HOME preference is user-changeable.
