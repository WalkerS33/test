#!/usr/bin/env python3
"""Display basic information about this PC (Windows, macOS, Linux).

Usage: python pc_info.py
Needs Python 3 only; no extra packages. Nothing is saved or sent anywhere.
Never reads passwords, password hashes, Wi-Fi keys or saved network profiles.
"""

import ctypes
import json
import os
import platform
import re
import shutil
import subprocess


NO_GPU = "None found"
NO_NETWORK = "No active adapters found"
if platform.system() == "Linux":
    if not shutil.which("lspci"):
        NO_GPU = "Unknown (install pciutils to detect)"
    if not shutil.which("ip"):
        NO_NETWORK = "Unknown (install iproute2 to detect)"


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


def run(*command):
    """Return a command's output, or "" if it is missing or fails."""
    try:
        return subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def run_json(*command):
    try:
        return json.loads(run(*command))
    except ValueError:
        return None


def powershell(query):
    """Run a Windows query and return its results as a list of dicts."""
    script = (
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        f"ConvertTo-Json -Depth 3 -InputObject @({query})"
    )
    return run_json("powershell", "-NoProfile", "-Command", script) or []


def gpu_names():
    if platform.system() == "Windows":
        rows = powershell("Get-CimInstance Win32_VideoController | Select-Object Name")
        return [row["Name"] for row in rows if row.get("Name")]
    if platform.system() == "Darwin":
        data = run_json("system_profiler", "SPDisplaysDataType", "-json") or {}
        gpus = data.get("SPDisplaysDataType", [])
        return [gpu.get("sppci_model") or gpu.get("_name", "Unknown") for gpu in gpus]
    pattern = r"(?:VGA compatible|3D|Display) controller: (.+)"
    return re.findall(pattern, run("lspci"))


def adapter(name, mac, addresses, gateways=(), dns=()):
    return {
        "name": name,
        "MAC address": [mac] if mac else [],
        "IP address": list(addresses or []),
        "Gateway": list(gateways or []),
        "DNS": list(dns or []),
    }


def windows_adapters():
    rows = powershell(
        "Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=TRUE' | "
        "Select-Object Description, MACAddress, IPAddress, DefaultIPGateway, "
        "DNSServerSearchOrder"
    )
    return [
        adapter(
            row["Description"],
            row["MACAddress"],
            row["IPAddress"],
            row["DefaultIPGateway"],
            row["DNSServerSearchOrder"],
        )
        for row in rows
    ]


def mac_adapters():
    route = run("route", "-n", "get", "default")
    default = re.search(r"interface: (\S+)", route)
    gateway = re.findall(r"gateway: (\S+)", route)
    dns = re.findall(r"nameserver\[\d+\] : (\S+)", run("scutil", "--dns"))
    dns = list(dict.fromkeys(dns))  # remove duplicates, keep order
    result = []
    for block in re.split(r"\n(?=\S)", run("ifconfig")):
        name = block.split(":", 1)[0]
        addresses = re.findall(r"^\s+inet6? ([^\s%]+)", block, re.M)
        if name.startswith("lo") or not addresses:
            continue
        mac = re.search(r"^\s+ether (\S+)", block, re.M)
        is_default = default and default.group(1) == name
        result.append(
            adapter(
                name,
                mac and mac.group(1),
                addresses,
                gateway if is_default else (),
                dns if is_default else (),
            )
        )
    return result


def linux_adapters():
    routes = run_json("ip", "-j", "route", "show", "default") or []
    routes += run_json("ip", "-j", "-6", "route", "show", "default") or []
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            dns = re.findall(r"^nameserver\s+(\S+)", f.read(), re.M)
    except OSError:
        dns = []
    result = []
    for link in run_json("ip", "-j", "addr") or []:
        addresses = [a["local"] for a in link.get("addr_info", []) if "local" in a]
        if link.get("link_type") == "loopback" or not addresses:
            continue
        gateways = [
            r["gateway"]
            for r in routes
            if r.get("dev") == link["ifname"] and "gateway" in r
        ]
        result.append(
            adapter(
                link["ifname"],
                link.get("address"),
                addresses,
                gateways,
                dns if gateways else (),
            )
        )
    return result


def network_adapters():
    """List adapters that currently have an IP address."""
    if platform.system() == "Windows":
        return windows_adapters()
    if platform.system() == "Darwin":
        return mac_adapters()
    return linux_adapters()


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
        "GPU": ", ".join(gpu_names()) or NO_GPU,
        "Disk total": gb(disk.total),
        "Disk free": gb(disk.free),
        "Python": platform.python_version(),
    }
    print("PC Information")
    print("=" * 40)
    for label, value in info.items():
        print(f"{label:<15}: {value}")

    print("\nNetwork")
    print("=" * 40)
    adapters = network_adapters()
    if not adapters:
        print(NO_NETWORK)
    for item in adapters:
        print(item.pop("name"))
        for label, values in item.items():
            if values:
                print(f"  {label:<13}: {', '.join(values)}")


if __name__ == "__main__":
    main()
