# OptiOS

Исходники продукта AOSP для Android 15 r36 и Cuttlefish/crosvm/KVM. В репозитории нет готовой прошивки, Android SDK Emulator, Google Play Services, ключей или пользовательских данных.

- [Сборка OptiOS для Cuttlefish](optios/release/CUTTLEFISH.md)
- [Устройство стенда и офлайн-проверка комплекта](optios/cuttlefish/README.md)

GitHub Actions в этом публичном репозитории проверяет **исходники**, не собирает Android. Полная сборка требует отдельный доверенный Linux x86-64 билд-хост, 64 ГБ RAM и 400 ГБ диска до подготовки дерева AOSP. Не подключайте к публичному репозиторию домашний self-hosted runner; полноценную сборку запускайте на выделенной машине из проверенной ревизии или в отдельном доверенном контуре. Пакеты образа и Cuttlefish должны быть из одной сборки.

После подготовки дерева AOSP из корня репозитория:

```bash
python3 -IB optios/release/cf_builder.py stage "$AOSP" --apply
bash optios/release/build-cf.sh "$AOSP" "$WORK"
```

Без готовой пары артефактов и загрузочного теста образ не считается готовым.
