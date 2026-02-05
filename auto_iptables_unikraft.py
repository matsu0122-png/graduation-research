#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
auto_iptables_unikraft.py

Unikraft アプリ全般向け: "ホスト側公開ポート" 基準で最小 Firewall を一時適用するツール。

設計（研究的に正しい定義）:
- アプリ内部（ゲスト/unikernel）の listen ポートはアプリごとに異なる & 定義がブレるので解析しない
- iptables / nmap が対象にするのは "ホスト側" の公開ポート
- よって FW で許可するのは kraft run の "-p HOST:GUEST" の HOST 側

挙動:
- iptables 適用前に nmap で「外部から到達可能な open TCP ポート」を取得し、それらは閉じない（SSH等を守る）
- さらに、今回起動する unikernel の公開ポート(-p の HOST)を抽出し、それも許可
- filter テーブルは flush のみ（-X しない）
- nat テーブルは一切触らない
- 終了時に iptables を完全復元

使い方例:
  sudo ./auto_iptables_unikraft.py --publish 8080:80 --run-args "-W"
  sudo ./auto_iptables_unikraft.py --run-args "-W -M 256M -p 8080:80"
  sudo ./auto_iptables_unikraft.py --target-ip 133.101.25.23 --nmap-mode top --publish 6379:6379
"""

import argparse
import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import List, Set, Union

IPTABLES_BACKUP = Path("/tmp/iptables.unikraft.bak")

# 「ネットワークを使う可能性が高い」ライブラリ群（任意）
# ※ネットワーク未使用ならFW制御をスキップしたい場合に使う
NETWORK_LIBS = {
    "LIBUKNETDEV",
    "LIBVIRTIO_NET",
    "LIBLWIP",
    "LIBPOSIX_SOCKET",
    "LIBPOSIX_UNIXSOCKET",
    "LIBUKSWRAND",      # 例: TLS周辺等で使われることも
}


def is_root() -> bool:
    return os.geteuid() == 0


def run(cmd: Union[str, List[str]]):
    print(f"[cmd] {cmd}")
    subprocess.run(cmd, shell=isinstance(cmd, str), check=True)


def run_capture(cmd: Union[str, List[str]], allow_fail: bool = False) -> str:
    print(f"[cmd] {cmd}")
    p = subprocess.run(
        cmd,
        shell=isinstance(cmd, str),
        check=not allow_fail,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    return p.stdout


def require_cmd(binary: str):
    out = run_capture(
        f"command -v {shlex.quote(binary)} >/dev/null 2>&1 && echo OK || echo NG",
        allow_fail=True,
    ).strip()
    if out != "OK":
        raise RuntimeError(f"必要コマンドが見つかりません: {binary}（インストールしてください）")


def show_running_services():
    out = run_capture("systemctl list-units --type=service --state=running --no-pager", allow_fail=True)
    print("== Running services (systemctl) ==")
    print(out)


def get_primary_ip() -> str:
    require_cmd("ip")
    out = run_capture("ip route get 1.1.1.1 | head -n1", allow_fail=True)
    m = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)", out)
    if not m:
        raise RuntimeError(f"送信元IPを取得できません: {out}")
    return m.group(1)


def get_open_ports_by_nmap(target_ip: str, nmap_mode: str) -> Set[int]:
    require_cmd("nmap")

    scan_part = "--top-ports 1000" if nmap_mode == "top" else "-p-"
    out = run_capture(f"nmap -Pn --open {scan_part} {target_ip} -oG -", allow_fail=True)

    ports: Set[int] = set()
    for line in out.splitlines():
        if "Ports:" not in line:
            continue
        for m in re.finditer(r"(\d+)/open/tcp", line):
            ports.add(int(m.group(1)))

    print(f"[+] keep OPEN ports (nmap {target_ip}): {sorted(ports)}")
    return ports


def detect_network_libs() -> Set[str]:
    """
    .unikraft 以下の Config.uk から "ネットワーク系らしき" ライブラリの使用有無を雑に検出
    - これが空なら「ネットワーク未使用」とみなしてFW制御をスキップするオプションに使える
    """
    detected = set()
    if not Path(".unikraft").exists():
        return detected
    for cfg in Path(".unikraft").rglob("Config.uk"):
        text = cfg.read_text(encoding="utf-8", errors="ignore")
        for lib in NETWORK_LIBS:
            if lib in text:
                detected.add(lib)
    return detected


def normalize_publish_list(publish: List[str]) -> List[str]:
    out: List[str] = []
    for spec in publish:
        if not re.match(r"^\d+\s*:\s*\d+$", spec):
            raise RuntimeError(f"--publish の形式が不正です（HOST:GUEST）: {spec}")
        out += ["-p", spec.replace(" ", "")]
    return out


def build_run_command(run_args: str, publish: List[str]) -> List[str]:
    """
    デフォルト: ["kraft", "run"]
    - --publish で -p HOST:GUEST を追加
    - --run-args で任意オプションを追加（-W, -M, -p など何でもOK）
    """
    cmd = ["kraft", "run"]
    if publish:
        cmd += normalize_publish_list(publish)
    if run_args:
        cmd += shlex.split(run_args)
    return cmd


def parse_published_host_ports(argv: List[str]) -> Set[int]:
    """
    argv 中の -p HOST:GUEST を抽出して HOST 側ポート集合を返す
    """
    ports: Set[int] = set()
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-p":
            if i + 1 >= len(argv):
                raise RuntimeError("'-p' の後ろに HOST:GUEST がありません")
            spec = argv[i + 1]
            i += 2
        elif a.startswith("-p") and a != "-p":
            spec = a[2:]
            i += 1
        else:
            i += 1
            continue

        m = re.match(r"^\s*(\d+)\s*:\s*(\d+)\s*$", spec)
        if not m:
            raise RuntimeError(f"-p の形式が不正です（HOST:GUEST）: {spec}")
        ports.add(int(m.group(1)))

    return ports


def iptables_backup():
    require_cmd("iptables-save")
    run(f"iptables-save > {IPTABLES_BACKUP}")


def iptables_restore():
    require_cmd("iptables-restore")
    run(f"iptables-restore < {IPTABLES_BACKUP}")


def iptables_apply(allow_in_ports: Set[int], allow_out_http: bool):
    """
    最小許可:
    - filter テーブル flush のみ（-Xしない）
    - default DROP
    - lo / established / docker0 を許可（BuildKit/Docker前提の環境を壊しにくくする）
    - outbound: DNS(53 udp/tcp) + HTTPS(443 tcp) (+必要ならHTTP 80)
    - inbound: allow_in_ports のみ許可
    """
    require_cmd("iptables")

    run("iptables -F")  # filter flush only

    run("iptables -P INPUT DROP")
    run("iptables -P OUTPUT DROP")
    run("iptables -P FORWARD DROP")

    run("iptables -A INPUT -i lo -j ACCEPT")
    run("iptables -A OUTPUT -o lo -j ACCEPT")

    # docker bridge を雑に許可（rootfs build などの副作用を減らす）
    run("iptables -A INPUT -i docker0 -j ACCEPT")
    run("iptables -A OUTPUT -o docker0 -j ACCEPT")
    run("iptables -A FORWARD -i docker0 -j ACCEPT")
    run("iptables -A FORWARD -o docker0 -j ACCEPT")

    run("iptables -A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT")
    run("iptables -A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT")
    run("iptables -A FORWARD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT")

    # outbound minimum
    run("iptables -A OUTPUT -p udp --dport 53 -j ACCEPT")
    run("iptables -A OUTPUT -p tcp --dport 53 -j ACCEPT")
    run("iptables -A OUTPUT -p tcp --dport 443 -j ACCEPT")
    if allow_out_http:
        run("iptables -A OUTPUT -p tcp --dport 80 -j ACCEPT")

    # inbound allow only host-published + already-open
    for p in sorted(allow_in_ports):
        run(f"iptables -A INPUT -p tcp --dport {p} -j ACCEPT")


def main():
    ap = argparse.ArgumentParser(description="Unikraft apps: minimal firewall by host published ports")
    ap.add_argument("--target-ip", default=None, help="nmap のターゲットIP（未指定なら自動判定）")
    ap.add_argument("--nmap-mode", choices=["all", "top"], default="all", help="nmap方式: all=-p- / top=--top-ports 1000")
    ap.add_argument("--run-args", default="", help='kraft run に付け足す引数（例: "-W -M 256M" や "-p 8080:80"）')
    ap.add_argument("--publish", action="append", default=[], help="公開ポート HOST:GUEST（複数可）例: --publish 8080:80")
    ap.add_argument("--skip-lib-check", action="store_true", help="ネットワークライブラリ検出を無視して常にFW制御する")
    ap.add_argument("--allow-out-http", action="store_true", help="OUT の 80/tcp (HTTP) を許可する（既定はHTTPSのみ）")
    args = ap.parse_args()

    if not is_root():
        raise RuntimeError("iptables操作には root 権限が必要です（sudoで実行）")

    print("== Unikraft Firewall (host published port based) ==")

    show_running_services()

    target_ip = args.target_ip or get_primary_ip()
    keep_ports = get_open_ports_by_nmap(target_ip, args.nmap_mode)

    # 安全策：SSH は必ず守る
    keep_ports.add(22)

    print("[*] building unikraft (first step)")
    run(["kraft", "build"])

    libs = detect_network_libs()
    print(f"[+] detected (maybe) network libs: {sorted(libs)}")

    if (not args.skip_lib_check) and (not libs):
        print("[*] ネットワーク未使用っぽい → iptables 制御をスキップ（--skip-lib-check で強制可能）")
        return

    run_cmd = build_run_command(args.run_args, args.publish)
    print(f"[+] run cmd: {' '.join(shlex.quote(x) for x in run_cmd)}")

    published_host_ports = parse_published_host_ports(run_cmd)
    if not published_host_ports:
        raise RuntimeError(
            "公開ポート(-p HOST:GUEST)が見つかりません。\n"
            "例: --publish 8080:80\n"
            "または: --run-args \"-p 8080:80\""
        )

    print(f"[+] published host ports: {sorted(published_host_ports)}")

    allow_ports = keep_ports | published_host_ports
    print(f"[+] allow inbound ports total: {sorted(allow_ports)}")

    try:
        print("[*] backing up iptables")
        iptables_backup()

        print("[*] applying firewall rules")
        iptables_apply(allow_ports, allow_out_http=args.allow_out_http)

        print("[*] running unikraft")
        run(run_cmd)

    finally:
        print("[*] restoring iptables")
        iptables_restore()


if __name__ == "__main__":
    main()

