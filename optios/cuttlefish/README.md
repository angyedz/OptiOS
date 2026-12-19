# OptiOS без Android SDK Emulator: стенд Cuttlefish

**Состояние:** отдельно зарегистрирован исходный продукт `optios_cf_x86_64`.
Сборка прошивки, установка самого Cuttlefish на хост, загрузка Android и работа
GPU **не подтверждены**. Обычный OptiLauncher APK не заменяет образ OptiOS.
Старый `optios_x86_64` остаётся Goldfish (`emu64x`, ranchu); его ядро, ramdisk
и диски нельзя просто передать Cuttlefish или стандартному QEMU.

## Как это должно работать

Cuttlefish использует VM-движок отдельно от Android SDK Emulator.
Первый целевой стенд: **Cuttlefish + crosvm/KVM**; использовать локальный QEMU
вместо crosvm автоматически не будем. У Cuttlefish есть свой
[слой управления crosvm/QEMU](https://android.googlesource.com/device/google/cuttlefish/+/6b140b74d9ec0b55ce230ff11994c627768d7419/host/libs/vm_manager/):
это не совместимость образов и не обещание, что конкретный хост уже поддержан.

Источник платформы: Android 15/API 35, тег `android-15.0.0_r36`, Cuttlefish
[`6b140b74d9ec0b55ce230ff11994c627768d7419`](https://android.googlesource.com/device/google/cuttlefish/+/refs/tags/android-15.0.0_r36).
Наш продукт наследует [x86_64-only телефон](https://android.googlesource.com/device/google/cuttlefish/+/refs/tags/android-15.0.0_r36/vsoc_x86_64_only/phone/aosp_cf.mk)
и добавляет тот же OptiLauncher; не подменяет Android Settings, платформенное
хранилище, загрузчик, AVB или SELinux. В upstream [BoardConfig](https://android.googlesource.com/device/google/cuttlefish/+/refs/tags/android-15.0.0_r36/shared/BoardConfig.mk)
у этой платы GKI 6.6 по умолчанию, VirtIO GPU/input/vsock, boot header v4,
DTB, штатные разделы `boot`, `vendor_boot`, `init_boot`, `super` и vbmeta.
Не смешивать их с Goldfish, чужими ядрами или другим билдом.

Первую загрузку следует разделить с тестом ускорения: сначала стабильный boot
в поддерживаемом режиме, затем [Gfxstream](https://source.android.com/docs/devices/cuttlefish/gpu)
на реально рабочем EGL/GLES/Vulkan драйвере хоста. Наличие NVIDIA, строки
`gfxstream=supported` или успешного запуска crosvm не доказывает аппаратный
рендеринг в Android, частоту кадров, стабильность игры или ARM-совместимость.
GMS / Play Store в этом Vanilla-продукте нет.

## Собрать на подготовленном Linux-билдере

Основной путь для нового комплекта: [единая сборка и выпуск проверяемой пары OptiOS + Cuttlefish](../release/CUTTLEFISH.md). Он также проверяет staged-слои, конфигурацию lunch, target-files и выдаёт готовую квитанцию. Ниже оставлено ручное описание архитектуры и ожидаемых артефактов.

Нужны доверенное полное дерево указанного тега и рабочие зависимости AOSP.
Условия [AOSP](https://source.android.com/docs/setup/start/requirements) для
полной сборки: x86-64 Linux, 64 GB RAM и 400 GB свободного места для исходников
и вывода. Это не требования для запуска готовой VM. Тег r36 здесь для
воспроизводимого прототипа, не для актуального релиза безопасности.

Пример из корня Optimulator. Пути ниже задаёт оператор; каталоги для staging
и `OUT_DIR` должны быть новыми. Не использовать рабочий выпуск Goldfish:

```bash
set -e
AOSP=/build/android-15-r36-cuttlefish
AOSP_OUT=/build/optios-cf-r36-001
test "$(git -C "$AOSP/device/google/cuttlefish" rev-parse HEAD)" = \
  6b140b74d9ec0b55ce230ff11994c627768d7419
test ! -e "$AOSP_OUT"
test ! -L "$AOSP_OUT"
./optios/tools/stage-aosp "$AOSP"
./optios/tools/stage-aosp "$AOSP" --apply
CF="$AOSP/device/optimulator/optios_cf"
mkdir "$CF"
cp -- optios/cuttlefish/optios_cf_x86_64.mk "$CF/"
cp -- optios/cuttlefish/AndroidProducts.mk "$CF/"
cd "$AOSP"
export OUT_DIR="$AOSP_OUT"
source build/envsetup.sh
lunch optios_cf_x86_64-trunk_staging-userdebug
test "$(get_build_var TARGET_PRODUCT)" = optios_cf_x86_64
test "$(get_build_var TARGET_DEVICE)" = vsoc_x86_64_only
m -j8 droid dist
```

Эта команда **ещё не проверена полной сборкой**. Проверяй фактический вывод:
образ `optios_cf_x86_64-img-<build_id>.zip` и из **той же сборки**
`cvd-host_package.tar.gz` (upstream [правило hosttar/dist](https://android.googlesource.com/device/google/cuttlefish/+/refs/tags/android-15.0.0_r36/build/cvd-host-package.go)
и [руководство](https://source.android.com/docs/devices/cuttlefish/get-started)).
Если артефакта нет, не переименовывай чужой SDK образ или архив другого билда:
сохрани лог и исправь выход AOSP до boot-теста.

## Проверить пару без установки, запуска и сети

```bash
python3 -B -m emulator.cuttlefish.preflight
python3 -B -m emulator.cuttlefish.preflight \
  --workspace /путь/к/стенду \
  --receipt /путь/к/комплекту/receipt.json \
  --receipt-sha256 ДОВЕРЕННЫЙ_SHA256_КВИТАНЦИИ
```

Первый вызов без комплекта проверит хост и вернёт 2 с причиной отказа.
Второй сравнивает пару с одной квитанцией билдера. Пример её формата:

```json
{
  "schema": 1,
  "product": "optios_cf_x86_64",
  "tag": "android-15.0.0_r36",
  "cuttlefish_commit": "6b140b74d9ec0b55ce230ff11994c627768d7419",
  "abi": "x86_64",
  "variant": "userdebug",
  "provenance": {
    "origin": "optios_builder",
    "build_id": "123456",
    "input_manifest_sha256": "<SHA-256 закреплённого repo manifest -r>"
  },
  "image_zip": {
    "name": "optios_cf_x86_64-img-123456.zip",
    "bytes": 123,
    "sha256": "<SHA-256 образа>"
  },
  "host_tar": {
    "name": "cvd-host_package.tar.gz",
    "bytes": 123,
    "sha256": "<SHA-256 host package>"
  }
}
```

Все шаблонные значения заменяются фактическими. На билдере сохрани отдельно
неизменяемый `repo manifest -r`, точную ревизию/хеш staged OptiOS, лог и
квитанцию для **одного** `OUT_DIR`. Получай SHA-256 самой квитанции отдельно от
архивов, например из известного журнала своей сборочной системы. Вычисление
хешей скачанного чужого комплекта на месте не превращает его в доверенный.
Для отдельной диагностики движка предусмотрен `--stock-aosp` с продуктом
`aosp_cf_x86_64_phone` или `aosp_cf_x86_64_only_phone` **этого же тега** и
`origin: aosp_ci`. Такой результат никогда не считается загрузкой OptiOS.

Проверка валидирует размеры/хеши, безопасный каталог, R36-список разделов,
`android-info.txt`, сигнатуру формата tar.gz, доступность KVM через
`KVM_GET_API_VERSION`, доступную память и свободное место.
6 ГиБ доступной RAM и от 20 ГиБ места для пилотной VM здесь наши консервативные
пороги, не гарантия достаточности. ZIP читается ограниченно; host tar не
распаковывается и его ABI/исполняемость не проверяются. Никаких команд из
архивов не выполняется. Доверенная квитанция удостоверяет ожидаемые байты
двух файлов, но не независимую подлинность релиза. `preflight_ok` не значит
`host_runtime_setup_verified`, тем более не `boot_verified`.

## Следующая реальная граница

Когда есть два согласованных артефакта и настроенный отдельно стенд
Cuttlefish, использовать отдельную пустую папку, пользователя/VM-хост и
выделенные instance ID/сетевые порты; не запускать поверх opti-play или
активного QEMU. Официальный [первый запуск](https://source.android.com/docs/devices/cuttlefish/get-started)
для подготовленного хоста выполняется из отдельной папки распакованного
комплекта (`HOME=$PWD ./bin/launch_cvd --daemon`; сетевую доступность и WebRTC
проверить до запуска по `--help` для комплекта и правилам стенда).
Проверить отдельный serial, `sys.boot_completed=1`,
`ro.product.name=optios_cf_x86_64`, `ro.product.device=vsoc_x86_64_only`,
ABI, `getenforce` и OptiLauncher из `/product/app` как сменяемый HOME.
Только после этого добавлять в менеджер отдельный backend с изолированным
жизненным циклом. Не использовать глобальный `adb -e`, последний выбранный
serial или чужую CVM сессию для проверки.
