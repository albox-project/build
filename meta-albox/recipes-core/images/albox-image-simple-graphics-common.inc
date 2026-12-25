IMAGE_INSTALL:append = " libgbm libegl-mesa libgles2-mesa mesa-megadriver libgcc ttf-dejavu-sans libinput libinput-bin libxkbcommon xkeyboard-config"
ALBOX_SGC_PACKAGES = "simple-graphics-controller albox-launcher-sgc flutter-engine flutter-drm-sgc-backend albox-install ir-keytable"
IMAGE_INSTALL:append = "${@' ${ALBOX_SGC_PACKAGES}' if d.getVar('ALBOX_SGC_SUPPORTED') == '1' else ''}"
