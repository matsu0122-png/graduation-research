#!/usr/bin/env python3
import os
import re
from graphviz import Digraph

BASE = ".unikraft"
BUILD_DIR = os.path.join(BASE, "build")


# -------------------------------------------------------------
# 1. .unikraft/ 以下を探索し、Config.uk を収集
# -------------------------------------------------------------
def build_config_map():
    config_map_short = {}
    config_map_full = {}
    symbol_map = {}

    for root, dirs, files in os.walk(BASE):
        if "Config.uk" not in files:
            continue

        full = os.path.join(root, "Config.uk")

        # dir 名（末尾）
        dirname = os.path.basename(root)
        config_map_short[dirname] = full

        # drivers/virtio/net → drivers_virtio_net
        rel = os.path.relpath(root, BASE)
        rel_norm = rel.replace("/", "_")
        config_map_full[rel_norm] = full

        # Config.uk 内の "config SYMBOL" を抽出
        try:
            with open(full) as f:
                for line in f:
                    m = re.match(r"config\s+([A-Z0-9_]+)", line.strip())
                    if m:
                        symbol_map[m.group(1)] = full
        except:
            pass

    return config_map_short, config_map_full, symbol_map


# -------------------------------------------------------------
# 2. build 以下の .o ファイル → LIBXXXX に変換
# -------------------------------------------------------------
def get_build_objects_and_libs():
    objs = []
    libs = set()

    for root, dirs, files in os.walk(BUILD_DIR):
        for f in files:
            if f.endswith(".o") and not f.endswith(".ld.o"):
                objs.append(f)
                libs.add(f.replace(".o", "").upper())

    return objs, libs


# -------------------------------------------------------------
# 3. .o → Config.uk（platform 完全対応版）
# -------------------------------------------------------------
def find_config_for_object(obj_name, config_maps):
    config_map_short, config_map_full, symbol_map = config_maps

    base = obj_name.replace(".o", "")
    lower = base.lower()
    upper = base.upper()

    # ① config SYMBOL 最優先
    if upper in symbol_map:
        return symbol_map[upper]

    # ② appelfloader 特例
    if lower == "appelfloader":
        return config_map_short.get("elfloader")

    # ③ platform 対応（libkvmplat → plat/kvm）
    if "kvmplat" in lower or "plat_kvm" in lower:
        for k, path in config_map_full.items():
            if "plat_kvm" in k:
                return path

    if "xenplat" in lower or "plat_xen" in lower:
        for k, path in config_map_full.items():
            if "plat_xen" in k:
                return path

    # ④ 通常 libxxxx
    if lower.startswith("lib"):
        stripped = lower[3:]
        candidates = [
            stripped,
            stripped.replace("_", "-"),
            stripped.replace("-", "_")
        ]

        # dirname 直接一致
        for c in candidates:
            if c in config_map_short:
                return config_map_short[c]

        # fullpath 部分一致
        for c in candidates:
            for k, path in config_map_full.items():
                if c in k:
                    return path

    return None


# -------------------------------------------------------------
# 4. Config.uk の依存関係抽出
# -------------------------------------------------------------
def parse_config_uk(path, cache):
    if path in cache:
        return cache[path]

    selects = []
    implies = []
    depends = []

    try:
        with open(path) as f:
            for line in f:
                s = line.strip()

                m = re.match(r"select\s+([A-Z0-9_]+)", s)
                if m: selects.append(m.group(1))

                m = re.match(r"imply\s+([A-Z0-9_]+)", s)
                if m: implies.append(m.group(1))

                m = re.match(r"depends on\s+([A-Z0-9_]+)", s)
                if m: depends.append(m.group(1))
    except:
        pass

    cache[path] = (selects, implies, depends)
    return selects, implies, depends


# -------------------------------------------------------------
# 5. 階層色分け
# -------------------------------------------------------------
def classify_layer(name):
    n = name.upper()

    # APP
    if n.startswith("APPELFLOADER"):
        return "lightcoral"

    # External（lwip, libelf）
    if "LWIP" in n or n == "LIBELF":
        return "lightskyblue"

    # POSIX
    if n.startswith("LIBPOSIX_"):
        return "lightgreen"

    # Platform（plat/kvm, plat/xen）
    if "KVMPLAT" in n or "PLAT_KVM" in n or "XENPLAT" in n or "PLAT_XEN" in n:
        return "lightpink"

    # Drivers
    if any(x in n for x in ["VIRTIO", "UKBUS", "UKINTCTLR"]):
        return "orange"

    # uk-core
    if n.startswith("LIBUK"):
        return "lightgoldenrodyellow"

    # その他
    return "lightgray"


# -------------------------------------------------------------
# 6. ノードと依存エッジを追加
# -------------------------------------------------------------
def add_dependencies_for_lib(obj_name, build_libs, config_maps, graph, added_edges, cache):
    root = obj_name.replace(".o", "").upper()

    config_path = find_config_for_object(obj_name, config_maps)
    if config_path is None:
        return

    selects, implies, depends = parse_config_uk(config_path, cache)

    graph.node(root, shape="box", style="filled",
               fillcolor=classify_layer(root))

    def add_edges(items, color, label):
        for lib in items:
            if lib not in build_libs:
                continue

            key = (root, label, lib)
            if key in added_edges:
                continue
            added_edges.add(key)

            graph.node(lib, shape="ellipse", style="filled",
                       fillcolor=classify_layer(lib))

            graph.edge(root, lib, color=color)

    add_edges(selects, "blue", "select")
    add_edges(implies, "gold", "imply")
    add_edges(depends, "red", "depends")


# -------------------------------------------------------------
# Legend
# -------------------------------------------------------------
def add_legend(graph):
    graph.node("LEGEND", label=(
        "<<TABLE BORDER=\"0\" CELLBORDER=\"1\" CELLSPACING=\"0\">"
        "<TR><TD COLSPAN=\"2\"><B>Legend (Edges)</B></TD></TR>"
        "<TR><TD>select</TD><TD><FONT COLOR=\"blue\">● blue</FONT></TD></TR>"
        "<TR><TD>imply</TD><TD><FONT COLOR=\"gold\">● yellow</FONT></TD></TR>"
        "<TR><TD>depends</TD><TD><FONT COLOR=\"red\">● red</FONT></TD></TR>"

        "<TR><TD COLSPAN=\"2\"><B>Node Layers</B></TD></TR>"
        "<TR><TD>appelfloader</TD><TD BGCOLOR=\"lightcoral\"></TD></TR>"
        "<TR><TD>external</TD><TD BGCOLOR=\"lightskyblue\"></TD></TR>"
        "<TR><TD>posix</TD><TD BGCOLOR=\"lightgreen\"></TD></TR>"
        "<TR><TD>platform</TD><TD BGCOLOR=\"lightpink\"></TD></TR>"
        "<TR><TD>driver</TD><TD BGCOLOR=\"orange\"></TD></TR>"
        "<TR><TD>uk-core</TD><TD BGCOLOR=\"lightgoldenrodyellow\"></TD></TR>"
        "<TR><TD>other</TD><TD BGCOLOR=\"lightgray\"></TD></TR>"
        "</TABLE>>"
    ), shape="none")


# -------------------------------------------------------------
# main
# -------------------------------------------------------------
def main():
    print("[+] Building config map...")
    config_maps = build_config_map()

    print("[+] Scanning build directory...")
    objs, build_libs = get_build_objects_and_libs()

    graph = Digraph("deps_layered2_final", format="png")
    graph.attr(rankdir="LR", splines="true")

    cache = {}
    added_edges = set()

    for obj in objs:
        add_dependencies_for_lib(obj, build_libs, config_maps, graph, added_edges, cache)

    add_legend(graph)

    graph.render("deps_layered", cleanup=True)
    print("[+] deps_layered.png generated!")


if __name__ == "__main__":
    main()

