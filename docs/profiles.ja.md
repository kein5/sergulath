# アプリのプロファイル

プロセス名、インストール先、オーバーレイのキー、ボタン名などは、アプリごとに1つの TOML ファイルである**プロファイル**に置きます。

同梱プロファイルは既定の `astarot` と Windows での観測用の `trimasel` です。後者の [OpenVR のキー6件](https://github.com/kein5/trimasel/blob/4322ec4a3cc774dfffe96cee2e8f038a049d64ad/crates/trimasel-overlay/src/app.rs)とプロセス名 `trimasel.exe` はソースで確認しました。実機では未確認です。

`sergulath profiles check --profile trimasel --for overlay` で設定を確認できます。SteamVR と TRIMASEL の起動後は `sergulath overlay --profile trimasel --placement` で配置を調べます。ボタン座標とインストール先は含みません。`app status` を使うときは `SERGULATH_APP_EXE` に実行ファイルのパスを指定してください。

## 自分のプロファイルを使う

雛形をコピーして書き換えます：

```sh
cp examples/myapp-profile.toml ./myapp.toml
# ./myapp.toml を編集し、MYAPP / myapp のプレースホルダーを置き換える
```

あとは、`--profile` を取るコマンドに**ファイルのパス**を渡します：

```sh
sergulath overlay --profile ./myapp.toml            # アプリのオーバーレイ（有無、表示、アルファ）
sergulath overlay --profile ./myapp.toml --save records/overlays
sergulath app --profile ./myapp.toml status
sergulath watch --profile ./myapp.toml --count 10 --interval 1
sergulath watch --profile ./myapp.toml --overlay MYAPP0 --count 10 --interval 1
```

`app` のどの操作でも、操作名の前後に `--profile` を指定できます。`app status --profile ./myapp.toml` と `app --profile ./myapp.toml status` は同じアプリを調べます。

`watch --profile` は、毎回、現行の `[overlays]` のキーをプロファイルの記載順に読み取ります。`--overlay KEY` を繰り返すと、一致するキーだけに絞れます。プロファイルにないキーは読み取らず、標準エラーにその名前を表示します。キーが多いほど読み取りに時間がかかり、読み取りが終わってから指定した間隔だけ待ちます。プロファイルを省略すると、明示したキーだけを監視します。

対象のキーが 0 件なら観測を始めずに終了コード 1 を返します。対象のオーバーレイが SteamVR で見つからない場合も観測結果に残ります（JSON では `found: false`）。CSV に記録するのはデバイスだけです。`--csv` にはプロファイルと別のファイルを指定してください。同じファイルを指す場合、`watch` も `soak` も上書きを防ぐため終了コード 2 を返します。

`--profile` の値が実在するファイルを指していればそのファイルを読み、そうでなければ同梱プロファイルの名前として探します。例外は、同梱プロファイルと同じ名前のプログラムです。たとえば Linux 版 ASTAROT を展開したフォルダーには実行ファイル `astarot` がありますが、そこでも `astarot` は同梱プロファイルを指します。`sergulath profiles` に出るのは同梱分だけです。一覧どおりの表記（例 `astarot`）を使ってください。`ASTAROT` など大文字・小文字が異なる名前は、同梱先がその表記でもファイルを見つけられる場合にのみ使えます。

どちらにも当てはまらない値や、UTF-8 の正しい TOML ではないファイルを渡すと、プロファイルを使うコマンドはその名前と理由を表示し、SteamVR への接続、アプリの起動や終了、ボタン操作の前に終了コード 2 で止まります。

## 使うコマンドの要件を事前に確認する

`profiles check` は SteamVR やアプリを起動せず、実行中の OS の上書きを適用してから検査します。

```sh
sergulath profiles check --profile ./myapp.toml --for overlay
sergulath profiles check --profile ./myapp.toml --for overlay-press
sergulath profiles check --profile ./myapp.toml --for app-process
sergulath profiles check --profile astarot --for app-status --format json
sergulath profiles check --profile ./myapp.toml --for app-window
sergulath profiles check --profile ./myapp.toml --for app-home --lang en
sergulath profiles check --profile ./myapp.toml --for logs
sergulath profiles check --profile ./myapp.toml --for caption-sample --lang en --line one
sergulath profiles check --profile ./myapp.toml --for upgrade
```

- `overlay` では `[overlays]` に最低1件の登録が必要です。任意の `[legacy_overlays]` も含めてキーと説明には空白以外の文字を含む文字列を使います。キーに NUL 文字は使えません。
  `overlay_pixels.bgra` は文字列のリストです。`overlay` と `caption check --save` は使う項目に誤りがあれば SteamVR に接続する前に終了コード 2 で止まります。
- `overlay-press` は `overlay press --button` が読む項目を確認します。`buttons` と `button_bounds` と `holders` のオーバーレイキーには、空文字や空白だけの文字列、NUL を含む文字列を使えません。ボタン名にもコマンド引数に渡せない NUL は使えません。ボタンが1つ以上あり、座標がすべて 0 から 1 の `[u, v]` で、矩形がすべて同じ名前のボタンの座標を囲んでいる必要があります。対応するボタンのない矩形は実行時に無視されるため、ボタンの欠落として表示します。`laser.pitch_up_deg` は書く場合は有限の数値、`[holders]` の値は `left` か `right` です。`overlay press --at` にはボタンの記載は要りません。`overlay press` も、指定したオーバーレイとボタンに同じ規則を当てます。不正な値があれば、仮想の手を動かす前に終了コード 2 で止まります。
- `logs` は `logs --source app` 用の設定を確認します。`app.log` には空白以外の文字を含む文字列が必要です。`app.legacy_log` を指定した場合はリストの各項目も確認します。ログの有無や日時の書式は調べません。
- `app-process` は `app.process` と任意の `app.legacy_process` を確認します。`--pid` なしの `soak` と `app stop` が使う名前です。実行ファイルのパスは不要です。プロセスの検索や停止は行いません。
- `app-status` は `app.process` と、環境変数 `SERGULATH_APP_EXE` で指定していない場合は `app.exe` を確認します。
- `app-window` は `app press` と `app type` に使うプロセス名とウィンドウのタイトルを確認します。字幕用の設定は不要です。メイン画面が非表示の場合は `SERGULATH_APP_EXE` か `app.exe` を指定しておきます。
- `app-home` は同じウィンドウ設定に加えて、指定した言語の `sample_stop` と `back` と `open_settings` を確認します。既定の言語は `ja` です。`close_settings` は任意です。
- `caption-sample` は `app.process`、`app.main_window_title` と、指定言語の開始・停止両方の名前を確認します。既定は `--lang ja --line one` です。`tab_one` と `tab_multi` は選んだ方だけが必要です。`back` は必須、`close_settings` は任意です。`[captions]` は不要です。メイン画面が隠れていると、再表示には開始時に `SERGULATH_APP_EXE`、停止時に同変数か `app.exe` が必要です。
- `upgrade` は `upgrade check` と `upgrade channel` が読む項目を確認します。`app.process` と `app.main_window_title` は必須で、`[upgrade]` のキーは書いたものだけを確認します。`models_dir` はアプリのフォルダーの中のフォルダーです。`registry_keys` には `HKEY_CURRENT_USER` の下のキーを、その名前を付けずに `'Software\MyApp'` のように書きます。更新チャネルは `http(s)` のアドレス、`base_version` は `1.2.0` のようなバージョンです。書かなかったキーには ASTAROT の値を使います。

`app status`、`app stop`、`app press`、`app type`、`app home`、`--pid` を省いた `soak`、`caption sample`、`upgrade` も、自分が読む項目に同じ規則を当てます。不正や不足があれば、アプリの終了や起動、ボタン操作、ダウンロード、フォルダーの消去の前に終了コード 2 で止まります。読まない項目の間違いでは止まりません。メイン画面が隠れていて `app.exe` がない場合だけは、画面を出そうとした時点で終了コード 4 になります。

どの `--for` を選んでも、書式にないキーは `unknown` と表示し、そこに書けるキーを添えます。コマンドは知らないキーを無視するので、`[overlay_pixels]` や `legacy_process` を書き間違えると、その部分は何の表示もなく抜けてしまいます。オーバーレイ、ボタン、ウィンドウの役割、アプリの設定名など、自分で決める名前は対象外です。もう一方の OS 用の表の中の書き間違いは、その OS で実行したときだけ表示します。

出力には対象 OS、項目パス、欠落・型不正・書式にないキーなどの結果と集計が含まれます。終了コードは適合で 0、要件不足か書式にないキーがあれば 1、不明な指定や TOML 構文エラーで 2、読み取り失敗で 4 です。実際の UI 名の一致、実行ファイルの存在、設定の分離は検査しません。

### ボタンの位置を測ったアプリの版を記録する

既存のプロファイルはそのまま読み込めます。ボタンの座標や矩形を記載している場合は、オーバーレイごとに次の表を追加してください。

```toml
[target_versions.MYAPP0]
buttons = "1.2.0"
button_bounds = "1.2.0"
```

`MYAPP0`を実際のキーに置き換えます。`buttons`には座標を測った版を、`button_bounds`には矩形の根拠にした版を書きます。座標だけを記載する場合は`button_bounds`の行は不要です。測定時の版が分からない場合は、版を確認できる環境で測り直してください。

どの`--for`を選んでも、`profiles check`は値のある表ごとに版を確認します。版が抜けていると`missing`、空文字列や空白だけの文字列、文字列以外の値は`invalid`と表示し、終了コード1を返します。インストール済みの版との照合はしません。

同梱の `ASTAROT3` の座標と矩形は [ASTAROT 0.9.0 で測り直しました](checks/astarot-090.md)。

## 自分のアプリで操作の結果を確かめる

ここでは `MYAPP0` の `confirm` を押すと、非表示の `MYAPP1` が開く例を使います。ひな形でボタンと矩形の設定を有効にしてください。キーと座標、矩形、測定時のアプリのバージョンには実際の値を使います。

まずプロファイルを検査します。次の行では起動済みの SteamVR から両方の状態を読み取ります。どちらも入力は送りません。

```sh
sergulath profiles check --profile ./myapp.toml --for overlay-press
sergulath overlay --profile ./myapp.toml --key MYAPP0 --key MYAPP1 --require-all-found --format json
```

`--require-all-found` を付けると、対象が一つでも見つからない場合は全件を出力して終了コード 1 を返します。非表示でも見つかれば成功です。省略時は一つでも見つかれば成功します。

全件の表示を確認するには `--require-all-found` の代わりに `--require-all-visible` を使います。対象が一つでも非表示か未検出なら終了コード 1 を返します。判定には OpenVR の表示フラグだけを使い、不透明度や画素は調べません。

パネルを閉じた後は `sergulath overlay --profile ./myapp.toml --key MYAPP1 --require-all-hidden` で非表示を確認できます。複数のパネルを確認するには `--key` を繰り返します。一つでも表示中か未検出なら終了コード 1 を返します。

両方の `found` が `true` で、`MYAPP0` だけが見えていることを確認してください。

次の操作には仮想コントローラーのドライバーが必要です。`--dry-run` でも仮想の手を接続して動かします。引き金は引きません。

```sh
sergulath overlay press --profile ./myapp.toml --overlay MYAPP0 --button confirm --dry-run --format json
```

`hit` が `true` でもボタンに当たったとは限りません。JSON の `on_target` は丸める前の座標を使い、引き金を引くときと同じ範囲で判定します。`--dry-run` ではオーバーレイに当たれば `on_target` が `false` でも終了コードは 0 です。

上の例に `--require-on-target` を加えると、狙った範囲を外した場合に終了コード 1 を返します。`--dry-run` を省くとコントローラーを動かす前に終了コード 2 を返します。

繰り返し確認するときは[照準確認のスイート](../examples/myapp-aim-suite.toml)をコピーし、`MYAPP0` と `confirm` を置き換えます。`myapp.toml` と同じ場所で `sergulath suite plan --cases myapp-aim-suite.toml --require-profile` を実行すると、操作せずに計画を確認できます。`plan` を `run` に変えるとプロファイルを検査し、ドライバーの登録と応答を確認します。続いてオーバーレイの表示を確認できた場合だけ仮想の手を動かします。引き金は引きません。

次のコマンドを実行すると、アプリにトリガー入力を送ります。操作してよい環境でだけ実行してください。

```sh
sergulath overlay press --profile ./myapp.toml --overlay MYAPP0 --button confirm --expect-visible MYAPP1 --format json
```

成功すると終了コードは 0 で、`before_visible` は `false`、`after_visible` は `true` です。引き金を離してから 3 秒以内に同じパネルが表示されないと失敗します。再試行の前に状態を読み直してください。

## 自分のアプリ用のスイートを書く

`suite` は決まった確認を毎回同じ順に実行して結果を集計します。プロファイルのひな形と組になるスイートのひな形があります。

```sh
cp examples/myapp-suite.toml ./myapp-suite.toml
# ./myapp-suite.toml を編集し、MYAPP のプレースホルダーを置き換える
sergulath suite plan --cases ./myapp-suite.toml --require-profile     # 何を実行するか（SteamVR もアプリも不要）
sergulath suite run --cases ./myapp-suite.toml --require-profile
```

ひな形のケースは読み取りだけなので、SteamVR と自分のアプリを先に起動しておきます。`./myapp.toml` は `suite` を実行するフォルダーから探します。

自分のアプリを対象にするには `--profile` を指定します。`app` と `overlay` では省くと ASTAROT が対象になります。`caption`、`soak`、`upgrade` も同様です。`logs` もアプリのログを読む場合は同じです。`--source` を省くか、指定先に `app` を含めるとアプリのログを読みます。

`--require-profile` は上記の 6 コマンドの引数を一律に検査します。`logs --source vrserver` や `logs --source vrcompositor` にも `--profile` を指定してください。SteamVR のログだけを読む場合、`logs` 自体はプロファイルを開きません。

たとえば準備中に `["sergulath", "app", "stop"]` を実行すると ASTAROT が終了します。`--require-profile` を付けると `suite plan` と `suite run` は指定漏れを検出して準備前に終了コード 2 を返します。

上記の 6 コマンドについては準備や後片付けの処理も検査します。対応するコマンドが `--` の後で呼ぶ子コマンドも対象です。

`--profile astarot` と明記した場合は実行できます。外部スクリプトの中身や指定先が意図したアプリかどうかは確認しません。

書式は [The case file](checks/e2e-suite.md#the-case-file)（英語）にあります。setup と teardown、仮想ヘッドセット、オーバーレイのボタン操作の書き方は `suites/astarot-e2e.toml` が例になります。

## SteamVR を使わずに記録を検証する

リポジトリのルートで次のコマンドを実行します。3 件とも `examples/myapp-watch.jsonl` の合成データを使います。

```sh
sergulath suite run --cases examples/myapp-watch-suite.toml
```

この例では 3 件とも成功します。W-01 は連続する標本で非表示から表示に変わったかを調べます。W-02 は最後の標本で表示されていたかを調べます。W-03 は表示状態にかかわらず毎回対象が見つかったかを調べます。

記録のコピーで最後の `visible` だけを `false` にすると、W-02 だけが失敗します。別のコピーで最後の `sample` だけを 2 から 3 に変えると、標本 2 が抜けるため W-03 だけが失敗します。

自分の `watch --format json` の記録を使うには、ケースファイルをコピーして各ケースの `--input` と `--overlay-key` を書き換えます。変化の原因は判定できません。

## 最小のプロファイル

通常の `overlay` 一覧には次の表だけで十分です。

```toml
[overlays]
MYAPP0 = "main overlay"
MYAPP1 = "secondary overlay"
```

各項目の調べ方：

- `process`：タスクマネージャーや `ps` で見るプロセス名。Linux では Windows 表記（小文字化し、`.exe` を付けた形）で比較するので、`myapp.exe` と書けば Linux の `myapp` というプロセスにも合います。
- `exe`：アプリのインストール先。Windows では `%LOCALAPPDATA%` などの環境変数が展開され、`~` は両 OS で使えます。AppImage や展開しただけのビルドは、実行ごとに `--exe` か環境変数 `SERGULATH_APP_EXE` で渡せます。
- `main_window_title`：アプリのメイン画面のタイトル。
- `[overlays]`：アプリがオーバーレイを作るとき OpenVR に渡すキー（`IVROverlay::CreateOverlay`）を、アプリの順序で、短い説明とともに。アプリがオープンソースならコードからキーを探せます。`sergulath overlay --placement` が照会するのは `[overlays]`（`--legacy` なら `[legacy_overlays]`）のキーだけです。`--key KEY` を指定すると、代わりにそのキーだけを照会します（複数指定可）。どちらの方法でも未知のキーは探せません。

## スキーマ

トップレベル：

| キー | 型 | 使うコマンド | 意味 |
|---|---|---|---|
| `name` | 文字列 | `profiles` | アプリの表示名。 |

`[app]`（アプリ自体）：

| キー | 型 | 必要なコマンド | 意味 |
|---|---|---|---|
| `process` | 文字列 | `app`、`--pid` を省いた `soak`、`upgrade`、`caption sample` | 現在のプロセス名。 |
| `legacy_process` | 文字列のリスト | 同上 | 改名後の旧プロセス名。 |
| `exe` | 文字列 | `app status`、`app start`、`app press`、`app type`、`app home`、`caption sample stop` | 実行ファイルのインストール先。 |
| `legacy_exe` | 文字列のリスト | 同上 | 旧版のインストール先。`exe` が無ければ順に試す。 |
| `main_window_title` | 文字列 | `app press`、`app type`、`app home`、`upgrade`、`caption sample` | メイン画面のタイトル。 |
| `log` | 文字列 | `logs` | アプリのログファイル。各行の先頭に日付、時刻、時差が必要（例：`2026-12-25T10:00:00.123Z`、`2026-12-25 19:00:00 +09:00`、`2026-12-25 10:00:00,123 UTC`）。 |
| `legacy_log` | 文字列のリスト | `logs` | 旧版のログの場所。 |
| `other_windows` | 文字列またはリストの表 | `app press`、`app type`、`app home`、`caption sample` | ボタンを探す対象の、メイン画面以外のトップレベル画面。役割ごと：`settings = ["Settings", "設定"]`（UI言語ごとのタイトル）。 |
| `check_settings` | 表 | `app start --fresh`、`upgrade` | 確認用に隔離した設定フォルダーへ最初に入れる設定。初回設定なしで確認を始められるようにするもの。キーはアプリ自身の設定名。 |
| `isolation` | 表 | `app start` | 設定の保存先を指定する環境変数と設定形式（下記）。 |

トップレベルの各表には `[<表>.windows]` か `[<表>.linux]` のサブテーブルを置けます。読み込み時に、動いている OS の値が表自身の値に上書きされ、サブテーブルは取り除かれます。同梱プロファイルは Linux のインストール先とログの場所に `[app.linux]` を使っています。

任意の節：

| 節 | 使うコマンド | 中身 |
|---|---|---|
| `[overlays]` | `overlay`, `watch --profile` | オーバーレイのキー＝説明。アプリの順序で。 |
| `[legacy_overlays]` | `overlay --legacy` | 同じく、旧版のキー。 |
| `[captions]` | `caption check` | `one = "KEY"` と `multi = "KEY"`：1行字幕と複数行字幕がどのオーバーレイか。 |
| `[ui.<言語>]` | `caption sample`、`app home` | その UI 言語でのボタンのアクセシビリティ名。アプリの表示どおり正確に。`open_settings`、`page`、`details_prefix`（この文字列で始まる名前）、`tab_one`、`tab_multi`、`sample_start`、`sample_stop`、`back`、`close_settings`。コマンドが実際にたどる名前だけでよい。 |
| `[overlay_pixels]` | `overlay --save`、`caption check --save` | `bgra = ["KEY", ...]`：SteamVR が画素を BGRA で返すオーバーレイ。生の画素で設定されたオーバーレイは RGBA で、記載は要らない。 |
| `[laser]` | `overlay press` | `pitch_up_deg`：アプリのレーザーがコントローラーの先端から何度上を向くか。 |
| `[buttons.<キー>]` | `overlay press --button` | ボタン名＝`[u, v]`。そのオーバーレイ上の位置を、左と上から 0..1 で。 |
| `[button_bounds.<キー>]` | `overlay press --button` | 省略可。ボタン内の矩形を座標と同じ単位で`[左, 上, 右, 下]`の順に指定します。矩形がない場合と`--at`を使う場合は、上下左右とも 0.01 までのずれを許容します。 |
| `[target_versions.<キー>]` | `profiles check` | 座標があれば`buttons`、矩形があれば`button_bounds`にアプリの版を文字列で指定します。 |
| `[holders]` | `overlay press` | 省略可。オーバーレイを取り付ける仮想の手を指定します。例は`ASTAROT3 = "left"`です。 |
| `[upgrade]` | `upgrade` | 更新チャネルと配布物の情報。**実質 ASTAROT 専用**（実装が ASTAROT の配布形式を前提にしている。下記参照）。 |

## ASTAROT の手首ランチャーを確認する

同梱プロファイルにある `ASTAROT3` の座標と矩形（ボタンの内側に余裕を取ったもの）は、2026-12-19 に ASTAROT 0.9.0（Windows、SteamVR 2.19.7）で測り直しました。記録は `docs/checks/astarot-090.md` にあります。

ASTAROT 0.9.0 の左手首のランチャーにあるボタンは `log` と `recall` の2つです。0.6.0-beta.2 では8つでした。

ほかの版で試すときは、E16 を実行する前に次の点を確認してください。

- ランチャーが左手首に付くこと
- レーザーの傾き
- UV 座標の取り方
- ボタンの対応

E16 が確認するのは、対応する ASTAROT2 のパネルだけです。ほかのボタンの処理が正しいことは保証できず、新しいパネルを見分けることもできません。

実行するときは SteamVR をほかの用途に使わないでください。ドライバーが登録済みの状態や、コントローラーを操作するほかのプログラムが動いている状態では使えません。

スイートの実行中は、SteamVR の利用権が必要なほかのコマンドを同じフォルダーからでも実行できません。スイートが起動したコマンドは利用権を引き継ぎます。

コントローラーを動かすコマンドと `overlay press` は、同じ利用権の中でも一度に1つしか実行できません。`--dry-run` でも仮想の手を接続して動かします。UDP でドライバーに直接送るプログラムはこの排他の対象外です。

準備が中断されて `.stopping` の印が残ったら、表示された後始末のエラーを確認し、SteamVR を完全に停止してから起動し直してください。この印は復旧が終わっていないことを示します。

```sh
sergulath suite plan --cases suites/astarot-e2e.toml --only E16
sergulath suite run --cases suites/astarot-e2e.toml --only E16 --strict-cleanup --record records/suite/E16
```

仮想ヘッドセットのフェーズは `app start --require-isolation --verify-isolation --fresh` を使います。`records/suite/app-vr` の下に新しい `run-*` フォルダーを作り、次の3つがそろうことを求めます。

- 起動したプロセスが動いている。
- 専用の `logs/startup.log` に ASTAROT の起動の記録がある。
- コアの `logs/process.log` が空でない。

これで分かるのは、画面側とコアが新しい設定フォルダーを使っていることです。個々の設定がすべて使われているかは確認できません。3つがそろわなければ、ヘッドセットの切り替えやコントローラーの入力より前に準備を止めます。

起動の記録では JSON の `isolation.verified` に結果が入り、ログの内容は出力しません。`run-*` フォルダーはあとで調べられるように残します。

仮想ヘッドセットの準備と後始末には、同じ版の CLI を使ってください。古い版は、スイートが `hmd` に渡す指定を受け付けず、SteamVR を切り替える前に終了します。

追跡とダッシュボードを確認したあと、ランチャーを表示して登場の動きを6秒待ちます。次に、レーザーの当たる位置を0.4秒後に確認し、さらに1.5秒かざしてからもう一度確認します。

トリガーは1回につき0.3秒引きます。押す前のパネルの表示が目的と逆であることと、離してから3秒以内に OpenVR の表示状態が変わることが条件です（`--expect-visible KEY`、次に `--expect-hidden KEY`）。

3秒はトリガーを離す最初の命令を送ったときから数え、返事の遅れも含みます。パネルは最初と最後に非表示でなければなりません。

E16 には `stop_on_failure = true` を指定しているので、パネルの状態が分からなくなると残りのケースを飛ばします。最後に保存するヘッドセットの画像は、表示状態の確認を補うものです。

フェーズの後始末では、両手を切断してからヘッドセットを元に戻します。切断するとボタンもすべて離れます。E16 はマイクも外部へのメッセージ送信も使いません。

## 設定の保存先を分けて起動する

自分で管理する確認専用のディレクトリを指定します。次の例では同梱の ASTAROT プロファイルを `./astarot.toml` にコピーし、実行ファイルのパスを環境に合わせて変更してください。`app --profile FILE start` と `app start --profile FILE` の両方を使えます。SteamVR は不要です。

```sh
sergulath app start --profile ./astarot.toml --exe ./astarot --settings-dir ./checks/settings --require-isolation
```

```toml
[app.isolation]
format = "astarot-json"

[app.isolation.env]
ASTAROT_CONFIG_DIR = "settings"
VRCT_CONFIG_DIR = "settings"
ASTAROT_DATA_DIR = "data"
VRCT_DATA_DIR = "data"
WEBVIEW2_USER_DATA_FOLDER = "webview"
```

任意の宣言 `[app.isolation]` を書く場合、必須の表 `[app.isolation.env]` で、子プロセスに渡す環境変数名と保存先のラベルを対応付けます。現在許可するのは、旧 VRCT 名も含めた上記5組の完全な対応だけです。`settings` は DIR、`data` は DIR/data、`webview` は DIR/webview を指します。項目の過不足、組み合わせの変更、パスの直接指定、`[app.isolation]` の未知の項目はエラーです。

- 宣言がある場合、`format` の既定値は `"env-only"` です。環境変数だけを渡し、`--fresh` と `--set` は拒否します。`"astarot-json"` の場合だけ `--fresh` で DIR/config.json を置き換えます。`[app.check_settings]` を元に、複数指定できる `--set KEY=VALUE` で値を上書きします。`--set` は `--fresh` と併用します。ほかの設定形式には対応していません。
- DIR を指定して宣言がない場合、`--require-isolation` を付けなければ従来の ASTAROT 用変数と JSON の扱いを維持します。DIR なしでは保存先を上書きしません。`--require-isolation`、`--fresh`、`--set` には DIR が必要です。
- テキストと JSON には適用方式（`profile`、`legacy`、`none`）と変数名だけを表示します。JSON では `isolation.method` と `isolation.variables` に格納し、従来の `settings_dir` の値は出しません。
- 終了コードは成功（DIR なしで起動済みの場合を含む）が 0、必須の宣言がない場合が 1、引数や宣言の不正が 2、起動失敗が 4 です。検査はディレクトリ作成、設定の書き込み、起動の前に行います。

**検証済みの対象は ASTAROT のみです。** 宣言だけではアプリが環境変数を尊重する保証はありません。変数を無視するアプリは通常の設定を使う可能性があります。

## まだ ASTAROT 固有な部分

- `sergulath upgrade` は `[upgrade]`（`repository`、`package_asset`、`legacy_package_assets`、`stable_manifest`、`beta_manifest`、`models_dir`、`registry_keys`、`base_version`、`sentinel_settings`）を読むものの、確認自体が ASTAROT の NSIS インストーラーの配置（`.upd/new`、`.upd/old`）をなぞり、Linux の版を `build-manifest.json` から読み、プロファイルに無い項目は ASTAROT の既定値（`kein5/astarot`、`ASTAROT.zip`、基準版 `0.6.0`）に落ちます。`upgrade` は ASTAROT 用のコマンドとして扱ってください。

それ以外（`overlay`、`watch`、`view`、`steamvr`、`settings`、`chaperone`、`driver`、`controller`、`hmd`、`asr`、`tts`、`audio`）は、プロファイル自体が不要か、上記の節だけを読みます。
