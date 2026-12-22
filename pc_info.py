#!/usr/bin/env python3
"""Display basic information about this PC (Windows, macOS, Linux).

Usage: python pc_info.py
Needs Python 3 only; no extra packages. Nothing is saved or sent anywhere.
"""

import ctypes
import os
import platform
import shutil
import subprocess


def sysctl(name):
    """Read a macOS system value."""
    return subprocess.check_output(["sysctl", "-n", name], text=True).strip()


def os_name():
    if platform.system() == "Linux":
        try:
            return platform.freedesktop_os_release()["PRETTY_NAME"]
        except (AttributeError, KeyError, OSError):
            pass
    if platform.system() == "Darwin":
        return f"macOS {platform.mac_ver()[0]}"
    return f"{platform.system()} {platform.release()}"


def cpu_name():
    try:
        if platform.system() == "Windows":
            import winreg

            path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        if platform.system() == "Darwin":
            return sysctl("machdep.cpu.brand_string")
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return platform.processor() or "Unknown"


def total_ram():
    """Return installed memory in bytes, or None if it can't be read."""
    try:
        if platform.system() == "Windows":

            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return None
            return status.ullTotalPhys
        if platform.system() == "Darwin":
            return int(sysctl("hw.memsize"))
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def gb(size):
    return "Unknown" if size is None else f"{size / 1024**3:.1f} GB"


def main():
    # The drive holding the user's home folder (usually C: on Windows).
    disk = shutil.disk_usage(os.path.expanduser("~"))
    info = {
        "Computer name": platform.node(),
        "OS": os_name(),
        "OS version": platform.version(),
        "Architecture": platform.machine(),
        "CPU": cpu_name(),
        "Logical cores": os.cpu_count() or "Unknown",
        "RAM": gb(total_ram()),
        "Disk total": gb(disk.total),
        "Disk free": gb(disk.free),
        "Python": platform.python_version(),
    }
    print("PC Information")
    print("=" * 40)
    for label, value in info.items():
        print(f"{label:<15}: {value}")


if __name__ == "__main__":
    main()
