# Unikraft Dependency & Firewall Toolkit

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![Unikraft](https://img.shields.io/badge/Target-Unikraft-orange.svg)](https://unikraft.org/)

Unikraft 上で動作するアプリケーション（nginx / redis など）を対象に、**依存ライブラリの可視化**と**ホスト公開ポートを基準とした最小権限ファイアウォール制御**を行うための研究用ツール群です。

大学の特別研究（卒業研究）の一環として開発しました。

---

## 目次

- [開発背景（Motivation）](#開発背景motivation)
- [主な機能](#主な機能)
- [ディレクトリ構成](#ディレクトリ構成)
- [セットアップ](#セットアップ)
- [実行方法](#実行方法)
  - [1. 依存ライブラリの可視化（deps_layered.py）](#1-依存ライブラリの可視化deps_layeredpy)
  - [2. 最小権限ファイアウォール制御（auto_iptables_unikraft.py）](#2-最小権限ファイアウォール制御auto_iptables_unikraftpy)
- [出力例](#出力例)
- [技術スタック](#技術スタック)
- [検証方法](#検証方法)
- [ライセンス](#ライセンス)
- [今後の展望（Future Work）](#今後の展望future-work)

---

## 開発背景（Motivation）

[Unikraft](https://unikraft.org/) はライブラリOS（Unikernel）のビルドフレームワークであり、アプリケーションに必要なライブラリだけを選択してリンクすることで、極小・高速に起動するカーネルイメージを生成できます。

一方で、実運用や研究の観点では次のような課題があります。

- **依存関係がブラックボックス化しやすい**
  `Config.uk` の `select` / `imply` / `depends on` によって多数のライブラリが芋づる式に取り込まれるため、「最終的に何がビルドに含まれているか」を人手で追うのが難しい。
- **不必要な attack surface が残りやすい**
  Unikernel は単一プロセス・単一アドレス空間で動作するため、ホスト側で不要なポートを開けたままにすると、最小権限の原則から外れたリスクになる。

本プロジェクトはこの 2 つの課題に対して、

1. **依存関係を可視化して開発者が把握できるようにする**
2. **ホストの公開ポートだけを許可する一時的な最小ファイアウォールを自動適用する**

という 2 本柱のツールを提供し、Unikraft アプリケーションの構造把握とセキュアな運用を支援します。

## 主な機能

### 依存ライブラリの可視化（`src/deps_layered.py`）

- `.unikraft/build/` 以下のビルド成果物（`.o` ファイル）から、実際にビルドへ取り込まれたライブラリを特定
- 各ライブラリの `Config.uk` を解析し、`select` / `imply` / `depends on` の依存関係をエッジとして抽出
- ライブラリを **app / external / posix / platform / driver / uk-core / other** の 7 レイヤーに分類し、色分けした [Graphviz](https://graphviz.org/) 図として出力
- 凡例（レイヤー色・エッジ種別）付きの PNG を自動生成

### 最小権限ファイアウォール制御（`src/auto_iptables_unikraft.py`）

- `kraft run` 実行前に `nmap` でホストの既存 open ポートをスキャンし、意図せず塞がないよう保護
- 今回起動する unikernel が公開するポート（`kraft run -p HOST:GUEST` の HOST 側）のみを許可
- `filter` テーブルのみを操作（`nat` テーブルには触れず、`-X` によるチェイン削除も行わない）
- SSH（22番ポート）を常に許可し、リモート作業環境を壊さない
- `Config.uk` からネットワーク系ライブラリの利用有無を検出し、未使用と判定した場合はファイアウォール制御自体をスキップ
- 正常終了・異常終了を問わず、`iptables-save` で取得したバックアップから元の設定を必ず復元

## ディレクトリ構成

```text
graduation-research/
├── README.md                      # このファイル
├── LICENSE                        # MIT License
├── requirements.txt                # Python 依存パッケージ
├── .gitignore
├── src/                            # 実行可能なツール本体
│   ├── deps_layered.py             # 依存ライブラリ可視化ツール
│   └── auto_iptables_unikraft.py   # 最小権限ファイアウォール制御ツール
├── docs/                           # ドキュメント一式
│   ├── verification_method.md      # 検証方法・計測結果
│   ├── images/                     # README に貼る図・スクリーンショット
│   └── slides/
│       └── Matsuyama_20260204.pptx # 研究発表資料
└── output/                         # 生成物の保存先（.gitignore 対象）
```

| パス | 役割 |
| --- | --- |
| `src/` | 研究成果物として公開する Python スクリプト本体。対象 Unikraft アプリ（nginx / redis 等）に依存しない、汎用ロジックのみを置く |
| `docs/verification_method.md` | 実行時間計測などの検証手順と結果 |
| `docs/images/` | README に埋め込むスクリーンショットや生成グラフの例 |
| `docs/slides/` | 発表スライド（`.pptx`） |
| `output/` | `deps_layered.py` 等の生成物を保存する作業用ディレクトリ（Git 管理外） |

## セットアップ

### 必要環境

| ツール | 用途 |
| --- | --- |
| Python 3.9+ | スクリプト実行 |
| [Graphviz](https://graphviz.org/download/) 本体（`dot` コマンド） | `deps_layered.py` のグラフレンダリング |
| `iptables` / `iptables-save` / `iptables-restore` | `auto_iptables_unikraft.py` のファイアウォール制御 |
| `nmap` | 既存 open ポートの検出 |
| `ip` | 送信元IPの自動判定 |
| [`kraft`](https://unikraft.org/docs/cli) | Unikraft アプリのビルド・実行 |

### インストール

```bash
git clone <このリポジトリのURL>
cd graduation-research

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

Graphviz 本体（`dot` コマンド）は pip とは別に OS 側でインストールが必要です。

```bash
# Debian / Ubuntu
sudo apt install graphviz

# macOS (Homebrew)
brew install graphviz
```

## 実行方法

いずれのスクリプトも、**対象の Unikraft アプリのプロジェクトルート**（`.unikraft/` が存在するディレクトリ）で実行します。

### 1. 依存ライブラリの可視化（`deps_layered.py`）

```bash
cd /path/to/your-unikraft-app   # .unikraft/ が存在するディレクトリ
python3 /path/to/graduation-research/src/deps_layered.py
```

- `.unikraft/` 以下を探索して各ライブラリの `Config.uk` を収集
- `.unikraft/build/` 以下の `.o` ファイル（`.ld.o` を除く）からビルドに使用されたライブラリを特定
- 依存関係を抽出し、レイヤーごとに色分けしたグラフを生成
- 実行後、カレントディレクトリに `deps_layered.png` が生成される

### 2. 最小権限ファイアウォール制御（`auto_iptables_unikraft.py`）

root 権限（`sudo`）が必要です。

```bash
cd /path/to/your-unikraft-app

# ポート 8080(host) → 80(guest) を公開して実行
sudo python3 /path/to/graduation-research/src/auto_iptables_unikraft.py \
  --publish 8080:80 --run-args "-W"

# kraft run の任意オプションをそのまま渡す場合
sudo python3 /path/to/graduation-research/src/auto_iptables_unikraft.py \
  --run-args "-W -M 256M -p 8080:80"
```

主なオプション:

| オプション | 説明 |
| --- | --- |
| `--publish HOST:GUEST` | 公開するポート（複数指定可） |
| `--run-args "..."` | `kraft run` にそのまま渡す追加引数 |
| `--target-ip` | nmap スキャン対象IP（未指定時は自動判定） |
| `--nmap-mode all\|top` | `all`=全ポートスキャン（`-p-`） / `top`=上位1000ポートのみ |
| `--skip-lib-check` | ネットワークライブラリ検出結果を無視し、常にFW制御を行う |
| `--allow-out-http` | アウトバウンドの HTTP(80/tcp) も許可する（既定は HTTPS のみ） |

終了時（`Ctrl+C` や異常終了を含む）には必ず `iptables-restore` で元の設定に復元されます。

## 出力例

`deps_layered.py` を各プロジェクトのビルド成果物に対して実行すると、以下のようなレイヤー別に色分けされた依存関係グラフが生成されます。いずれも [検証方法](./docs/verification_method.md) の計測対象と同じビルド成果物から実際に生成したものです。

### helloworld（ベースライン）

![deps_layered graph example (helloworld)](docs/images/deps_layered_helloworld.png)

### nginx 1.25

![deps_layered graph example (nginx 1.25)](docs/images/deps_layered_nginx.png)

### redis 7.2

![deps_layered graph example (redis 7.2)](docs/images/deps_layered_redis.png)

依存対象が増えるほどノード・エッジ数が増加し、グラフが密になっていく様子が確認できます（helloworld: 149 個 → nginx: 496 個 → redis: 512 個の `.o` ファイル。詳細は[検証方法](./docs/verification_method.md)を参照）。

`auto_iptables_unikraft.py` 実行時のログ出力イメージ:

```text
== Unikraft Firewall (host published port based) ==
[+] keep OPEN ports (nmap 133.101.25.23): [22]
[*] building unikraft (first step)
[+] detected (maybe) network libs: ['LIBLWIP', 'LIBPOSIX_SOCKET', 'LIBUKNETDEV', 'LIBVIRTIO_NET']
[+] published host ports: [8080]
[+] allow inbound ports total: [22, 8080]
[*] backing up iptables
[*] applying firewall rules
[*] running unikraft
...
[*] restoring iptables
```

## 技術スタック

| 分類 | 使用技術 |
| --- | --- |
| 言語 | Python 3.9+ |
| グラフ可視化 | [Graphviz](https://graphviz.org/) / [graphviz (Python binding)](https://pypi.org/project/graphviz/) |
| ファイアウォール制御 | `iptables` |
| ポートスキャン | `nmap` |
| 対象プラットフォーム | [Unikraft](https://unikraft.org/)（`kraft` CLI） |
| 検証対象アプリ | nginx 1.25 / redis 7.2 / helloworld（ベースライン） |

## 検証方法

`deps_layered.py` の実行時間を nginx 1.25 / redis 7.2 / helloworld（ベースライン）で比較計測し、ビルド成果物の `.o` ファイル数と実行時間の増加傾向がおおむね一致することを確認しています。

詳細な手順・計測結果は [`docs/verification_method.md`](./docs/verification_method.md) を参照してください。

## ライセンス

本リポジトリのコードは [MIT License](./LICENSE) の下で公開しています。

## 今後の展望（Future Work）

- redis / helloworld 以外の Unikraft アプリ（memcached, sqlite など）への対応拡大
- `deps_layered.py` の生成結果（ノード・エッジ）の意味的な正しさを自動検証するテストの追加
- `auto_iptables_unikraft.py` の nftables 対応
- CI（GitHub Actions）による Lint・簡易動作確認の自動化
- 実行結果（生成グラフ・ログ）を `docs/images/` に追加し、READMEをより視覚的に

---

Unikraft 上で動作するアプリケーションを対象とした特別研究（松山）の制作物です。
