
import platform
import os
import psutil
import getpass

class SystemInfo:

    def get_os(self):
        return platform.system()

    def get_os_version(self):
        return platform.version()

    def get_machine(self):
        return platform.machine()

    def get_processor(self):
        return platform.processor()

    def get_username(self):
        return getpass.getuser()

    def get_cpu_usage(self):
        return psutil.cpu_percent(interval=1)

    def get_ram_total(self):
        return round(psutil.virtual_memory().total / (1024 ** 3), 2)

    def get_ram_available(self):
        return round(psutil.virtual_memory().available / (1024 ** 3), 2)

    def get_ram_usage(self):
        return psutil.virtual_memory().percent

    def get_disk_info(self):
        disks = []

        for partition in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(partition.mountpoint)

                disks.append(
                    f"Диск: {partition.device}\n"
                    f"Общий объём: {round(usage.total / (1024 ** 3), 2)} ГБ\n"
                    f"Занято: {round(usage.used / (1024 ** 3), 2)} ГБ\n"
                    f"Свободно: {round(usage.free / (1024 ** 3), 2)} ГБ\n"
                    f"Заполнение: {usage.percent}%"
                )

            except PermissionError:
                continue

        return "\n\n".join(disks) if disks else "Диски не обнаружены."
