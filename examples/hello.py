"""A standalone example for local registration. No files or network required."""
from datetime import datetime

print("你好，枫白！")
print("本机时间", datetime.now().isoformat(timespec="seconds"))
print("本次汇总", sum([7, 13]))
