# graduation-research

Unikraft 上で動作するアプリケーション（nginx / redis 等）を対象にした特別研究の制作物一式です。
依存ライブラリの可視化ツールと、ホスト公開ポートを基準とした一時ファイアウォール制御ツールを中心に構成しています。

## 構成

| ファイル | 内容 |
| --- | --- |
| `deps_layered.py` | Unikraft のビルド成果物（`.unikraft/build` 配下の `.o`）と `Config.uk` を解析し、ライブラリ間の依存関係（select / imply / depends）を階層別に色分けした Graphviz 図として出力するスクリプト |
| `auto_iptables_unikraft.py` | `kraft run` で公開するホスト側ポートのみを許可する最小構成の iptables ルールを一時的に適用し、実行終了後に元の設定へ復元するツール |
| `verification_method.txt` | `deps_layered.py` の実行時間計測・検証手順と、nginx 1.25 / redis 7.2 / helloworld（ベースライン）を対象にした計測結果のまとめ |
| `Matsuyama_20260204.pptx` | 発表資料 |

## deps_layered.py

Unikraft プロジェクトのルートディレクトリ（`.unikraft/` が存在する場所）で実行します。

```bash
python3 deps_layered.py
```

- `.unikraft/` 以下を探索して各ライブラリの `Config.uk` を収集
- `.unikraft/build/` 以下の `.o` ファイル（`.ld.o` を除く）からビルドに使用されたライブラリを特定
- `select` / `imply` / `depends on` の依存関係を抽出し、レイヤー（app / external / posix / platform / driver / uk-core / other）ごとに色分け
- 実行すると `deps_layered.png` を生成

依存パッケージ: [`graphviz`](https://pypi.org/project/graphviz/)（Python ラッパー、システムに Graphviz 本体が必要）

```bash
pip install graphviz
```

## auto_iptables_unikraft.py

ホスト側で公開する TCP ポートのみを許可し、それ以外の inbound を遮断した状態で `kraft run` を実行するためのラッパースクリプトです。root 権限（sudo）が必要です。

```bash
sudo ./auto_iptables_unikraft.py --publish 8080:80 --run-args "-W"
sudo ./auto_iptables_unikraft.py --run-args "-W -M 256M -p 8080:80"
```

主な挙動:

- 実行前に `nmap` で外部から到達可能な既存の open ポートを検出し、それらは閉じない
- 今回起動する unikernel の公開ポート（`kraft run -p HOST:GUEST` の HOST 側）を許可
- `filter` テーブルのみ操作（`nat` テーブルには触れない、`-X` によるチェイン削除は行わない）
- SSH（22番ポート）は常に許可
- 終了時（正常終了・異常終了問わず）に `iptables-save` で取得したバックアップから設定を復元

依存コマンド: `iptables`, `iptables-save` / `iptables-restore`, `nmap`, `ip`, `kraft`

## 検証方法・計測結果

`deps_layered.py` の実行時間を nginx 1.25 / redis 7.2 / helloworld（ベースライン）で比較計測した手順と結果を [`verification_method.txt`](./verification_method.txt) にまとめています。ビルド成果物の `.o` ファイル数と実行時間の増加傾向がおおむね一致することを確認しています。
