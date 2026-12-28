# specGraphify

[English quick start](README.en.md)

> v0.6.0。目的が分からない要求を、合わない目的へつながずに未決のまま記録できるようにしました。目的が決まるまで検査が知らせます。0.3.0 と 0.4.0 には、欠けの見逃しや設定ファイルの上書きの不具合があるので更新してください。v0.1 の5項目で始められます。

**業務要求から設計書と関数へ。関数から、その実装が必要になった理由へ。**

specGraphify は [Graphify](https://github.com/Graphify-Labs/graphify) の既存グラフに要求を追加する小さな CLI です。AI エージェントで依頼文を構造化し、Markdown の見出しに要求 ID を書くと、Graphify の検索から要求と実装をたどれます。元のグラフは変更しません。

## 使い始める

specGraphify 自体は Python 3.10 以上で動き、実行時に標準ライブラリだけを使います。設計やコードとつなぐ場合は Graphify も同じ環境に入れます。Graphify 0.9.133 には **Python 3.11.5 以上 3.15 未満**が必要なので、その版で仮想環境を作ってください。要求の作成と比較だけなら Graphify は不要です。

```sh
# このリポジトリのルートで
python -m pip install .
python -m pip install graphifyy==0.9.133  # 設計やコードとつなぐ場合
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

### 2. 変更案を確認する

更新時は元の `requirements.json` を残し、エージェントに既存 ID を使って `candidate.json` を作成するように依頼します。比較に Git や Graphify は不要です。

```sh
specgraphify check candidate.json
specgraphify diff requirements.json candidate.json
specgraphify diff requirements.json candidate.json --json
```

| 出力 | 意味 |
|---|---|
| `added`（+） | 新版だけにある ID |
| `removed_candidates`（-?） | 旧版だけにある ID。削除、改番、記載漏れなどを確認 |
| `changed`（~） | 同じ ID の項目値に差がある。意図や意味の変化は人と AI が判断 |
| `source_only`（~ source） | 出所だけに差がある |

`--json` は追加・削除候補に該当版の要求全体、変更・出所差分に `id` と `fields`（各キーの `before` と `after`）を返します。比較対象は下表のキーと、独自に追加したキーです。下表の任意の文字列項目は、キーの省略と `null` をどちらも未記入とみなし、`null` で返します。独自キーは省略と `null` を区別し、キーがない版の `before` または `after` を省きます。通常の表示では `(absent)` と出ます。要求の並び、親 ID と targets の並び、targets の省略と空配列の差は無視します。真偽値と数値（`true` と `1` など）は別の値として扱います。ID は完全一致で、`SRS-1` と `SRS-001` は別の要求です。`diff` はファイルを書き換えません。`--json` をパイプやファイルに出すと、日本語は `\uXXXX` 形式になります（JSON としての内容は同じ）。

第2引数の既定は `requirements.json` です。過去の JSON を保存していれば `specgraphify diff previous.json` で現行版と比較できます。どちらかが存在しない場合や空配列の場合は比較できません。

### 3. 設計とつなぐ

設計書の見出しを `## SRS-001 見出し名` のように **要求 ID、空白、見出し名** の順で書きます。本文では対象をインラインコードで `相対パス::関数名` と記述します。ID は実際の要求に合わせてください。

設計とコードを含むディレクトリで Graphify を実行し、出力を指定します。最新のグラフがすでにあれば最初のコマンドは不要です。

```sh
graphify update . --no-cluster
specgraphify build --graph graphify-out/graph.json
```

### 4. 双方向にたどる

下記の ID と関数名は利用先のものに置き換えてください。

```sh
graphify path "BRS-001" "関数名()" --graph specgraphify-out/graph.json --undirected
graphify path "関数名()" "BRS-001" --graph specgraphify-out/graph.json --undirected
```

経路の存在は要求充足の証明にはなりません。

関数を変えると影響を受ける所を、Graphify の `affected` で業務要求まで調べられます。

```sh
graphify affected "関数名()" --graph specgraphify-out/graph.json --depth 8
```

- 既定の深さは2です。業務要求まで調べる場合は `--depth 8` のように指定します。
- `affected` は、使っている側と上位の要求へ進みます。要求から始める場合は、7の対応表で対応する関数を調べて起点にします。
- 定数、数値の意味の関係、呼出しとして抽出されない処理はたどれません。結果にない所を「影響なし」としないでください。
- **0.2.0 からの変更**：`refined_by` は `requires`、`traces_to` は `references` という関係名になりました。元の名前は、つながりの `meaning` に残します。関係名を直接使う処理は直してください。

### 5. 確認の記録を残す

経路がつながっていても、試験がすべて成功していても、今の要求を確かめたことにはなりません。条件を変えた後に古い試験だけが成功する場合もあります。公開前に人や AI が見直せるように、次を残してください。specGraphify は普通のメモを読み取らず、確認済みかどうかも判定しません。人の確認も対応表に載せる場合は、7の形式で書きます。

- **自動試験**：試験名か説明に要求 ID を入れます（例 `test_srs_001_limit`）。条件を変えたら、新しい条件の試験を加えます。
- **人や現場での確認**：普通のメモに、日付、対象の版（コミットやタグ）、要求 ID、試した値、結果を書きます。

要求 JSON とメモを Git で管理すると、確認した時点の要求の文言を後から調べられます。

### 6. 変更に試験が追いついているか調べる

上限を5件から3件に変えても、試験が「9件は断る」しか見ていなければ成功し続けます。`stale` は、**要求が変わる直前のコードに今の試験をかけ**、その変更に気づく試験があるかを調べます。AI は使いません。

```sh
specgraphify stale --code app
specgraphify stale --code app --tests tests --since v1.0
```

`text` か `check` が変わった要求ごとに、最後の変更だけを調べます。`--since` を付けると、その版より後の変更に絞ります。

| 出力 | 意味 | 次にすること |
|---|---|---|
| `not_noticed` | 対応する試験が、変更前のコードでもすべて成功した | 新旧の文を見比べ、条件が変わっていれば試験を加える。言い回しだけの変更でも出る |
| `unclear` | 変更前のコードでは、対応する試験を最後まで実行できなかった | 試験の中身を読む |
| `no_test` | 要求 ID を書いた、今成功している試験がない | 人の確認で足りるかを決める |
| `noticed` | 対応する試験の少なくとも1件が、変更前のコードで失敗した | 確認済みという意味ではない。ほかの条件の抜けは分からない |

- 変わっていない要求は調べません。`changed=0` は「問題なし」ではありません。
- Git にコミットした内容だけを調べます。要求とコードは同じコミットで変えてください。コードを先に変えていると、変更前のコードを取り出せません。
- 試験は Python の `unittest` だけに対応し、名前か説明（docstring）の要求 ID で対応付けます。`test_srs_001_limit` は `SRS-001` と対応し、`SRS-1` とは対応しません。
- 試験は一時フォルダの写しで実行し、リポジトリのファイルは書き換えません。ただし、**今と過去のコードを実際に動かす**ので、信頼できるリポジトリだけで使ってください。写しの直下から `import` できる構成が必要です。
- `not_noticed` か `unclear` があれば 1、なければ 0、入力エラーでは 2 を返します。`no_test` だけなら 0 です。

### 7. テスト項目もグラフに入れ、対応表を作る

対応表（RTM）を手で書かず、要求、設計書、コード、試験から毎回作ります。テスト項目と結果はグラフのノードになり、対応表はそのグラフだけから出力します。このグラフは4の `affected` にも使えます。

```sh
graphify update . --no-cluster
specgraphify trace --code app --items test-items.json
graphify path "BRS-001" "test_srs_001_limit()" --graph specgraphify-out/graph.json --undirected
```

`specgraphify-out/graph.json` と、人が読む `specgraphify-out/rtm.md` ができます。どちらも生成物なので、`graphify-out/` と合わせて `.gitignore` に入れ、手で編集しないでください。

- **自動試験**：その場で実行し、名前か説明に書かれた要求 ID と結びます（`meaning` は `verified_by`）。対応付けと実行の条件は `stale` と同じです。
- **人が行う試験**：`--items` の JSON に書きます。`results` は古い順に追加し、最後の結果を使います。まだ実施していなければ `results` を省きます。`revision` には、確認したコミットの ID（7桁以上）を書きます。`HEAD`、ブランチ、タグは後から別の版を指すことがあるため、入力エラーになります。

```json
[{"id": "TC-001", "text": "係が4件目の申請を断れるか操作して確かめる",
  "requirements": ["BRS-001"],
  "results": [{"date": "2026-01-10", "revision": "3f2a9c1", "result": "pass"}]}]
```

今回作らない要求には、要求 JSON に `"deferred": {"reason": "理由", "approval": "承認の記録"}` を書きます。未着手の欠けは表示されなくなりますが、試験の失敗や参照切れは表示します。

| 欠け | 意味 |
|---|---|
| `parent_unresolved` | 上位の目的が分からない未決の要求。延期しても消えない |
| `no_refinement` | 下位の要求も、要らない理由もない |
| `no_design`、`no_code` | SRS に設計の見出しがない、または設計から `--code` のコードやファイルに届かない |
| `broken_reference` | 設計書の `パス::関数名` か、`--code` の下のファイルが実在しない。Python 以外の関数名は、Graphify が抽出した名前と比べる |
| `no_test` | SRS に試験がない、BRS に受入の項目がない、または `no_refinement` を書いた要求に試験項目がない |
| `not_passed`、`test_failed` | 成功した結果がない、または失敗している |
| `recheck` | 人が確認した後に `text`、`check`、`parameters` の対応先か値が変わった。同じ要求の別の項目が成功していても表示する。確かめ直して `results` に追加するか、不要になった項目を削除する |
| `change_not_noticed`、`change_unclear` | `stale` の `not_noticed`、`unclear`。今の文で人が確認していれば出ない |
| `deferral_incomplete` | 延期の理由か承認の記録がない |
| `graph_outdated` | Graphify のグラフが、コミット済みの設計書の参照やコードの位置と合わない。古い対応先は表に載せず、出力グラフのつながりからも外して `trace.outdated_links` に残す。グラフを作り直してから、もう一度実行する |
| `could not load`、`setUpClass (…) failed` など | 試験の読み込みや準備に失敗した。要求 ID と結べないので、表の下に全体の欠けとして載せる。要求 ID のない試験の失敗も同じ |

- 自動試験は、明示的に成功したものだけを `pass` とします。サブテストを1つでもスキップした試験は `skip` です。
- 関数の中身や呼出しだけが変わった場合、グラフが古くても分かりません。コードを変えたらグラフを作り直してください。
- 欠けがあれば 1、なければ 0、入力エラーでは 2 を返します。
- 設計書がバッククォートで囲んだファイル名だけを指す場合（HTML や CSS など）は、ファイルをノードにしてつなぎます。関数までは分からないので、できるだけ `パス::関数名` で書いてください。
- 欠けがないことは、つながりがそろっていることだけを示します。試験の内容が十分か、人の確認や承認の記録が事実かは判定しません。
- 人が確認した後にコードだけが変わっても `recheck` は出ません。確認した版は `revision` で分かります。
- Git にコミットした内容だけを調べます。`stale` と同じく今と過去のコードを実行するので、信頼できるリポジトリだけで使ってください。

### 8. 要求の値と、コードや設定の値を照合する

要求に `parameters` を書くと、`trace` がコミット済みの値と一致するかを調べます。

```json
{"id": "SRS-006", "text": "仕上がりから30日を過ぎた品に保管料を加える", "...": "...",
 "parameters": [
   {"ref": "app/storage.py::FREE_DAYS", "value": 30},
   {"ref": "config/app.json#/loan/limit", "value": 7}]}
```

- `ref` は、Python のモジュール直下の定数（`ファイル::名前`）か、JSON の項目（`ファイル#/キー/キー`、JSON Pointer 形式）です。
- `value` には、要求が定める値を書きます。コードの今の値を写すだけでは、照合の意味がありません。
- グラフでは要求とつながるので、`graphify affected "FREE_DAYS" --graph specgraphify-out/graph.json --depth 8` で、その値を定める要求から業務要求までたどれます。

| 表示 | 意味 |
|---|---|
| `parameter_mismatch` | 要求の値と実際の値が違う。どちらが正しいかは人が決める |
| `parameter_missing` | ファイル、定数、項目が見つからない。削除や改名の可能性がある |
| `parameter_unassigned` | 引用と値はあるが、対応先の `ref` がまだ書かれていない |
| `parameter_unreadable` | 値を確実に読めない。`24 * 60` のような式、`time(12)` のような呼出し、2回以上の代入、JSON の重複キー、浮動小数点数で正確に表せない桁数の値など |

#### 要求の文のどの値かを示す

`quote` に要求の文の言葉を書くと、その値と `value` が同じかも調べます。文だけを「14日」に変えて `value` が30のまま残る、といった食い違いに気づけます。

```json
{"ref": "app/storage.py::FREE_DAYS", "value": 30, "quote": "30日"}
{"ref": "app/storage.py::LIMIT_SECONDS", "value": 1800, "quote": "30分", "conversion": "30分 = 1800秒"}
```

`quote` は `text` から探します。合否条件にだけある値は、`"quote_from": "check"` を加えると `check` から探します。食い違いは `check`、`build`、`diff`、`trace` で調べます。

| 表示 | 意味 |
|---|---|
| `quote_missing` | 引用した言葉がない。要求が変わった可能性がある。「130日」の中の「30日」は数えない |
| `quote_ambiguous` | 同じ言葉が複数ある。前後の言葉を含めて1か所に決める |
| `quote_mismatch` | 引用の数字と `value` が違う。単位の換算なら `conversion` に理由を書く |
| `quote_unreadable` | 引用に数値が1つだけではない、または「3万」のように数字だけでは値が決まらない。`conversion` に理由を書く |
| `quote_unconverted` | 引用の数字が `conversion` に出てこない。要求だけが変わり、換算の説明と `value` が古いままの可能性がある |

`conversion` を書くと、引用の数字と `value` は比べません。引用の数字が説明にあるかだけを調べます。換算が正しいかは人が確かめてください。

`rtm.md` の「引用で結ばれていない数値」には、`quote` のない SRS の算用数字を並べます。「1人につき」のような、コードが持たない数値も出るので、欠けには数えません。A4 や SRS-6 のように英字に続く数字、漢数字、「半額」「前日」などは出ません。`check` は例示の数値がほとんどなので、一覧に含めません。

#### 値を設計に展開するときの決まり

どの数値をソフトウェアが持つかは、意味を読まないと決められません。そこで、書くことは人と AI のルールとし、書かれた値の追跡を機械で行います。

1. **要求を書くとき**：ソフトウェアが持つ値を、`quote` と `value` で `parameters` に必ず書く。コードがまだなければ `ref` は省く。
2. **設計・実装するとき**：値に名前を付けて定数か JSON の設定項目にし、`ref` を書き加える。式に直接書かない。同じ値を2か所に書かない。
3. **レビューするとき**：`trace` の `parameter_unassigned` などの欠けをなくし、「引用で結ばれていない数値」に書き漏れがないかを見る。

```json
{"value": 30, "quote": "30日"}
```

`ref` のない値は `trace` が `parameter_unassigned` として欠けに数えます（承認済みの延期を除く）。`check` では問題にしません。この手順は `specgraphify prompt` と `SKILL.md` にも入っているので、更新した `SKILL.md` を各エージェントに置き直してください。

書かれた対応だけを調べます。`parameters` に書いていない値、実行中の書き換え、環境変数、単位の違い、ほかの値から計算される値の整合は分かりません。

- `parameters` を書き足しただけでも、人が確認した項目は `recheck` になります。書いた値が、確認したときの条件と同じかを機械では判断できないためです。`stale` は、値が変わったときだけ対象にし、対応先の設定ファイルも変更前に戻して試験します。
- 数値は `30` と `30.0` を同じ値とみなします。`parameters` の値が正確に表せない桁数なら入力エラーです。
- 値が一致しても、その定数や設定が実際に使われているとは限りません。別の設定が優先される場合もあるため、動作は試験で確かめてください。
- 式に直接書かれ、名前のない値は照合できません。要求が定める値は、定数か設定項目にしてください。
- 似た項目が複数あると、どれが要求の値に当たるかの判断が人によって変わります。対応は、定数や設定を作るときに書くのが確実です。

## Codex・Claude Code で繰り返し使う

`specgraphify skill` で [SKILL.md](specgraphify/SKILL.md) を表示できます。利用先のルートで、使用するエージェントの行だけ実行します（Bash）。既に同名ファイルがある場合は上書きせずに内容を比較してください。

```bash
# Codex
mkdir -p .agents/skills/specgraphify
(set -C; specgraphify skill > .agents/skills/specgraphify/SKILL.md)
# Claude Code
mkdir -p .claude/skills/specgraphify
(set -C; specgraphify skill > .claude/skills/specgraphify/SKILL.md)
```

CLI を使える環境で、Codex には `$specgraphify`、Claude Code には `/specgraphify` に続けて、依頼文と新規・更新の別を指定します。手順の本体は両方とも `specgraphify prompt` から取得します。v0.2.0 の試用は Claude Code で行いました。Codex での動作は未確認です。v0.3.0 で加えた `trace` は、完了した JavaScript のプロジェクト1件の写しで試しました。開発しながらの利用は確かめていません。v0.5.0 の値の書き方は、Claude Code に作り物の依頼文4件から要求を作らせて試しました。

## 入力の約束

要求ファイルは JSON 配列です。1項目に一つの要求を記述します。

| キー | 内容 |
|---|---|
| id | BRS、StRS、SyRS、SRS のいずれかにハイフンと数字を続けた一意の文字列。大文字・小文字を区別 |
| text | 要求文 |
| parents | 直上の要求 ID の配列。複数可。BRS は空配列。ほかの階層で空にできるのは、`status` が `open` のときだけ |
| check | 観測可能な合否条件 |
| source | 依頼文やヒアリング記録の出所 |
| targets | 任意。設計書を編集できない場合などに Graphify のノード ID を配列で指定 |
| origin | 任意。`explicit`（明示）、`derived`（導出）、`assumed`（仮定） |
| rationale | 任意。判断の理由を表す空でない文字列 |
| assumption | 任意。前提を表す空でない文字列 |
| status | 任意。`open`（未決）または `confirmed`（人が確認済み） |
| no_refinement | 任意。下位の要求が要らない理由を表す空でない文字列。文書や、全体で満たす応答時間などに使う |
| deferred | 任意。`trace` で使う延期の記録。`reason` と `approval` を持つオブジェクト |

### 目的が分からない要求

「人気の本は貸出期間を短くしたい」のように、要望はあっても目的が書かれていないことがあります。検査を通すために合わない目的へつなぐと、目的を確かめていないことが分からなくなります。未決のまま記録してください。

```json
{"id": "StRS-002", "text": "人気の本の貸出期間を短くしたい", "parents": [], "status": "open",
 "check": "未決：目的、対象の本、日数を決めてから書く", "source": "依頼文 9行目"}
```

`check`、`build`、`diff` は `parent unresolved` を表示して 1 を返し、`trace` は `parent_unresolved` を欠けに数えます。人が目的を決めたら、BRS に目的を加えてつなぐ、今ある目的へのつながりを `rationale` に書く、要望を取り下げる、のどれかで解消します。

`open` の要求は、上位とつながっていても `note:` で一覧に出し、対応表にも載せます。それだけでは終了コードは変わりません。つなぎ方が正しいか、書かれていない要望があるかは判定しません。

出所と確認状態は独立しています。AI が導出した要求を人が確認した場合は `origin` を `derived` のままにし、`status` を `confirmed` にできます。確認の根拠は `source` に残します。未記入は確認済みを意味しません。これらの任意項目が表の形式に合わない場合、CLI は `note:` を標準エラー出力に出します。v0.1 で同名のキーを独自に使っていたファイルもそのまま処理でき、終了コードは変わりません。値はグラフの各要求ノードの `requirement` にそのまま保持します。承認や内容の正否は判定しません。

[ISO/IEC/IEEE 29148:2018](https://www.iso.org/standard/72089.html) の業務、利害関係者、システム、ソフトウェアの四つの仕様の観点を使います。隣接する観点を順に結ぶ規則と JSON 形式は本ツールの設計です。規格への完全適合や要求の妥当性は判定しません。

## 動作と制約

- `check` と `build` は任意の第1引数で要求ファイルを指定できます。既定は `requirements.json` です。`build -o パス` で出力を変更できます。同じ出力先は再生成されます。
- `diff` は比較成功で 0（変更の有無を問わず）、いずれかの版に未詳細化や上位が未決の警告があれば差分を出力して 1、入力エラーでは差分を出さずに 2 を返します。警告・エラーは標準エラー出力に送ります。
- 入力 JSON に `NaN`、`Infinity`、浮動小数点の範囲を超える数値（`1e999` など）があると、どのコマンドも入力エラーとして 2 を返します。文字列の `"NaN"` は使えます。要求と試験項目のファイルで、同じオブジェクトに同じキーを2回書いた場合も入力エラーです。
- `check` と `build` の終了コード 0 は構造上の警告なし、1 は未詳細化・上位が未決・未接続・未知の見出し ID、2 は入力や入出力のエラーです。1 の場合もグラフは出力されます。2 の場合、前回の出力を今回の結果として使わないでください。
- 自動接続は Graphify の `node_kind=heading` の先頭トークンを完全一致で処理します。設計からコードへの参照が解決されるかは Graphify の抽出結果に依存します。既存のノードとリンク、推定の確度は保持します。グラフ更新後は元の Graphify 出力を指定して再結合してください。
- パイプやファイルへの出力は UTF-8 です。PowerShell で `--json` 以外の出力を変数や別のコマンドに渡して文字化けする場合は、先に `[Console]::OutputEncoding = [Text.Encoding]::UTF8` を実行してください。
- 困ったときは `specgraphify --help` を参照してください。単体テストはリポジトリ直下で `python -m unittest discover -s tests` を実行します。

[Apache License 2.0](LICENSE)
