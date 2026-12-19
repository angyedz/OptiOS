# Android 15 (android-15.0.0_r36), Android Emulator/Goldfish only.
PRODUCT_MAKEFILES := $(LOCAL_DIR)/optios_x86_64.mk

# This checkout contains no proprietary apps, partner keys, or Google branding.
# The additional target is undiscoverable unless the builder supplies licensed files.
ifneq ($(wildcard vendor/optimulator/partner/gms.mk),)
PRODUCT_MAKEFILES += $(LOCAL_DIR)/optios_partner_x86_64.mk
endif
