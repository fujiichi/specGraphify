# specGraphify

**業務要求から設計書と関数へ。関数から、その実装が必要になった理由へ。**

specGraphify は [Graphify](https://github.com/Graphify-Labs/graphify) の既存グラフに要求を追加する小さな CLI です。AI エージェントで依頼文を構造化し、Markdown の見出しに要求 ID を書くと、Graphify の検索から要求と実装をたどれます。元のグラフは変更しません。

## 使い始める

Python 3.10 以上の仮想環境で実行します。specGraphify 自体は実行時に標準ライブラリだけを使います。Graphify が未導入なら同じ環境にインストールします。

```sh
python -m pip install git+https://github.com/fujiichi/specGraphify.git
python -m pip install graphifyy==0.9.133
```

### 1. 要求を作る

利用先プロジェクトで、依頼文を UTF-8 の `brief.md` に保存します。お使いの AI エージェントに次の一文を渡してください。

> specgraphify prompt brief.md を実行し、出力された指示に沿って requirements.json を作成してください。未決事項は質問として残してください。

`prompt` は指示と原文を標準出力に表示します。CLI 自体は AI に送信しません。すでに要求 JSON があればこの手順は省略できます。

```sh
specgraphify check
specgraphify build
```

ここまでで設計やコードがなくても要求グラフができます。既定の出力は `specgraphify-out/graph.json` です。

### 2. 設計とつなぐ

設計書の見出しを `## SRS-001 見出し名` のように **要求 ID、空白、見出し名** の順で書きます。本文では対象をインラインコードで `相対パス::関数名` と記述します。ID は実際の要求に合わせてください。

設計とコードを含むディレクトリで Graphify を実行し、出力を指定します。最新のグラフがすでにあれば最初のコマンドは不要です。

```sh
graphify update . --no-cluster
specgraphify build --graph graphify-out/graph.json
```

### 3. 双方向にたどる

下記の ID と関数名は利用先のものに置き換えてください。

```sh
graphify path "BRS-001" "関数名()" --graph specgraphify-out/graph.json --undirected
graphify path "関数名()" "BRS-001" --graph specgraphify-out/graph.json --undirected
```

経路では `refined_by` が上位から下位の要求、`traces_to` が要求から設計見出しなどへの対応を表します。以降の `references` や `calls` は Graphify の抽出結果です。経路の存在は要求充足の証明にはなりません。

## 入力の約束

要求ファイルは JSON 配列です。1項目に一つの要求を記述します。

| キー | 内容 |
|---|---|
| id | BRS、StRS、SyRS、SRS のいずれかにハイフンと数字を続けた一意の文字列。大文字・小文字を区別 |
| text | 要求文 |
| parents | 直上の要求 ID の配列。複数可。BRS は空配列 |
| check | 観測可能な合否条件 |
| source | 依頼文やヒアリング記録の出所 |
| targets | 任意。設計書を編集できない場合などに Graphify のノード ID を配列で指定 |

[ISO/IEC/IEEE 29148:2018](https://www.iso.org/standard/72089.html) の業務、利害関係者、システム、ソフトウェアの四つの仕様の観点を使います。隣接する観点を順に結ぶ規則と JSON 形式は本ツールの設計です。規格への完全適合や要求の妥当性は判定しません。

## 動作と制約

- `check` と `build` は任意の第1引数で要求ファイルを指定できます。既定は `requirements.json` です。`build -o パス` で出力を変更できます。同じ出力先は再生成されます。
- 終了コード 0 は構造上の警告なし、1 は未詳細化・未接続・未知の見出し ID、2 は入力や入出力のエラーです。1 の場合もグラフは出力されます。2 の場合、前回の出力を今回の結果として使わないでください。
- 自動接続は Graphify の `node_kind=heading` の先頭トークンを完全一致で処理します。設計からコードへの参照が解決されるかは Graphify の抽出結果に依存します。既存のノードとリンク、推定の確度は保持します。グラフ更新後は元の Graphify 出力を指定して再結合してください。
- 困ったときは `specgraphify --help` を参照してください。単体テストはリポジトリ直下で `python -m unittest discover -s tests` を実行します。

[Apache License 2.0](LICENSE)
