# Private licensed input is deliberately required; never inherit-product-if-exists here.
$(call inherit-product, device/optimulator/optios/optios_x86_64.mk)
$(call inherit-product, vendor/optimulator/partner/gms.mk)

PRODUCT_NAME := optios_partner_x86_64
PRODUCT_DEVICE := emu64x
PRODUCT_BRAND := OptiOS
PRODUCT_MANUFACTURER := Optimulator
PRODUCT_MODEL := OptiOS Partner Emulator
