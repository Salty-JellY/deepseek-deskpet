# ESP-IDF v6.1.1 环境（dot-source 使用）
# 用法：. C:\Users\LENOVO\Desktop\deepseek-deskpet\tools\idf-env.ps1
$env:IDF_PATH           = 'C:\esp\v6.1.1\esp-idf'
$env:IDF_TOOLS_PATH     = 'C:\Espressif\tools'
$env:IDF_PYTHON_ENV_PATH = 'C:\Espressif\tools\python\v6.1.1\venv'
$env:ESP_IDF_VERSION    = '6.1'
$env:IDF_VERSION        = '6.1.1'
$env:ESP_ROM_ELF_DIR    = 'C:\Espressif\tools\esp-rom-elfs\20260528\'
$env:OPENOCD_SCRIPTS    = 'C:\Espressif\tools\openocd-esp32\v0.12.0-esp32-20260831\openocd-esp32\share\openocd\scripts'
$env:PYTHONUTF8         = '1'

$idfToolDirs = @(
  'C:\Espressif\tools\cmake\4.0.3\bin',
  'C:\Espressif\tools\ninja\1.12.1',
  'C:\Espressif\tools\xtensa-esp-elf\esp-15.2.0_20251204\xtensa-esp-elf\bin',
  'C:\Espressif\tools\xtensa-esp-elf-gdb\17.1_20260402\xtensa-esp-elf-gdb\bin',
  'C:\Espressif\tools\openocd-esp32\v0.12.0-esp32-20260831\openocd-esp32\bin',
  'C:\Espressif\tools\ccache\4.12.1\ccache-4.12.1-windows-x86_64',
  'C:\Espressif\tools\idf-exe\1.0.3'
)
$env:PATH = ($idfToolDirs -join ';') + ';' + $env:PATH

# 便捷入口
$script:IdfPy = 'C:\Espressif\tools\python\v6.1.1\venv\Scripts\python.exe'
function idf { & $script:IdfPy 'C:\esp\v6.1.1\esp-idf\tools\idf.py' @args }
function idf-buildpy { & $script:IdfPy @args }
