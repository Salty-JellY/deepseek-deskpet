"""Run production config, shared URL parser and fake persistent settings."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from native_backend import ROOT, FIXTURE, backend_inputs

DEFAULT = "http://192.168.6.191:8000/xiaozhi/ota/"
LEGACY = "https://api.tenclass.net/xiaozhi/ota/"
SUFFIX = "/api/v1/device/ctrl?device_id=00:11:22:33:44:55"


class BackendConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = shutil.which("g++")
        if not compiler:
            raise unittest.SkipTest("native g++ required")
        cls.temp = tempfile.TemporaryDirectory(prefix="deskpet-config-")
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        (directory / "esp_log.h").write_text(
            "#define ESP_LOGI(tag, ...) ((void)(tag))\n"
            "#define ESP_LOGW(tag, ...) ((void)(tag))\n"
            "#define ESP_LOGE(tag, ...) ((void)(tag))\n", encoding="utf-8")
        (directory / "sdkconfig.h").write_text(
            '#define CONFIG_OTA_URL "https://api.tenclass.net/xiaozhi/ota/"\n', encoding="utf-8")
        inputs = backend_inputs(directory)
        cls.binaries = {}
        for mode, flags in (("self", []), ("official", ["-DDESKPET_USE_OFFICIAL=1"]),
                            ("bad_default", ['-DDESKPET_BACKEND_HOST="bad host"'])):
            binary = directory / (mode + ".exe")
            result = subprocess.run(
                [compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", *flags,
                 "-I", str(directory), "-I", str(ROOT / "main/app"),
                 str(FIXTURE / "config_cases.cc"), *inputs, "-o", str(binary)],
                capture_output=True, text=True, encoding="utf-8", timeout=90)
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            cls.binaries[mode] = binary

    def check(self, saved, url, control, *, mode="self", writes=0, stored=None, reload=False):
        result = subprocess.run(
            [str(self.binaries[mode]), saved, url, control, saved if stored is None else stored,
             str(writes), "1" if reload else "0"], capture_output=True, text=True,
            encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_saved_origins_and_restart_apply(self):
        cases = [
            ("http://192.168.6.99:9000/xiaozhi/ota/", "ws://192.168.6.99:9000"),
            ("https://deskpet.example/xiaozhi/ota/", "wss://deskpet.example"),
            ("HTTPS://DeskPet.local:9443/xiaozhi/ota/", "wss://DeskPet.local:9443"),
            ("http://[2001:db8::1]:8000/xiaozhi/ota/", "ws://[2001:db8::1]:8000"),
            ("http://localhost:1/xiaozhi/ota/", "ws://localhost:1"),
            ("https://deskpet.example:65535/xiaozhi/ota/", "wss://deskpet.example:65535"),
        ]
        for url, origin in cases:
            with self.subTest(url=url):
                self.check(url, url, origin + SUFFIX, reload=True)

    def test_first_boot_and_exact_legacy_migration(self):
        for saved in ("", LEGACY):
            with self.subTest(saved=saved):
                self.check(saved, DEFAULT, "ws://192.168.6.191:8000" + SUFFIX,
                           writes=1, stored=DEFAULT)
        for host in ("my-tenclass.example", "api.tenclass.net.example", "api.tenclass.net:8443"):
            url = "https://" + host + "/xiaozhi/ota/"
            self.check(url, url, "wss://" + host + SUFFIX)

    def test_invalid_urls_keep_nvs_and_never_fall_back(self):
        invalid = [
            "http://host", "http://host/xiaozhi/ota", "http://host/other/", "ws://host/xiaozhi/ota/",
            "ftp://host/xiaozhi/ota/", "//host/xiaozhi/ota/", "http:///xiaozhi/ota/",
            "http://user:password@host/xiaozhi/ota/", "http://host/xiaozhi/ota/?x=1",
            "http://host/xiaozhi/ota/?", "http://host/xiaozhi/ota/#", "http://host/xiaozhi/ota/#f",
            "http://host:0/xiaozhi/ota/", "http://host:65536/xiaozhi/ota/",
            "http://host:abc/xiaozhi/ota/", "http://host\\evil/xiaozhi/ota/",
            "http://bad host/xiaozhi/ota/", "http://host\n/xiaozhi/ota/", "http://主机/xiaozhi/ota/",
            "http://host/xiaozhi/%6fta/", "http://host/xiaozhi/ota/%", "http://host/xiaozhi/ota//",
        ]
        for url in invalid:
            with self.subTest(url=url):
                self.check(url, url, "")

    def test_maximum_url_is_not_truncated(self):
        host = ".".join(["a" * 63] * 3 + ["b" * 42])
        url = "https://" + host + "/xiaozhi/ota/"
        self.assertEqual(len(url), 255)
        self.check(url, url, "wss://" + host + SUFFIX)
        too_long = "https://z" + host + "/xiaozhi/ota/"
        self.check(too_long, "", "")

    def test_invalid_build_default_does_not_overwrite_nvs(self):
        for saved in ("", LEGACY):
            self.check(saved, "", "", mode="bad_default")

    def test_official_debug_disables_self_control(self):
        self.check("", LEGACY, "", mode="official")
        url = "https://custom.example/xiaozhi/ota/"
        self.check(url, url, "", mode="official")
