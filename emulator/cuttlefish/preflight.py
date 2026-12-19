"""Read-only admission of paired x86_64 Cuttlefish R36 artifacts."""
import argparse
from contextlib import contextmanager
import fcntl
import gzip
import grp
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import tarfile
import zipfile
import zlib

GIB = 1024**3
CHUNK = 1024**2
PRODUCT = "optios_cf_x86_64"
AOSP_PRODUCTS = {"aosp_cf_x86_64_phone", "aosp_cf_x86_64_only_phone"}
TAG = "android-15.0.0_r36"
CVD_REV = "6b140b74d9ec0b55ce230ff11994c627768d7419"
KVM_GET_API_VERSION = 0xAE00
DIGEST = re.compile(r"[0-9a-f]{64}")
BUILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}")
REQUIRED = {
    "android-info.txt", "boot.img", "bootloader", "init_boot.img", "super.img",
    "userdata.img", "vbmeta.img", "vbmeta_system_dlkm.img", "vbmeta_system.img",
    "vbmeta_vendor_dlkm.img", "vendor_boot.img",
}
GOLDFISH = {"system-qemu.img", "vendor-qemu.img", "ramdisk-qemu.img", "kernel-ranchu"}


class Refused(ValueError):
    """Invalid or incompatible candidate; no execution takes place."""


def matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def fields(obj, *keys):
    if not isinstance(obj, dict) or set(obj) != set(keys):
        raise Refused("Неверные поля в описании комплекта Cuttlefish.")
    return obj


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise Refused("Повтор поля в описании комплекта Cuttlefish.")
        result[key] = value
    return result


@contextmanager
def regular(directory, name, maximum):
    if not matches(FILE, name):
        raise Refused("Допустимо только простое имя файла внутри каталога комплекта.")
    fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= maximum:
            raise Refused(f"{name}: ожидается обычный непустой файл допустимого размера.")
        yield file, info.st_size
        after = os.fstat(fd)
        if (info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
                after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise Refused(f"{name}: файл изменился во время проверки.")
        if os.stat(name, dir_fd=directory, follow_symlinks=False) != after:
            raise Refused(f"{name}: путь изменился во время проверки.")


class BoundedZipReader:
    """Cap ZIP central-directory reads before zipfile allocates memory."""
    def __init__(self, file, size):
        self.file, self.size = file, size
        self.seek, self.tell, self.seekable = file.seek, file.tell, file.seekable

    def read(self, n=-1):
        if (self.size - self.tell() if n < 0 else n) > CHUNK:
            raise Refused("ZIP: таблица файлов превышает лимит.")
        return self.file.read(n)


def scan_images(file, size):
    with zipfile.ZipFile(BoundedZipReader(file, size)) as archive:
        members = archive.infolist()
        if len(members) > 256:
            raise Refused("ZIP: неожиданно много файлов в пакете разделов.")
        files = set()
        total = 0
        for member in members:
            name = member.filename
            mode = (member.external_attr >> 16)
            if (not matches(FILE, name) or member.orig_filename != name or name in files
                    or stat.S_IFMT(mode) not in (0, stat.S_IFREG) or member.flag_bits & 1
                    or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or not 0 < member.file_size <= 64 * GIB):
                raise Refused("ZIP: повтор, вложенный путь, ссылка, шифрование или неподходящий файл.")
            files.add(name)
            total += member.file_size
        if files & GOLDFISH:
            raise Refused("Goldfish/ranchu предназначен для Android SDK Emulator, не для Cuttlefish.")
        if total > 64 * GIB:
            raise Refused("ZIP: суммарный размер разделов превышает лимит этой проверки.")
        missing = REQUIRED - files
        if missing:
            raise Refused("В образе Cuttlefish R36 отсутствуют: " + ", ".join(sorted(missing)))
        if archive.getinfo("android-info.txt").file_size > 32768:
            raise Refused("android-info.txt превышает лимит.")
        config = archive.read("android-info.txt").decode("utf-8").splitlines()
        if [line for line in config if line.startswith("config=")] != ["config=phone"]:
            raise Refused("Ожидается исходная конфигурация телефона Cuttlefish R36.")
        return {"layout": "cuttlefish-r36-phone", "members": len(files), "zip_total_bytes": total,
                "gfxstream_advertised_by_image": "gfxstream=supported" in config}


def check_host_header(file):
    # A tag/hash pin covers the full file. This only checks the format, not ABI,
    # dependencies, the list of executables, or suitability for extraction.
    with gzip.GzipFile(fileobj=file) as stream:
        tarfile.TarInfo.frombuf(stream.read(512), encoding="utf-8", errors="strict")


def artifact(directory, item, expected, limit, images=False):
    fields(item, "name", "bytes", "sha256")
    if item["name"] != expected or type(item["bytes"]) is not int or not matches(DIGEST, item["sha256"]):
        raise Refused("Имя или метаданные артефакта не совпадают с заявленной сборкой.")
    with regular(directory, expected, limit) as (file, size):
        if size != item["bytes"]:
            raise Refused(f"{expected}: размер не совпадает с квитанцией сборки.")
        digest = hashlib.sha256()
        left = size
        while left:
            chunk = file.read(min(CHUNK, left))
            if not chunk:
                raise Refused(f"{expected}: файл укорочен во время проверки.")
            digest.update(chunk)
            left -= len(chunk)
        if digest.hexdigest() != item["sha256"]:
            raise Refused(f"{expected}: SHA-256 не совпадает с квитанцией сборки.")
        file.seek(0)
        if images:
            return scan_images(file, size)
        check_host_header(file)
        return None


def candidate(path, expected, stock):
    if not matches(DIGEST, expected):
        raise Refused("Нужен SHA-256 квитанции, полученный отдельно из доверенного источника.")
    path = path.expanduser().absolute()
    if not path.parent.is_dir() or path.parent.resolve() != path.parent:
        raise Refused("Каталог комплекта должен существовать и не содержать ссылок или «..».")
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        with regular(directory, path.name, 32768) as (file, _):
            raw = file.read(32769)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise Refused("Имя или SHA-256 квитанции не соответствует доверенному источнику.")
            data = json.loads(raw, object_pairs_hook=unique_object)
        fields(data, "schema", "product", "tag", "cuttlefish_commit", "abi", "variant",
               "provenance", "image_zip", "host_tar")
        product = data["product"]
        if product in ("optios_x86_64", "optios_partner_x86_64", "emu64x"):
            raise Refused("Goldfish/ranchu несовместим с Cuttlefish; нужен новый optios_cf_x86_64.")
        if (not isinstance(product, str) or product not in (AOSP_PRODUCTS if stock else {PRODUCT})
                or type(data["schema"]) is not int or data["schema"] != 1
                or data["tag"] != TAG or data["cuttlefish_commit"] != CVD_REV
                or data["abi"] != "x86_64" or data["variant"] != "userdebug"):
            raise Refused("Ожидается закреплённый Cuttlefish R36 x86_64 userdebug нужного продукта.")
        provenance = fields(data["provenance"], "origin", "build_id", "input_manifest_sha256")
        build_id = provenance["build_id"]
        if not matches(BUILD_ID, build_id):
            raise Refused("Неверный ID сборки.")
        expected_origin = "aosp_ci" if stock else "optios_builder"
        if provenance["origin"] != expected_origin or not matches(DIGEST, provenance["input_manifest_sha256"]):
            raise Refused("Нужна запись источника и закреплённый SHA-256 manifest исходников.")
        # One pinned producer receipt for both artifacts; filename alone has no authority.
        image = artifact(directory, data["image_zip"], f"{product}-img-{build_id}.zip", 32 * GIB,
                         images=True)
        artifact(directory, data["host_tar"], "cvd-host_package.tar.gz", 8 * GIB)
        return dict(image, product=product, build_id=build_id, origin=expected_origin,
                    artifact_hashes_match=True, receipt_sha256=expected)
    finally:
        os.close(directory)


def kvm_info():
    try:
        fd = os.open("/dev/kvm", os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            if not stat.S_ISCHR(os.fstat(fd).st_mode):
                raise OSError("Ожидалось символьное устройство /dev/kvm.")
            version = fcntl.ioctl(fd, KVM_GET_API_VERSION)
            return {"api_version": version, "available": version == 12}
        finally:
            os.close(fd)
    except OSError as exc:
        return {"available": False, "error": str(exc)}


def host_info(workspace):
    native = platform.system() == "Linux" and platform.machine().lower() in {"x86_64", "amd64"}
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, content = line.partition(":")
        if key in ("MemTotal", "MemAvailable"):
            memory[key] = int(content.split()[0]) * 1024
    groups = {g.gr_name for g in grp.getgrall() if g.gr_gid in set(os.getgroups()) | {os.getegid()}}
    return {"architecture": platform.machine(), "linux_x86_64": native,
            "kvm": kvm_info() if native else {"available": False},
            "total_ram_bytes": memory.get("MemTotal", 0), "available_ram_bytes": memory.get("MemAvailable", 0),
            "workspace_free_bytes": shutil.disk_usage(workspace).free,
            "cvdnetwork_group": "cvdnetwork" in groups, "render_group": "render" in groups,
            "cvd_on_path": bool(shutil.which("cvd"))}


def main(argv=None):
    cli = argparse.ArgumentParser(description="Офлайн-проверка Cuttlefish R36. Не устанавливает и не запускает Android.")
    cli.add_argument("--workspace", type=Path, default=Path.cwd(), help="Существующий каталог/том будущего теста.")
    cli.add_argument("--receipt", type=Path, help="Доверенная квитанция парных ZIP + tar.gz.")
    cli.add_argument("--receipt-sha256", help="SHA-256 квитанции из отдельного доверенного источника.")
    cli.add_argument("--stock-aosp", action="store_true", help="Тестовый AOSP, не OptiOS; по умолчанию нужен OptiOS.")
    args = cli.parse_args(argv)
    errors, warnings = [], []
    report = {"backend": "cuttlefish", "requested": "stock-aosp" if args.stock_aosp else PRODUCT,
              "preflight_ok": False, "guest_started": False, "boot_verified": False,
              "host_runtime_setup_verified": False, "candidate": None, "host": None}
    try:
        if not args.workspace.is_dir():
            raise Refused("Укажи существующий каталог под тестовый стенд.")
        report["host"] = host_info(args.workspace)
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
    try:
        if args.receipt is None:
            raise Refused("Нет квитанции сборки и пары образов для выбранного продукта Cuttlefish.")
        report["candidate"] = candidate(args.receipt, args.receipt_sha256, args.stock_aosp)
    except (OSError, ValueError, TypeError, RecursionError, EOFError, tarfile.TarError,
            zipfile.BadZipFile, zlib.error, NotImplementedError) as exc:
        errors.append(str(exc))
    if report["host"]:
        h = report["host"]
        if not h["linux_x86_64"] or not h["kvm"]["available"]:
            errors.append("Требуется Linux x86_64 и доступ к KVM API 12.")
        min_ram = 6 * GIB
        min_disk = max(20 * GIB, ((report["candidate"] or {}).get("zip_total_bytes", 0) + 8 * GIB))
        h.update(policy_min_available_ram_bytes=min_ram, policy_min_workspace_free_bytes=min_disk)
        if h["available_ram_bytes"] < min_ram:
            errors.append("Для тестового стенда мало свободной RAM (порог проверки: 6 ГиБ).")
        if h["workspace_free_bytes"] < min_disk:
            errors.append("Недостаточно места для рабочего каталога Cuttlefish.")
        if not h["cvdnetwork_group"] or not h["render_group"]:
            warnings.append("На текущем пользователе не видны группы cvdnetwork/render; настройку хоста проверяй отдельно.")
    report.update(preflight_ok=not errors, blockers=errors, warnings=warnings)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
