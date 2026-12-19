# Сборка прошивки OptiOS для Cuttlefish, без Android SDK Emulator

На **отдельном доверенном Linux x86-64 билдере** нужны согласованные исходники
Optimulator и полное чистое дерево Android 15 r36 с локальными тегами Repo, RAM
от 64 GB и свободный том вывода от 175 GB (от 400 GB до checkout). Никаких
скачиваний, установки пакетов или запуска VM в инструментах ниже нет. Это
отдельный debug-продукт без Google Play, не Goldfish, не OTA и не образ для
прошивки физического телефона. Не запускай сборку на игровой машине.

Можно перенести только исходники через новый приватный комплект (старый Goldfish builder.tar не подходит).
В корне Optimulator:

~~~sh
python3 -IB optios/release/cf_kit.py pack ./OptiOS-cuttlefish-builder.tar
python3 -IB optios/release/cf_kit.py verify ./OptiOS-cuttlefish-builder.tar --expect-sha256 "$DIGEST"
~~~

DIGEST — SHA-256 исходного архива из доверенного отдельного канала. Архив
содержит только явный перечень исходников, инструкций и тестов, не включает
AOSP, Android SDK, бинарники, ключи или готовую прошивку. На отдельном билдере
сначала сверить **сам архив** до выполнения содержащегося в нём кода:

~~~sh
set -eu
printf '%s  %s\n' "$DIGEST" 'OptiOS-cuttlefish-builder.tar' | sha256sum --check --strict
mkdir -m 700 optios-cf-import
tar --no-same-owner -C optios-cf-import -xf OptiOS-cuttlefish-builder.tar
cd optios-cf-import/OptiOS-cuttlefish-builder
python3 -IB optios/release/cf_kit.py check-tree --expect-sha256 "$DIGEST"
~~~

Из корня такого комплекта или полного синхронного Optimulator checkout:

~~~sh
AOSP=/build/android-15-r36
WORK=/build/work/optios-cf-001
python3 -IB optios/release/cf_builder.py stage "$AOSP"         # только проверка, без записи
python3 -IB optios/release/cf_builder.py stage "$AOSP" --apply
./optios/release/build-cf.sh "$AOSP" "$WORK"
~~~

В дереве AOSP создаются только две явно инвентаризованные папки продукта:
общая для OptiLauncher и отдельная для Cuttlefish. Уже существующий слой
принимается только при точном совпадении. Чужой/неполный слой не
перезаписывается. Особый режим проверки исходников допускает именно эту
дополнительную папку, не меняя правила старой Goldfish-сборки.
До и после компиляции сравниваются закреплённые версии всех проектов и SHA-256
обоих staged-слоёв. Используются новая рабочая папка, отдельные OUT_DIR/DIST_DIR,
lunch продукта **optios_cf_x86_64**, x86_64, vsoc_x86_64_only, userdebug и номер
сборки из SHA входов. При несовпадении эффективной конфигурации работа
останавливается. Детерминированный номер не доказывает побитно одинаковую
прошивку на двух машинах.

Из одного нового dist требуются три результата: собственный ZIP образов,
Cuttlefish host tar.gz и *target-files ZIP* с тем же номером. Возникла иная
структура/имя или отсутствует артефакт? Сохрани лог: не переименовывай чужие
бинарники. На **приватном доверенном билдере** seal проверяет состав образа,
читает Android product properties, fingerprint/номер, APK OptiLauncher через
собранный aapt2 и XML предпочтения HOME из target-files. Семь boot/vbmeta-файлов
из target-files побайтово сопоставляются с их копиями в транспортном образе.
Весь super.img из транспортного ZIP должен побайтово совпасть с результатом
цели `superimage_dist` в том же новом OUT_DIR. В r36 упаковщик ZIP и эта цель
строят super из одного target-files; обычный PRODUCT_OUT/super.img строится
из установленных development-образов и не служит эталоном. Подмена одного
super при правильных boot/vbmeta не принимается. Явно запрашиваются
`updatepackage`, `hosttar` и `superimage_dist`; при `droid dist` host-пакет
попадает в dist через `dist_files`. Правила закреплённого upstream:
[Makefile](https://android.googlesource.com/platform/build/+/d9611a86f6614b2d8b0367f81a825858dfd2207f/core/Makefile#7473),
[упаковщик образов](https://android.googlesource.com/platform/build/+/d9611a86f6614b2d8b0367f81a825858dfd2207f/tools/releasetools/img_from_target_files.py#189),
[hosttar](https://android.googlesource.com/device/google/cuttlefish/+/6b140b74d9ec0b55ce230ff11994c627768d7419/build/cvd-host-package.go#167).
Версию и байты всего host tar берём из того же нового dist, фиксируем полный хеш;
его ABI, зависимости и готовность к запуску это не проверяет.

Сохранить у билдера pre-build-source.json, target-files и private-build.log.
Передать два транспортных архива, receipt.json и builder-evidence.json из
**$WORK/out/dist**. SHA-256 обеих квитанций передать независимо из доверенного
журнала своего билдера. receipt.json соответствует формату
[проверки при импорте](../cuttlefish/README.md).
builder-evidence.json хранит точный ro.product.build.fingerprint, SHA
проверенного APK и хеши совпавших разделов. Это ограниченное доказательство
содержимого target-files; оно не является независимым разбором super.img,
проверкой подписи Android, доказательством загрузки или разрешением публикации.

Тесты на небольших **синтетических** архивах без запуска Android:

~~~sh
bash -n optios/release/build-cf.sh
python3 -B -m unittest discover -s optios/release -p 'test_cf_builder.py' -v
~~~

Реальная приёмка пока открыта: полная сборка на билдере, затем проверка
точного receipt, изолированная загрузка реальной пары через Cuttlefish/crosvm,
проверка идентичности/SELinux/системного лаунчера внутри именно этого гостя.
