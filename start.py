"""一键启动：RBN 采集器 + PSKReporter MQTT 订阅器 + Web 服务。

用法：
    .venv\\Scripts\\python.exe start.py
Ctrl+C 停止全部进程。三个进程互相独立，单个崩溃不影响其他（详见 README 自启配置）。
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROCS = ["agentradio.rbn_collector", "agentradio.pskr_sub", "agentradio.server"]


def main() -> None:
    children = []
    print(f"[start] 启动 {len(PROCS)} 个进程 ...")
    for name in PROCS:
        p = subprocess.Popen(
            [sys.executable, "-m", name], cwd=ROOT,
            stdout=None, stderr=None,  # 各进程自行写 logs/ 与控制台
        )
        children.append((name, p))
        print(f"[start] {name} (pid {p.pid})")
    print("[start] 仪表盘: http://127.0.0.1:8000  (Ctrl+C 停止)")
    try:
        while True:
            time.sleep(1)
            for name, p in children:
                code = p.poll()
                if code is not None:
                    print(f"[start] !!! {name} 退出（code={code}），可单独重启: "
                          f"python -m {name}")
            children = [(n, p) for n, p in children if p.poll() is None]
            if not children:
                print("[start] 全部进程已退出")
                return
    except KeyboardInterrupt:
        print("\n[start] 停止全部进程 ...")
        for name, p in children:
            p.terminate()
        time.sleep(2)
        for name, p in children:
            if p.poll() is None:
                p.kill()
        print("[start] 已停止")


if __name__ == "__main__":
    main()
